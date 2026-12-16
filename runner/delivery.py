"""Deliver one task through separate role sessions joined by validated handoffs.

The Runner owns the order, the RED and GREEN executions and the limits. The meaning of a plan, a test or a review
belongs to the roles.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import difflib
import itertools
import json
import os
from pathlib import Path
import re
import subprocess
from typing import Callable, Iterable, Sequence

from jsonschema import Draft202012Validator

from flexus_config.configuration import ConfigError, unique_json_object, validate
from providers import Agent, HarnessError
from providers.contract import (DELIVERY, HUMAN, INTERRUPTED, NO_PROGRESS, PERMISSION, PROVIDER, SECURITY, Metrics, Progress,
                                Session, Waiting, cause_of)
from runner import telemetry
from runner.backlog import BASELINE, Task, parse_tasks
from runner.gates import GateFailure, fingerprint, versionable
from runner.state import DONE, HUMAN_WAIT, SESSION_ID, VERIFICATION, WAITING, Execution, later, now

git = BASELINE["git"]
ROLES = PLANNER, TESTER, DEVELOPER, REVIEWER = ("technical_planner", "tester", "developer", "reviewer")
SCHEMAS = {version: Path(__file__).resolve().parents[1] / f"schemas/handoff-{version}.schema.json"
           for version in ("0.1.0", "0.2.0", "0.3.0")}
# A new session writes this version. The earlier ones stay readable in the history and in a resumed delivery.
HANDOFF_VERSION = "0.3.0"
HANDOFFS = "docs/handoffs"
BACKLOG = "docs/TASKS.md"
TRACKING = (BACKLOG, "docs/PROGRESS.md")
# The reviewer that approves moves the section of its task here, one file per task.
PROGRESS_HISTORY = "docs/history/progress"
# Ref with the initial commit of the current cycle, written when its first task opens.
CYCLE_REF = "refs/flexus/cycle-base"
MAX_CORRECTIONS = 2
# Headers of the prompt blocks. What the Runner checked in Git and in its gates stays apart from what a role wrote.
FACTS = "Fatos verificados pelo Runner"
CLAIMS = "Alegações de papéis anteriores, a conferir antes de usar"
REQUIREMENT = "Requisito original da tarefa"
MAX_RECOVERIES = 3
# Minutes before each new attempt while the provider fails in a row. The next failure stops the cycle.
PROVIDER_WAITS = (5, 10, 20, 40, 60, 60)
TEST_FILE = re.compile(r"(^|/)((?i:tests?|__tests__|__snapshots__|e2e)|[^/]*Tests)/|(^|/)(test_|conftest\.)[^/]*$"
                       r"|[._-](test|spec)\.[^/.]+$|Tests?\.swift$")


class DeliveryError(RuntimeError):
    """A session broke the role contract. Its commits and the backlog state are preserved."""

    cause = DELIVERY


class ScopeViolation(DeliveryError):
    """A session changed files that do not belong to its role."""

    cause = SECURITY


class NoProgress(DeliveryError):
    """Another session would repeat a failure or exceed a limit."""

    cause = NO_PROGRESS


class RecoverableError(DeliveryError):
    """Another session of the same role can correct this, within the authorization of the operator."""


class PermissionDenied(DeliveryError):
    """The harness refused a permission. Nothing follows without a person."""

    cause = PERMISSION


class OverageNotAuthorized(DeliveryError):
    """The next session would add to paid extra usage that nobody authorized."""

    cause = PERMISSION


class HumanWait(Exception):
    """A role recorded a wait for a person, which ends the flow without an error."""

    cause = HUMAN


class ResumeRefused(DeliveryError):
    """The record and Git disagree about an interrupted delivery. Nothing was written and no session opened."""


def refused(task_id: str, problem: str) -> ResumeRefused:
    return ResumeRefused(f"{task_id}: retomada recusada: {problem}.")


class _Reached(Exception):
    """A preview of a resumed flow arrived at the role that would open a session."""

    def __init__(self, role: str):
        super().__init__(role)
        self.role = role


def outcome(error: BaseException) -> str:
    """Name the result of a session that was not accepted."""
    if isinstance(error, PermissionDenied):
        return telemetry.DENIED
    if isinstance(error, (RecoverableError, GateFailure)):
        return telemetry.REJECTED
    return telemetry.HUMAN_WAIT if isinstance(error, HumanWait) else telemetry.FAILED


def open_session(agent: Agent, role: str, task_id: str, prompt: str, root: Path,
                 log: Callable[[str, str], None] = lambda title, text: None,
                 identify: Callable[[str], None] = lambda session: None,
                 charge: Callable[[], None] = lambda: None, *,
                 lease: int | None = None, identify_process: Callable[[int], None] | None = None,
                 progress: Progress | None = None) -> Session:
    """Run one session. What the agent says goes to the log and never to the terminal."""
    def report(kind: str, text: str) -> None:
        if kind == "started":
            print(f"Sessão {text}", flush=True)
            identify(text)
        elif kind == "warning":
            print(f"Aviso: {text}", flush=True)
        elif kind == "overage":
            charge()
        else:
            log(f"{task_id} · {role} · {kind}", text)

    print(f"Nova sessão {agent.harness.label} para {task_id} · {role} · "
          + " · ".join(filter(None, (agent.model, agent.effort))), flush=True)
    try:
        # Only the Runner of a working tree holds a lease, and its harness also takes the progress.
        process = {"lease": lease, "identify": identify_process, "progress": progress} if lease is not None else {}
        session = agent.harness.launch(prompt, root, agent.model, report, agent.effort, **process)
    except HarnessError as exc:
        # The same error keeps its cause and everything else that the adapter reported.
        exc.args = (f"{exc} {task_id} interrompida; confira o estado Git.",)
        raise
    print(f"{task_id}: sessão {session.id} · {telemetry.describe([session.metrics])}", flush=True)
    return session


def read_handoff(text: str, role: str, task_id: str, label: str) -> dict:
    try:
        handoff = json.loads(text, object_pairs_hook=unique_json_object)
    except (ValueError, RecursionError):
        raise ConfigError(f"{label}: JSON inválido ou com chaves duplicadas.") from None
    version = handoff.get("version") if isinstance(handoff, dict) else None
    if isinstance(handoff, dict) and "version" in handoff and not (isinstance(version, str) and version in SCHEMAS):
        raise ConfigError(f"{label}.version: versão de handoff desconhecida; use {HANDOFF_VERSION}.")
    schema = SCHEMAS.get(version, SCHEMAS[HANDOFF_VERSION])
    definitions = json.loads(schema.read_text(encoding="utf-8"))["$defs"]
    validator = Draft202012Validator({"$ref": f"#/$defs/{role}", "$defs": definitions})
    error = next(validator.iter_errors(handoff), None)
    if error is not None and error.validator == "required":
        missing = next(name for name in error.validator_value if name not in error.instance)
        field = ".".join(map(str, error.absolute_path))
        raise ConfigError(f"{label}{'.' + field if field else ''}: campo obrigatório ausente: {missing}.")
    validate(handoff, validator, label)
    if handoff["task"] != task_id:
        raise ConfigError(f"{label}: handoff de {handoff['task']} em vez de {task_id}.")
    if version != "0.1.0":
        check_ids(handoff, role, label)
    return handoff


def check_ids(handoff: dict, role: str, label: str) -> None:
    """Plan criteria are numbered C1, C2... in order, and a review names each criterion and finding once."""
    if role == PLANNER:
        ids = [item["id"] for item in handoff["criteria"]]
        if ids != [f"C{number}" for number in range(1, len(ids) + 1)]:
            raise ConfigError(f"{label}: numere os critérios em sequência a partir de C1 ({', '.join(ids)}).")
    elif role == REVIEWER:
        for field, key in (("criteria", "criterion"), ("findings", "id"), ("previous_findings", "finding")):
            ids = [item[key] for item in handoff.get(field, [])]
            if len(set(ids)) != len(ids):
                raise ConfigError(f"{label}: {field} repete um identificador ({', '.join(ids)}).")


def plan_criteria(plan: dict) -> list[str]:
    """IDs of the plan criteria. A plan 0.1.0, accepted before the promotion, is numbered by position."""
    return [item.get("id", f"C{number}") for number, item in enumerate(plan["criteria"], 1)]


def review_counts(review: dict) -> dict[str, dict[str, int]]:
    """Count a review by the values of the lists of the schema, with zero for each absent value. No text leaves it."""
    definitions = json.loads(SCHEMAS[HANDOFF_VERSION].read_text(encoding="utf-8"))["$defs"]["reviewer"]["properties"]
    finding = definitions["findings"]["items"]["properties"]
    lists = {"criteria": ("criteria", definitions["criteria"]["items"]["properties"]["status"], ("status",)),
             "severity": ("findings", finding["severity"], ("severity",)),
             "category": ("findings", finding["category"], ("category",)),
             "origin": ("findings", finding["origin"], ("origin",)),
             "basis": ("findings", finding["cause"]["properties"]["basis"], ("cause", "basis")),
             "previous": ("previous_findings", definitions["previous_findings"]["items"]["properties"]["status"],
                          ("status",))}
    counts = {}
    for name, (field, schema, path) in lists.items():
        counts[name] = dict.fromkeys(schema["enum"], 0)
        for item in review.get(field, ()):
            for key in path:
                item = item[key]
            counts[name][item] += 1
    return counts


def changes(root: Path, before: str, after: str) -> dict[str, str]:
    """Map each changed path to its Git status. A rename counts as a removal and an addition."""
    fields = git(root, "diff", "--name-status", "--no-renames", "-z", before, after).split("\0")
    return dict(zip(fields[1::2], fields[::2]))


def existing_tests(changed: dict[str, str]) -> set[str]:
    return {path for path, status in changed.items() if status != "A" and TEST_FILE.search(path)}


def altered_tests(root: Path, stages: Sequence[dict]) -> dict[str, list[dict]]:
    """Map each existing test to the accepted stages that changed it, in order.

    The stages have the format of `task.roles` in the execution state, and one without a commit is still pending. The
    total diff would hide a test that one stage created or changed and a later one weakened, removed or restored.
    """
    history: dict[str, list[dict]] = {}
    for stage in stages:
        if stage["commit"] is None:
            continue
        changed = changes(root, stage["base"], stage["commit"])
        for path in sorted(existing_tests(changed)):
            history.setdefault(path, []).append({**stage, "removed": changed[path] == "D"})
    return history


def one_line(text: str) -> str:
    return " ".join(text.split())


def slug(title: str) -> str:
    return re.sub(r"[^\w\- ]", "", title.strip().lower()).replace(" ", "-")


def section(text: str | None, anchor: str) -> list[str] | None:
    """Lines of the Markdown heading whose slug is the anchor, until the next heading of the same or a higher level."""
    lines = (text or "").splitlines()
    for start, line in enumerate(lines):
        heading = re.match(r"(#{1,6})\s+(.*)", line)
        if heading and slug(heading[2]) == anchor:
            level = len(heading[1])
            end = next((index for index in range(start + 1, len(lines))
                        if (other := re.match(r"(#{1,6})\s", lines[index])) and len(other[1]) <= level), len(lines))
            return lines[start:end]
    return None


def quoted(lines: Iterable[str]) -> list[str]:
    return [f"> {line}".rstrip() for line in lines]


def failed_note(error: Exception) -> str:
    """Masked identifiers of the failed tests of a gate, or a note that none was identified."""
    tests = getattr(error, "tests", ())
    return " ".join(telemetry.mask(", ".join(tests)).split()) if tests else "nenhum identificado"


def listed(paths: Iterable[str]) -> str:
    return ", ".join(sorted(paths)) or "nenhum"


def in_scope(role: str, path: str, own: str, task_id: str) -> bool:
    if path in (own, *TRACKING):
        return True
    if role == REVIEWER and path == f"{PROGRESS_HISTORY}/{task_id}.md":
        return True
    if path.startswith(f"{HANDOFFS}/"):
        return False
    return role == DEVELOPER or (role == TESTER and bool(TEST_FILE.search(path)))


def ancestor(root: Path, revision: str, descendant: str) -> bool:
    """A commit that does not exist is not an ancestor."""
    return subprocess.run(["git", "merge-base", "--is-ancestor", revision, descendant], cwd=root,
                          capture_output=True).returncode == 0


def task_base_ref(task_id: str) -> str:
    """Name the ref with the initial commit of the current attempt of a task, written when it opens."""
    return f"refs/flexus/task-base/{task_id}"


def completed_ref(task_id: str) -> str:
    """Name the ref that the Runner writes after the final verification of a task."""
    return f"refs/flexus/completed/{task_id}"


def ref_at(root: Path, ref: str, commit: str) -> bool:
    """Tell whether a ref of the Runner points to exactly this commit. It backs what the record alone cannot."""
    return git(root, "for-each-ref", "--format=%(objectname) %(refname)", ref) == f"{commit} {ref}"


def accepted_prefix(task_id: str) -> str:
    """Name the refs of the handoffs that the Runner accepted in the current attempt of a task."""
    return f"refs/flexus/accepted/{task_id}/"


def accepted_ref(task_id: str, handoff: str) -> str:
    """Name the ref that points to the commit where the Runner accepted this handoff."""
    return accepted_prefix(task_id) + Path(handoff).stem


def confirmations(root: Path, task_id: str) -> dict[str, str]:
    """Map each acceptance ref of a task to its commit."""
    lines = git(root, "for-each-ref", "--format=%(refname) %(objectname)", accepted_prefix(task_id)).splitlines()
    return dict(line.split(" ") for line in lines)


def discard_confirmations(root: Path, task_id: str) -> None:
    """A new attempt starts with nothing accepted, and its session numbers start again."""
    for ref in confirmations(root, task_id):
        git(root, "update-ref", "-d", ref)


def handoff_path(task_id: str, number: int, role: str) -> str:
    return f"{HANDOFFS}/{task_id}/{number}-{role}.json"


def handoff_number(task_id: str, role: str, path: str) -> int:
    """Return the session number of a handoff of the role in the task, or 0 for any other path."""
    match = re.fullmatch(rf"{HANDOFFS}/{task_id}/([1-9][0-9]*)-{role}\.json", path)
    return int(match[1]) if match else 0


def outside_role(task_id: str, role: str, changed: Iterable[str], after: int, until: int) -> list[str]:
    """Return the paths that a stage may not change. Sessions after `after` and up to `until` wrote its handoffs."""
    return [path for path in changed
            if not (in_scope(role, path, "", task_id) or after < handoff_number(task_id, role, path) <= until)]


@dataclass(frozen=True)
class Resumption:
    """What the record and Git agree about an interrupted delivery."""

    document: dict
    # Each accepted stage with its handoff, as committed.
    accepted: tuple[tuple[dict, dict], ...]
    # Commit of the last accepted stage, or the initial one of the task.
    last: str
    # Commits of the open role, made by sessions that the Runner did not accept.
    commits: tuple[str, ...] = ()

    @property
    def cause(self) -> str:
        """A killed Runner records no cause."""
        return self.document["cause"] or INTERRUPTED

    @property
    def pending(self) -> dict | None:
        roles = self.document["task"]["roles"]
        return roles[-1] if roles and roles[-1]["commit"] is None else None

    @property
    def approved_review(self) -> bool:
        return bool(self.accepted and self.accepted[-1][1].get("verdict") == "approved")


def transition(role: str, handoff: dict, own: str, head: str, corrections_left: int) -> tuple[str, dict]:
    """Return the stage that an accepted handoff makes pending and what the state records with it."""
    if role == PLANNER:
        return (DEVELOPER if "exception" in handoff else TESTER), {}
    if role == TESTER:
        # The gate was found in the pinned catalog, so its ID is not free text.
        return DEVELOPER, {"red": {"gate": handoff["red"]["gate"], "commit": head, "handoff": own}}
    if role == DEVELOPER:
        return REVIEWER, {"approved_commit": head}
    if handoff["verdict"] == "approved":
        return VERIFICATION, {}
    # Without corrections left, the refused review stays as the last stage.
    return (DEVELOPER if corrections_left else REVIEWER), {
        "correction": own, "corrections_left": max(corrections_left - 1, 0)}


def check_record(root: Path, task_id: str, document: dict) -> Resumption:
    """Compare the recorded stages with Git. Nothing is written, and the record never replaces what Git shows."""
    record = document["task"]
    head = git(root, "rev-parse", "HEAD")
    if not ancestor(root, document["cycle"]["base"], record["base"]):
        raise refused(task_id, "o commit inicial da tarefa não descende do commit inicial do ciclo")
    if not ancestor(root, record["base"], head):
        raise refused(task_id, "o HEAD não descende do commit inicial da tarefa")
    # The record cannot choose these commits. A consumer takes its gates and local rules from the first one, and no
    # role scope applies to what comes before the second one.
    for name, ref, commit in (("do ciclo", CYCLE_REF, document["cycle"]["base"]),
                              ("da tarefa", task_base_ref(task_id), record["base"])):
        if not ref_at(root, ref, commit):
            raise refused(task_id, f"o commit inicial {name} no estado difere do que o Runner guardou em {ref}")
    stages = record["roles"]
    pending = stages[-1] if stages and stages[-1]["commit"] is None else None
    confirmed = confirmations(root, task_id)
    # The ref of an acceptance is written before the state. A Runner stopped between both leaves the record one write
    # behind, with the last session accepted at HEAD, and the ref completes it.
    completed = None
    if pending:
        path = handoff_path(task_id, record["sessions"], pending["role"])
        if confirmed.get(accepted_ref(task_id, path)) == head:
            completed = {**pending, "handoff": path, "commit": head}
            stages, pending = [*stages[:-1], completed], None
    last, number, accepted = record["base"], 0, []
    for stage in stages[:-1] if pending else stages:
        role, commit, path = stage["role"], stage["commit"], stage["handoff"]
        if commit is None or path is None:
            raise refused(task_id, f"etapa de {role} sem commit ou handoff entre as aceitas")
        if stage["base"] != last or not ancestor(root, last, commit):
            raise refused(task_id, f"os intervalos das etapas não se encadeiam em {role}")
        if not ancestor(root, commit, head):
            raise refused(task_id, f"o HEAD não descende do commit aceito de {role}")
        found = handoff_number(task_id, role, path)
        if not number < found <= record["sessions"]:
            raise refused(task_id, f"{path} não segue a numeração das sessões registradas")
        entry = git(root, "ls-tree", commit, "--", path)
        if not entry:
            raise refused(task_id, f"{path} não está no commit aceito de {role}")
        if git(root, "ls-tree", head, "--", path) != entry:
            raise refused(task_id, f"{path} foi removido ou alterado depois do aceite")
        try:
            handoff = read_handoff(git(root, "show", f"{head}:{path}"), role, task_id, path)
        except (ConfigError, UnicodeDecodeError) as exc:
            raise refused(task_id, f"handoff aceito inválido: {str(exc).rstrip('.')}") from exc
        if handoff.get("verdict") == "approved" and (stage is not stages[-1] or record["stage"] not in (VERIFICATION, DONE)):
            raise refused(task_id, "parecer aprovado fora da etapa de verificação ou conclusão")
        outside = outside_role(task_id, role, changes(root, last, commit), number, found)
        if outside:
            raise refused(task_id, f"a etapa aceita de {role} alterou arquivos fora do papel: {listed(outside)}")
        # The record alone accepts nothing. An approval needs no ref of its own, because it counts only with the one of
        # the final verification and is otherwise reviewed again.
        if handoff.get("verdict") != "approved" and confirmed.pop(accepted_ref(task_id, path), None) != commit:
            raise refused(task_id, f"o Runner não confirma o aceite de {role} em {commit[:12]}")
        accepted.append((stage, handoff))
        last, number = commit, found
    if pending and pending["base"] != last:
        raise refused(task_id, f"os intervalos das etapas não se encadeiam em {pending['role']}")
    if sum(handoff.get("verdict") == "changes_requested" for _, handoff in accepted) > MAX_CORRECTIONS:
        raise refused(task_id, f"a revisão pediu correção mais de {MAX_CORRECTIONS} vezes, e as correções se esgotaram")
    # Nor can the record drop an acceptance, which would hide what the stage changed.
    if confirmed:
        raise refused(task_id, f"o Runner confirmou um aceite que o estado não traz: {', '.join(confirmed)}")
    if completed:
        following, fields = transition(completed["role"], accepted[-1][1], completed["handoff"], head,
                                       record["corrections_left"])
        document = {**document, "task": {**record, **fields, "stage": following, "roles": stages}}
    return Resumption(document, tuple(accepted), last)


def open_commits(root: Path, task_id: str, resumption: Resumption) -> tuple[str, ...]:
    """Return the commits that no session got accepted, when the open role can start from them."""
    lines = git(root, "log", "--no-show-signature", "--reverse", "--format=%H %s",
                f"{resumption.last}..HEAD").splitlines()
    if not lines:
        return ()
    pending = resumption.pending
    if not pending:
        raise refused(task_id, f"há commits sem papel aberto desde {resumption.last[:12]}")
    commits = tuple(line.partition(" ")[0] for line in lines)
    untitled = [commit[:12] for commit, line in zip(commits, lines)
                if not re.search(rf"\b{task_id}\b", line.partition(" ")[2])]
    if untitled:
        raise refused(task_id, f"commits sem {task_id} no título: {', '.join(untitled)}")
    number = max((handoff_number(task_id, stage["role"], stage["handoff"]) for stage, _ in resumption.accepted), default=0)
    # A change that a later commit undoes is not in the total diff, so each commit is checked on its own.
    for commit in commits:
        # A merge counts what it brings to its first parent. The commits that it brings are in the list too.
        touched = git(root, "log", "-1", "--no-show-signature", "--diff-merges=first-parent", "--name-only",
                      "--no-renames", "--format=", "-z", commit)
        outside = outside_role(task_id, pending["role"], filter(None, touched.split("\0")), number,
                               resumption.document["task"]["sessions"])
        if outside:
            raise refused(task_id, f"os commits não aceitos de {pending['role']} alteram arquivos fora do papel em "
                                   f"{commit[:12]}: {listed(outside)}")
    return commits


# What runs again before the first session of a resumed delivery, as the preview shows it.
RED_EVIDENCE, GATE_EVIDENCE = "o RED do tester", "os gates da etapa task"


def repeated_evidence(role: str, resumption: Resumption) -> str | None:
    """Choose what runs again before the session. The approved commit of the record never waives it."""
    if resumption.commits and role in (TESTER, DEVELOPER):
        return None  # RED or the gates still judge what these commits deliver.
    if not resumption.commits and resumption.accepted and resumption.accepted[-1][0]["role"] == TESTER:
        return RED_EVIDENCE
    return GATE_EVIDENCE


class Delivery:
    """check_gates validates HEAD in the task stage. confirm_red proves the failure that a tester declared.

    Recoveries is the number of extra sessions that the operator authorized for each task. Without allow_overage,
    no session follows one that used paid extra usage, in this task or in the next ones.
    """

    def __init__(self, root: Path, agents: dict[str, Agent], make_prompt: Callable[[Task, str, list[str]], str],
                 check_gates: Callable[[Path], None], confirm_red: Callable[[dict], None], *,
                 recoveries: int = 0, allow_overage: bool = False,
                 records: telemetry.Telemetry | None = None, execution: Execution | None = None, lease: int | None = None):
        self.root = root
        self.lease = lease
        self.agents = agents
        self.make_prompt = make_prompt
        self.check_gates = check_gates
        self.confirm_red = confirm_red
        self.recoveries = recoveries
        self.allow_overage = allow_overage
        self.records = records or telemetry.Telemetry()
        self.execution = execution or Execution()
        # A resumed cycle starts from what was recorded before the interruption.
        self.overage = self.execution.cycle.get("overage", False)

    def check(self) -> None:
        for harness in {agent.harness.name: agent.harness for agent in self.agents.values()}.values():
            harness.check()

    def authorize(self, task_id: str, role: str) -> None:
        """Refuse a session that would follow paid extra usage without authorization."""
        if self.overage and not self.allow_overage:
            raise OverageNotAuthorized(f"{task_id}: o harness informou uso excedente pago. A sessão de {role} não foi "
                                       "aberta. Use --allow-overage para autorizar esse custo. Parado.")

    def charge(self) -> None:
        """Remember paid extra usage, in this run and in the record that a later one resumes."""
        if not self.overage:
            self.overage = True
            self.execution.charge()

    def __call__(self, task: Task) -> None:
        try:
            Flow(self, task).run()
        except HumanWait:
            self._wait(task)

    def resume(self, task: Task, document: dict) -> None:
        """Continue a recorded delivery, with new sessions only from the pending role on."""
        BASELINE["check_clean_git"](self.root)
        try:
            Flow(self, task, self._recorded(task, document)).run()
        except HumanWait:
            # Without a new session, the cycle must verify the wait before it adopts the document.
            self._wait(task)

    def preview(self, task: Task, document: dict) -> tuple[str | None, list[str]]:
        """Say where resume() would continue, after its checks, without evidence, sessions or writes."""
        resumption = self._recorded(task, document)
        record = document["task"]
        flow = Flow(self, task, resumption, preview=True)
        following = []
        role = None
        try:
            flow.run()
        except _Reached as point:
            role = point.role
            number = record["sessions"] + 1
            following = [f"Antes da sessão repete {repeated_evidence(point.role, resumption) or 'nada'}.",
                         f"Próxima sessão: {point.role} · {self.agents[point.role]} · "
                         f"{handoff_path(task.id, number, point.role)}"]
            if self.overage and not self.allow_overage:
                following.append("A sessão exige --allow-overage, porque o ciclo registrou uso excedente pago.")
        except HumanWait:
            following = ["Nenhuma sessão: a tarefa aguarda uma pessoa, e o ciclo só confere o registro."]
        kept = ", ".join(stage["handoff"] for stage in flow.stages) or "nenhuma"
        return role, [f"{task.id}: retomada da tentativa {record['attempt']} · etapa {record['stage']} · "
                f"causa {resumption.cause}.",
                f"Etapas aceitas mantidas: {kept}",
                f"Commits não aceitos: {', '.join(commit[:12] for commit in resumption.commits) or 'nenhum'}",
                *following]

    def confirm(self, task: Task, document: dict) -> bool:
        """Check the reported end of a task. An approval without final verification needs another review."""
        resumption = check_record(self.root, task.id, document)
        resumption = replace(resumption, commits=open_commits(self.root, task.id, resumption))
        flow = Flow(self, task, resumption, preview=True)
        stage = document["task"]["stage"]
        if stage == HUMAN_WAIT:
            try:
                flow.run()
            except HumanWait:
                return True  # The cycle still verifies the gates and backlog.
        backlog = parse_tasks(git(self.root, "show", f"HEAD:{BACKLOG}"))
        current = next((item for item in backlog if item.id == task.id), None)
        if not (stage == DONE and current and current.state == "DONE" and resumption.approved_review):
            raise refused(task.id, f"o registro traz a etapa {stage}, mas o backlog e os handoffs aceitos não a "
                                   "confirmam")
        if not ref_at(self.root, completed_ref(task.id), resumption.last):
            return False
        flow.run()
        return True

    def _recorded(self, task: Task, document: dict) -> Resumption:
        resumption = check_record(self.root, task.id, document)
        if resumption.approved_review:
            # The recorded review ended the open role. Refuse later commits before making that reviewer pending again.
            open_commits(self.root, task.id, resumption)
            review, _ = resumption.accepted[-1]
            record = document["task"]
            roles = [*record["roles"][:-1], {**review, "commit": None, "handoff": None}]
            record = {**record, "stage": VERIFICATION, "roles": roles, "approved_commit": review["base"]}
            resumption = Resumption({**document, "task": record}, resumption.accepted[:-1], review["base"])
        return replace(resumption, commits=open_commits(self.root, task.id, resumption))

    def _wait(self, task: Task) -> None:
        self.execution.wait()
        print(f"{task.id}: fluxo interrompido por espera humana.", flush=True)


class Flow:
    """State of one delivery. A resumed one goes through the same order over the handoffs already accepted."""

    def __init__(self, delivery: Delivery, task: Task, resumption: Resumption | None = None, preview: bool = False):
        self.delivery = delivery
        self.root = delivery.root
        self.task = task
        record = resumption.document["task"] if resumption else None
        self.base = record["base"] if record else git(self.root, "rev-parse", "HEAD")
        # Accepted stages, in the format of `task.roles` in the execution state.
        self.stages: list[dict] = []
        self.sessions = record["sessions"] if record else 0
        # An interruption spends no recovery, so only the recorded ones count against the limit.
        self.recoveries = max(delivery.recoveries - record["recoveries_left"], 0) if record else 0
        self.corrections_left = MAX_CORRECTIONS
        # Until the first session that a resumed flow opens.
        self.resumption = resumption
        self.recorded = list(resumption.accepted) if resumption else []
        self.preview = preview
        # IDs of the accepted plan, or None in a trivial task, whose review numbers the acceptance from C1.
        self.criteria: list[str] | None = None
        # Paths of the files of an accepted plan 0.3.0, or None when no such plan lists them.
        self.planned: set[str] | None = None
        # The RED line of the facts and the RED exception that the plan claims, once known.
        self.red = "RED: ainda não confirmado"
        self.exception: str | None = None

    def run(self) -> None:
        exempt = self._prepare()
        findings: list[str] = []
        correction: list[str] = []
        reviewed = ""
        planned = (f"Critérios do plano: {', '.join(self.criteria)}" if self.criteria is not None
                   else "Critérios do plano: sem plano; numere os critérios do aceite do backlog a partir de C1")
        deviations: set[str] = set()
        for self.corrections_left in range(MAX_CORRECTIONS, -1, -1):
            developed = self._stage(DEVELOPER, correction,
                                    lambda handoff, own: self._check_development(handoff, own, findings),
                                    claims=[f"Achados da revisão anterior: {', '.join(findings)} · {reviewed}"]
                                    if reviewed else [])
            deviations.update(path for item in developed.get("deviations", ()) for path in item["paths"])
            history = altered_tests(self.root, self.stages)
            review = self._stage(REVIEWER, [planned],
                lambda handoff, own: self._check_review(handoff, own, exempt, set(history), findings),
                facts=[f"Gates da etapa task aprovados em: {git(self.root, 'rev-parse', 'HEAD')}",
                       f"Arquivos fora do plano sem desvio declarado: {self._unplanned(deviations)}"],
                claims=[f"Achados da revisão anterior: {', '.join(findings)} · {reviewed}"] if reviewed else [])
            if review["verdict"] == "approved":
                return
            findings = [item["id"] for item in review["findings"]]
            reviewed = self.stages[-1]["handoff"]
            if self.corrections_left:
                self.delivery.records.correction(MAX_CORRECTIONS - self.corrections_left + 1, len(findings),
                                                 self.stages[-1]["handoff"])
            correction = [f"Correção dirigida: {reviewed}"]
        raise NoProgress(f"{self.task.id}: revisão não aprovada após {MAX_CORRECTIONS} correções. Parado.")

    def _prepare(self) -> bool:
        """Plan and prove RED. Return whether RED was waived."""
        if self.task.trivial:
            self.red = "Exceção ao RED: tarefa marcada como trivial no backlog"
            return True
        plan = self._stage(PLANNER, accept=self._check_plan)
        self.criteria = plan_criteria(plan)
        if plan["version"] == "0.3.0":
            self.planned = {item["path"] for item in plan["files"]}
        if "exception" in plan:
            self.red = "RED: dispensado pelo plano, motivo nas alegações"
            self.exception = f"Exceção ao RED do plano: {one_line(plan['exception'])} · {self.stages[-1]['handoff']}"
            return True
        red = self._stage(TESTER, accept=self._check_tests)["red"]
        commit = self.stages[-1]["commit"]
        self.red = f"RED confirmado em {commit}: gate {red['gate']} · {red['test']} · {red['cause']}"
        return False

    def _stage(self, role: str, details: Sequence[str] = (),
               accept: Callable[[dict, str], None] = lambda handoff, own: None, *,
               facts: Sequence[str] = (), claims: Sequence[str] = ()) -> dict:
        """Open sessions of one role until the Runner accepts a handoff, a failure repeats or the limit ends.

        A resumed flow first returns, without sessions, the handoffs that were already accepted.
        """
        if self.recorded:
            stage, handoff = self.recorded.pop(0)
            if stage["role"] != role:
                raise refused(self.task.id, f"etapas fora de ordem: {stage['role']} registrado onde o fluxo exige {role}")
            self.stages.append(stage)
            return handoff
        resumption, self.resumption = self.resumption, None
        # What only the next session is told. A recovery replaces it.
        notes: list[str] = []
        if resumption:
            start, notes = self._reopen(role, resumption)
        else:
            start = git(self.root, "rev-parse", "HEAD")
            self.delivery.authorize(self.task.id, role)
        failures: set[tuple[str, str]] = set()
        scope = [f"Commit inicial do papel: {start}"] if role != REVIEWER or resumption else []
        justified = altered_tests(self.root, self.stages) if role == DEVELOPER else {}
        if role == DEVELOPER:
            scope.append("Testes já justificados em etapas aceitas: " + listed(
                f"{path} ({', '.join(stage['handoff'] for stage in stages)})" for path, stages in justified.items()))
        for attempt in itertools.count(1):
            self.delivery.execution.attend()
            self.sessions += 1
            own = handoff_path(self.task.id, self.sessions, role)
            self.delivery.execution.open(role, start, self.sessions, attempt)
            try:
                handoff = self._session(role, attempt, own, start, set(justified), [*details, *scope, *notes], accept,
                                        facts, claims)
            except HarnessError as exc:
                if cause_of(exc) not in WAITING:
                    raise
                raise self._suspension(role, exc) from exc
            except (RecoverableError, GateFailure) as exc:
                limit = self.delivery.recoveries
                if role == REVIEWER or not limit:
                    raise
                # The path changes in every session. The output of a gate counts without being shown.
                failure = fingerprint(str(exc).replace(own, "")), getattr(exc, "fingerprint", "")
                if failure in failures:
                    raise NoProgress(f"{self.task.id}: {role} sem progresso, a mesma falha se repetiu: {exc}") from exc
                if self.recoveries == limit:
                    raise NoProgress(f"{self.task.id}: limite de {limit} recuperações atingido: {exc}") from exc
                self.delivery.authorize(self.task.id, role)
                failures.add(failure)
                self.recoveries += 1
                self.delivery.execution.recover(limit - self.recoveries)
                self.delivery.records.recovery(cause_of(exc), self.recoveries, limit)
                print(f"{self.task.id}: recuperação {self.recoveries} de {limit} · {role} · {exc}", flush=True)
                rejected = own if changes(self.root, start, "HEAD").get(own) in ("A", "M") else "nenhum"
                # One line per field, so a reason cannot introduce another field in the prompt.
                notes = [f"Recuperação do papel: {' '.join(telemetry.mask(str(exc)).split())}",
                         f"Handoff recusado: {rejected}",
                         f"Testes existentes alterados pelo papel: {listed(self._altered(start))}"]
                if isinstance(exc, GateFailure):
                    notes.insert(2, f"Testes que falharam: {failed_note(exc)}")
                continue
            head = git(self.root, "rev-parse", "HEAD")
            self.stages.append({"role": role, "base": start, "handoff": own, "commit": head})
            self._record(role, handoff, own, head)
            return handoff

    def _suspension(self, role: str, error: HarnessError) -> Waiting | NoProgress:
        """Turn a lack of quota or of provider into a wait, until the provider fails too many times in a row."""
        count = self.delivery.execution.waits(error.cause) + 1
        resumes_at = error.renews_at
        if error.cause == PROVIDER:
            if count > len(PROVIDER_WAITS):
                return NoProgress(f"{self.task.id}: {role} parou após {len(PROVIDER_WAITS)} esperas seguidas pelo "
                                  f"provedor: {error}")
            resumes_at = later(PROVIDER_WAITS[count - 1])
        provider = self.delivery.agents[role].harness.name
        return Waiting(f"{self.task.id}: {role} em espera · causa {error.cause} · provedor {provider} · "
                       f"{f'retomada a partir de {resumes_at}' if resumes_at else 'renovação não informada'}. "
                       f"Continue com run --resume. {error}", error.cause, provider, resumes_at, count)

    def _reopen(self, role: str, resumption: Resumption) -> tuple[str, list[str]]:
        """Check what the pending role finds, repeat the evidence and only then adopt the record.

        Return the initial commit of the role and what its prompt says about the interruption.
        """
        stage, pending = resumption.document["task"]["stage"], resumption.pending
        # An approved review and a wait for a person are recorded as already in the verification.
        verifying = (stage == VERIFICATION and bool(pending or role == REVIEWER)) or (stage == HUMAN_WAIT and pending)
        if (stage != role and not verifying) or (pending and pending["role"] != role):
            raise refused(self.task.id, f"a etapa registrada {stage} não segue dos handoffs aceitos, que pedem {role}")
        state = self._state()
        if stage == HUMAN_WAIT:
            raise refused(self.task.id, f"a etapa {stage} exige BLOCKED com [AGUARDA_HUMANO] no backlog")
        expected = ["IN_PROGRESS", *(["DONE"] if role == REVIEWER else []),
                    *([] if resumption.accepted else ["TODO"])]
        if state not in expected:
            raise refused(self.task.id, f"a tarefa está {state} no backlog, e a retomada exige {' ou '.join(expected)}")
        if self.preview:
            raise _Reached(role)
        self.delivery.authorize(self.task.id, role)
        evidence = repeated_evidence(role, resumption)
        print(f"{self.task.id}: retomada em {role} · causa {resumption.cause} · antes da sessão repete "
              f"{evidence or 'nada'}", flush=True)
        if evidence == RED_EVIDENCE:
            self.delivery.confirm_red(resumption.accepted[-1][1]["red"])
        elif evidence == GATE_EVIDENCE:
            self.delivery.check_gates(self.root)
        self.delivery.execution.adopt(resumption.document)
        self.delivery.records.begin(self.task.id, self.delivery.execution.document)
        start = pending["base"] if pending else git(self.root, "rev-parse", "HEAD")
        notes = [f"Retomada do ciclo: {resumption.cause}",
                 f"Commits não aceitos: {', '.join(resumption.commits) or 'nenhum'}",
                 f"Testes existentes alterados pelo papel: {listed(self._altered(start))}"]
        snapshot = resumption.document["task"].get("snapshot")
        if snapshot and snapshot["role"] == role:
            for item in [*snapshot.get("earlier", []), snapshot]:
                notes.append(f"Trabalho parcial para consulta: {item['ref']}")
        if state == "DONE":
            notes.append("Backlog em DONE por revisão não aceita: ao pedir correção, volte a tarefa para IN_PROGRESS")
        return start, notes

    def _record(self, role: str, handoff: dict, own: str, head: str) -> None:
        """Save what was accepted as references. The text stays in the committed handoffs."""
        following, fields = transition(role, handoff, own, head, self.corrections_left)
        # Written before the state, so no record names an acceptance without its ref. An approval counts only with the
        # ref written after the final verification.
        if self.delivery.execution.directory and handoff.get("verdict") != "approved":
            git(self.root, "update-ref", accepted_ref(self.task.id, own), head)
        self.delivery.execution.accept(own, head, following, **fields)
        if role == REVIEWER:
            self.delivery.records.review(MAX_CORRECTIONS - self.corrections_left + 1, handoff["verdict"],
                                         review_counts(handoff))

    def _session(self, role: str, attempt: int, own: str, start: str, justified: set[str],
                 details: Sequence[str], accept: Callable[[dict, str], None], facts: Sequence[str] = (),
                 claims: Sequence[str] = ()) -> dict:
        """Run one session and record its numbers, whatever the outcome."""
        agent = self.delivery.agents[role]
        metrics, overage, reported = Metrics(), None, {}
        result = cause = observed = identity = None

        def charge() -> None:
            nonlocal overage
            overage = True
            self.delivery.charge()

        def identify(session: str) -> None:
            nonlocal identity
            # The ID comes from outside, so an unexpected format is left out, as in the execution state.
            if identity is None and SESSION_ID.fullmatch(session) and telemetry.mask(session) == session:
                identity = session
            self.delivery.execution.identify(session)

        prompt = self.delivery.make_prompt(self.task, role, [
            f"Handoff a gravar: {own}", *details, *self._facts(facts), *self._claims(claims),
            *(self._requirement() if role == REVIEWER else [])])
        before = git(self.root, "rev-parse", "HEAD")
        started_at = ended_at = None
        self.delivery.records.session(role, len(self.stages) + 1, self.sessions, attempt)

        def record(metrics: Metrics, result: str | None, cause: str | None = None, **reported) -> telemetry.Record:
            return telemetry.Record(
                self.task.id, role, attempt, agent.harness.name, agent.model, agent.effort, metrics, result,
                cause, overage=overage, stage=len(self.stages) + 1, session=self.sessions, session_id=identity,
                started_at=started_at, ended_at=ended_at, alias=agent.alias, observed_model=observed, **reported)

        def progress(known: Metrics) -> None:
            # The last known consumption stays on disk if the harness or the Runner stops without a result.
            self.delivery.records.progress(record(known, None))

        try:
            try:
                started_at = now()
                session = open_session(agent, role, self.task.id, prompt, self.root, self.delivery.records.log,
                                       identify, charge, lease=self.delivery.lease,
                                       identify_process=self.delivery.execution.identify_process, progress=progress)
                metrics, overage, observed = session.metrics, overage or session.overage, session.observed_model
            except HarnessError as exc:
                # A refused permission replaces the cause, not what the harness reported.
                metrics, overage, observed = exc.metrics, overage or exc.overage, exc.observed_model
                reported = {"renews_at": exc.renews_at, "limit": exc.limit}
                self._check_denials(role, metrics, f" {exc}")
                raise
            finally:
                ended_at = now()
                if overage:
                    self.delivery.charge()
            self._check_denials(role, metrics)
            handoff = self._read_result(role, own, before, start, justified)
            accept(handoff, own)
            result = (telemetry.CHANGES_REQUESTED if handoff.get("verdict") == "changes_requested"
                      else telemetry.ACCEPTED)
            return handoff
        except BaseException as exc:
            result, cause = outcome(exc), cause_of(exc)
            raise
        finally:
            self.delivery.records.record(record(metrics, result, cause, **reported))

    def _check_denials(self, role: str, metrics: Metrics, detail: str = "") -> None:
        if metrics.denials:
            raise PermissionDenied(f"{self.task.id}: {role} teve {metrics.denials} permissão(ões) recusada(s). "
                                   f"Revise a recusa antes de continuar. Parado.{detail}")

    def _read_result(self, role: str, own: str, before: str, start: str, justified: set[str]) -> dict:
        """Validate what the session committed. Only an incomplete handoff can be recovered."""
        BASELINE["check_clean_git"](self.root)
        changed = changes(self.root, before, git(self.root, "rev-parse", "HEAD"))
        outside = [path for path in changed if not in_scope(role, path, own, self.task.id)]
        if outside:
            raise ScopeViolation(f"{self.task.id}: {role} alterou arquivos fora do papel: {', '.join(outside)}. Parado.")
        state = self._state()
        if role != REVIEWER:
            # An improper state stops the cycle even when the handoff is also wrong.
            self._check_state(role, state, "IN_PROGRESS")
        if changed.get(own) in (None, "D"):
            raise RecoverableError(f"{self.task.id}: {role} não gravou {own} nesta sessão.")
        try:
            handoff = read_handoff(git(self.root, "show", f"HEAD:{own}"), role, self.task.id, own)
        except ConfigError as exc:
            raise RecoverableError(str(exc)) from exc
        except UnicodeDecodeError:
            raise RecoverableError(f"{own}: o handoff precisa estar em UTF-8.") from None
        if handoff["version"] != HANDOFF_VERSION:
            raise RecoverableError(f"{own}: uma sessão nova grava o handoff na versão {HANDOFF_VERSION}.")
        if role == REVIEWER:
            self._check_state(role, state, "DONE" if handoff["verdict"] == "approved" else "IN_PROGRESS")
        if role != REVIEWER:
            self._check_declaration(role, handoff, own, start, justified)
        return handoff

    def _check_declaration(self, role: str, handoff: dict, own: str, start: str, justified: set[str]) -> None:
        """Git says which tests changed. The handoff only justifies them."""
        altered = self._altered(start)
        declared = {item["path"] for item in handoff.get("test_changes", ())}
        missing, surplus = altered - declared, declared - altered - justified
        if missing or surplus:
            # HEAD stays out of the reason, because it would hide a repeated failure.
            raise RecoverableError(f"{own}: test_changes de {role} difere dos testes existentes alterados desde "
                                   f"{start}. Testes sem justificativa: {listed(missing)}. "
                                   f"Declarações excedentes: {listed(surplus)}.")
        repeated = (declared & justified) - altered
        if repeated:
            print(f"Aviso: {own} declara de novo testes já justificados em etapa aceita e não alterados nesta: "
                  f"{listed(repeated)}", flush=True)

    def _altered(self, start: str) -> set[str]:
        """Compare with the start of the role, so a later attempt still declares what an earlier one changed."""
        return existing_tests(changes(self.root, start, "HEAD"))

    def _check_state(self, role: str, state: str | None, expected: str) -> None:
        if state != expected:
            raise DeliveryError(f"{self.task.id}: {role} deixou o estado {state!r}; esperado {expected}. Parado.")

    def _state(self) -> str | None:
        content = (git(self.root, "show", f"HEAD:{BACKLOG}") if self.preview
                   else (self.root / BACKLOG).read_text(encoding="utf-8"))
        tasks = parse_tasks(content)
        BASELINE["check_pending_tasks"]([task for task in tasks if task.id != self.task.id])
        current = next((task for task in tasks if task.id == self.task.id), None)
        if current and current.state == "BLOCKED" and current.human_wait:
            # No review follows, so the next attempt must not inherit a weaker test.
            altered = existing_tests(changes(self.root, self.base, git(self.root, "rev-parse", "HEAD")))
            if altered:
                raise DeliveryError(f"{self.task.id}: espera humana com testes existentes alterados sem revisão: "
                                    f"{', '.join(sorted(altered))}. Parado.")
            raise HumanWait
        return current.state if current else None

    def _check_plan(self, plan: dict, own: str) -> None:
        """A planned file exists in the commit of the session, unless the plan marks it as new."""
        if plan["version"] != "0.3.0":
            return
        missing = [item["path"] for item in plan["files"]
                   if not item.get("new") and not versionable(self.root, item["path"])]
        if missing:
            raise RecoverableError(f"{own}: arquivo do plano não encontrado, marque new se for novo: "
                                   f"{', '.join(missing)}.")

    def _check_tests(self, tested: dict, own: str) -> None:
        """The tests cover criteria of the accepted plan, checked before RED runs again."""
        unknown = sorted({criterion for item in tested.get("tests", ()) for criterion in item["criteria"]}
                         - set(self.criteria or ()))
        if unknown:
            raise RecoverableError(f"{own}: critério fora do plano em tests: {', '.join(unknown)}.")
        self.delivery.confirm_red(tested["red"])

    def _facts(self, extra: Sequence[str]) -> list[str]:
        """What the Runner checked in Git and in its own gates, before the session opens. No output or free text."""
        head = git(self.root, "rev-parse", "HEAD")
        lines = [f"## {FACTS}", f"Commit inicial da tarefa: {self.base}", f"Commit atual: {head}"]
        for stage in self.stages:
            changed = changes(self.root, stage["base"], stage["commit"])
            lines.append(f"Etapa aceita: {stage['role']} · {stage['handoff']} · {stage['base']}..{stage['commit']} · "
                         + (", ".join(f"{status} {path}" for path, status in sorted(changed.items())) or "nenhum"))
        added = removed = files = 0
        for row in git(self.root, "diff", "--numstat", "--no-renames", self.base, head).splitlines():
            plus, minus, _ = row.split("\t", 2)
            files += 1
            added += int(plus) if plus.isdigit() else 0
            removed += int(minus) if minus.isdigit() else 0
        lines += [f"Diferença desde o commit inicial: {files} arquivo(s) · +{added} · -{removed}", self.red]
        ran = [event for event in self.delivery.records.events
               if event["event"] == "gate" and event.get("task") == self.task.id]
        lines += [f"Gate executado: {event['commit']} · {event['gate']} · {event['status']} · "
                  f"{event['duration_seconds'] or 0:.1f}s" for event in ran] or [
            "Gates da etapa task executados pelo Runner: nenhum nesta execução; a confirmação do RED fica na linha RED"]
        history = altered_tests(self.root, self.stages)
        lines.append(f"Testes existentes alterados: {listed(history)}")
        lines += [f"Mudança em teste existente: {path} · {stage['role']} · "
                  f"{'remoção' if stage['removed'] else 'alteração'} · {stage['base']}..{stage['commit']} · "
                  f"{stage['handoff']}" for path, stages in sorted(history.items()) for stage in stages]
        return [*lines, *extra]

    def _claims(self, extra: Sequence[str]) -> list[str]:
        """Conclusions of earlier roles, each with the handoff it comes from."""
        return [f"## {CLAIMS}",
                f"Handoffs anteriores: {', '.join(stage['handoff'] for stage in self.stages) or 'nenhum'}",
                *([self.exception] if self.exception else []), *extra]

    def _requirement(self) -> list[str]:
        """The backlog row and its linked sections at the initial commit, and their difference up to HEAD."""
        def show(revision: str, path: str) -> str | None:
            try:
                return git(self.root, "show", f"{revision}:{path}")
            except Exception:
                return None

        def row(text: str | None) -> str | None:
            return next((line for line in (text or "").splitlines() if line.startswith(f"| {self.task.id} |")), None)

        def stateless(line: str | None) -> str | None:
            return None if line is None else "|".join(cell for index, cell in enumerate(line.split("|")) if index != 2)

        lines = [f"## {REQUIREMENT}", f"Commit do requisito: {self.base}"]
        original, current = row(show(self.base, BACKLOG)), row(show("HEAD", BACKLOG))
        if original is None:
            return [*lines, f"Linha da tarefa em {BACKLOG} no commit inicial: inexistente"]
        lines += [f"Linha da tarefa em {BACKLOG}:", *quoted([original])]
        diffs = []
        if stateless(original) != stateless(current):
            diffs += difflib.unified_diff([original], [current] if current else [], BACKLOG, BACKLOG, lineterm="")
        for target, anchor in re.findall(r"\]\(([^)#\s:]+\.md)#([^)\s]+)\)", original):
            path = os.path.normpath(f"docs/{target}")
            before = section(show(self.base, path), anchor)
            if before is None:
                lines.append(f"Seção {path}#{anchor} no commit inicial: inexistente")
                continue
            lines += [f"Seção {path}#{anchor}:", *quoted(before)]
            after = section(show("HEAD", path), anchor)
            if before != after:
                diffs += difflib.unified_diff(before, after or [], path, path, lineterm="")
        lines.append(f"Requisito alterado desde o commit inicial: {'sim' if diffs else 'não'}")
        return [*lines, *diffs]

    def _unplanned(self, deviations: set[str]) -> str:
        """Files that the accepted developer stages changed outside the plan without a declared deviation."""
        if self.planned is None:
            return "não verificado"
        changed = {path for stage in self.stages if stage["role"] == DEVELOPER
                   for path in changes(self.root, stage["base"], stage["commit"])}
        return listed(path for path in changed - self.planned - deviations
                      if path not in TRACKING and not path.startswith(f"{HANDOFFS}/"))

    def _check_development(self, developed: dict, own: str, findings: list[str]) -> None:
        answered = [item["finding"] for item in developed.get("resolutions", ())]
        if sorted(answered) != sorted(findings):
            raise RecoverableError(f"{own}: responda exatamente aos achados da revisão "
                                   f"({', '.join(findings) or 'nenhum'}).")
        missing = [path for path in developed["evidence"] if not versionable(self.root, path)]
        if missing:
            raise RecoverableError(f"{own}: evidência não encontrada: {', '.join(missing)}.")
        self.delivery.check_gates(self.root)

    def _check_review(self, review: dict, own: str, exempt: bool, altered: set[str], previous: list[str]) -> None:
        if {item["path"] for item in review.get("test_changes", ())} != altered:
            raise DeliveryError(f"{own}: test_changes precisa avaliar exatamente os testes existentes alterados "
                                f"({listed(altered)}).")
        if ("exception" in review) != exempt:
            raise DeliveryError(f"{own}: avalie a exceção ao RED em exception somente quando ela existir.")
        self._check_criteria(review, own)
        answered = {item["finding"]: item["status"] for item in review.get("previous_findings", ())}
        if sorted(answered) != sorted(previous):
            raise DeliveryError(f"{own}: previous_findings precisa avaliar exatamente os achados da revisão anterior "
                                f"({', '.join(previous) or 'nenhum'}).")
        current = {item["id"] for item in review.get("findings", ())}
        persisting = {finding for finding, status in answered.items() if status == "persists"}
        if persisting - current or (set(answered) - persisting) & current:
            raise DeliveryError(f"{own}: repita em findings somente os achados anteriores marcados persists "
                                f"({listed(persisting)}).")

    def _check_criteria(self, review: dict, own: str) -> None:
        """The review judges each criterion of the plan once, and a finding names one of them or none."""
        judged = [item["criterion"] for item in review["criteria"]]
        expected = self.criteria if self.criteria is not None else [f"C{number}" for number in range(1, len(judged) + 1)]
        if sorted(judged) != sorted(expected):
            raise DeliveryError(f"{own}: criteria precisa avaliar exatamente os critérios do plano "
                                f"({', '.join(expected)}).")
        unknown = [item["id"] for item in review.get("findings", ()) if item["criterion"] not in (None, *expected)]
        if unknown:
            raise DeliveryError(f"{own}: achados com critério fora do plano: {', '.join(unknown)}.")
