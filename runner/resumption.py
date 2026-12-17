"""Check the record of an interrupted delivery against Git and choose what runs again."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re

from flexus_config.configuration import ConfigError
from providers.contract import INTERRUPTED
from runner.backlog import BASELINE
from runner.handoffs import read_handoff
from runner.outcomes import refused
from runner.prompt import listed
from runner.refs import CYCLE_REF, accepted_ref, ancestor, confirmations, ref_at, task_base_ref
from runner.roles import DEVELOPER, PLANNER, REVIEWER, TESTER, changes, handoff_number, handoff_path, outside_role
from runner.state import DONE, VERIFICATION

git = BASELINE["git"]
MAX_CORRECTIONS = 2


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
