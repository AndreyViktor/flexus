"""Deliver one task through separate role sessions joined by validated handoffs.

The Runner owns the order, the RED and GREEN executions and the limits. The meaning of a plan, a test or a review
belongs to the roles.
"""
from __future__ import annotations

import itertools
import json
from pathlib import Path
import re
from typing import Callable, Iterable, Sequence

from jsonschema import Draft202012Validator

from flexus_config.configuration import ConfigError, unique_json_object, validate
from providers import Agent, HarnessError
from providers.contract import DELIVERY, HUMAN, NO_PROGRESS, PERMISSION, SECURITY, Metrics, Session, cause_of
from runner import telemetry
from runner.backlog import BASELINE, Task, parse_tasks
from runner.gates import GateFailure, fingerprint, versionable
from runner.state import VERIFICATION, Execution

git = BASELINE["git"]
ROLES = PLANNER, TESTER, DEVELOPER, REVIEWER = ("technical_planner", "tester", "developer", "reviewer")
SCHEMA = Path(__file__).resolve().parents[1] / "schemas/handoff-0.1.0.schema.json"
HANDOFFS = "docs/handoffs"
BACKLOG = "docs/TASKS.md"
TRACKING = (BACKLOG, "docs/PROGRESS.md")
MAX_CORRECTIONS = 2
MAX_RECOVERIES = 3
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


def outcome(error: BaseException) -> str:
    """Name the result of a session that was not accepted."""
    if isinstance(error, PermissionDenied):
        return telemetry.DENIED
    if isinstance(error, (RecoverableError, GateFailure)):
        return telemetry.REJECTED
    return telemetry.HUMAN_WAIT if isinstance(error, HumanWait) else telemetry.FAILED


def open_session(agent: Agent, role: str, task_id: str, prompt: str, root: Path,
                 log: Callable[[str, str], None] = lambda title, text: None,
                 identify: Callable[[str], None] = lambda session: None) -> Session:
    """Run one session. What the agent says goes to the log and never to the terminal."""
    def report(kind: str, text: str) -> None:
        if kind == "started":
            print(f"Sessão {text}", flush=True)
            identify(text)
        elif kind == "warning":
            print(f"Aviso: {text}", flush=True)
        else:
            log(f"{task_id} · {role} · {kind}", text)

    print(f"Nova sessão {agent.harness.label} para {task_id} · {role} · "
          + " · ".join(filter(None, (agent.model, agent.effort))), flush=True)
    try:
        session = agent.harness.launch(prompt, root, agent.model, report, agent.effort)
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
    definitions = json.loads(SCHEMA.read_text(encoding="utf-8"))["$defs"]
    validate(handoff, Draft202012Validator({"$ref": f"#/$defs/{role}", "$defs": definitions}), label)
    if handoff["task"] != task_id:
        raise ConfigError(f"{label}: handoff de {handoff['task']} em vez de {task_id}.")
    return handoff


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


def listed(paths: Iterable[str]) -> str:
    return ", ".join(sorted(paths)) or "nenhum"


def in_scope(role: str, path: str, own: str) -> bool:
    if path in (own, *TRACKING):
        return True
    if path.startswith(f"{HANDOFFS}/"):
        return False
    return role == DEVELOPER or (role == TESTER and bool(TEST_FILE.search(path)))


class Delivery:
    """check_gates validates HEAD in the task stage. confirm_red proves the failure that a tester declared.

    Recoveries is the number of extra sessions that the operator authorized for each task. Without allow_overage,
    no session follows one that used paid extra usage, in this task or in the next ones.
    """

    def __init__(self, root: Path, agents: dict[str, Agent], make_prompt: Callable[[Task, str, list[str]], str],
                 check_gates: Callable[[Path], None], confirm_red: Callable[[dict], None], *,
                 recoveries: int = 0, allow_overage: bool = False,
                 records: telemetry.Telemetry | None = None, execution: Execution | None = None):
        self.root = root
        self.agents = agents
        self.make_prompt = make_prompt
        self.check_gates = check_gates
        self.confirm_red = confirm_red
        self.recoveries = recoveries
        self.allow_overage = allow_overage
        self.overage = False
        self.records = records or telemetry.Telemetry()
        self.execution = execution or Execution()

    def check(self) -> None:
        for harness in {agent.harness.name: agent.harness for agent in self.agents.values()}.values():
            harness.check()

    def authorize(self, task_id: str, role: str) -> None:
        """Refuse a session that would follow paid extra usage without authorization."""
        if self.overage and not self.allow_overage:
            raise OverageNotAuthorized(f"{task_id}: o harness informou uso excedente pago. A sessão de {role} não foi "
                                       "aberta. Use --allow-overage para autorizar esse custo. Parado.")

    def __call__(self, task: Task) -> None:
        try:
            Flow(self, task).run()
        except HumanWait:
            self.execution.wait()
            print(f"{task.id}: fluxo interrompido por espera humana.", flush=True)


class Flow:
    """State of one delivery."""

    def __init__(self, delivery: Delivery, task: Task):
        self.delivery = delivery
        self.root = delivery.root
        self.task = task
        self.base = git(self.root, "rev-parse", "HEAD")
        # Accepted stages, in the format of `task.roles` in the execution state.
        self.stages: list[dict] = []
        self.sessions = 0
        self.recoveries = 0
        self.corrections_left = MAX_CORRECTIONS

    def run(self) -> None:
        origin, exempt = self._prepare()
        findings: list[str] = []
        correction: list[str] = []
        for self.corrections_left in range(MAX_CORRECTIONS, -1, -1):
            self._stage(DEVELOPER, [origin, *correction],
                        lambda handoff, own: self._check_development(handoff, own, findings))
            history = altered_tests(self.root, self.stages)
            review = self._stage(REVIEWER, [
                origin, f"Gates da etapa task aprovados em: {git(self.root, 'rev-parse', 'HEAD')}",
                f"Testes existentes alterados: {listed(history)}",
                *(f"Mudança em teste existente: {path} · {stage['role']} · "
                  f"{'remoção' if stage['removed'] else 'alteração'} · {stage['base']}..{stage['commit']} · "
                  f"{stage['handoff']}" for path, stages in sorted(history.items()) for stage in stages)],
                lambda handoff, own: self._check_review(handoff, own, exempt, set(history)))
            if review["verdict"] == "approved":
                return
            findings = [item["id"] for item in review["findings"]]
            correction = [f"Correção dirigida: {self.stages[-1]['handoff']}"]
        raise NoProgress(f"{self.task.id}: revisão não aprovada após {MAX_CORRECTIONS} correções. Parado.")

    def _prepare(self) -> tuple[str, bool]:
        """Plan and prove RED. Return what the next roles need to know and whether RED was waived."""
        if self.task.trivial:
            return "Exceção ao RED: tarefa marcada como trivial no backlog", True
        plan = self._stage(PLANNER)
        if "exception" in plan:
            return f"Exceção ao RED: {plan['exception']}", True
        red = self._stage(TESTER, accept=lambda handoff, _: self.delivery.confirm_red(handoff["red"]))["red"]
        commit = git(self.root, "rev-parse", "HEAD")
        return f"RED confirmado em {commit}: gate {red['gate']} · {red['test']} · {red['cause']}", False

    def _stage(self, role: str, details: Sequence[str] = (),
               accept: Callable[[dict, str], None] = lambda handoff, own: None) -> dict:
        """Open sessions of one role until the Runner accepts a handoff, a failure repeats or the limit ends."""
        start = git(self.root, "rev-parse", "HEAD")
        failures: set[tuple[str, str]] = set()
        recovery: list[str] = []
        scope = [] if role == REVIEWER else [f"Commit inicial do papel: {start}"]
        justified = altered_tests(self.root, self.stages) if role == DEVELOPER else {}
        if role == DEVELOPER:
            scope.append("Testes já justificados em etapas aceitas: " + listed(
                f"{path} ({', '.join(stage['handoff'] for stage in stages)})" for path, stages in justified.items()))
        self.delivery.authorize(self.task.id, role)
        for attempt in itertools.count(1):
            self.sessions += 1
            own = f"{HANDOFFS}/{self.task.id}/{self.sessions}-{role}.json"
            self.delivery.execution.open(role, start, self.sessions, attempt)
            try:
                handoff = self._session(role, attempt, own, start, set(justified),
                                        [*details, *scope, *recovery], accept)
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
                print(f"{self.task.id}: recuperação {self.recoveries} de {limit} · {role} · {exc}", flush=True)
                refused = own if changes(self.root, start, "HEAD").get(own) in ("A", "M") else "nenhum"
                # One line per field, so a reason cannot introduce another field in the prompt.
                recovery = [f"Recuperação do papel: {' '.join(telemetry.mask(str(exc)).split())}",
                            f"Handoff recusado: {refused}",
                            f"Testes existentes alterados pelo papel: {listed(self._altered(start))}"]
                continue
            head = git(self.root, "rev-parse", "HEAD")
            self.stages.append({"role": role, "base": start, "handoff": own, "commit": head})
            self._record(role, handoff, own, head)
            return handoff

    def _record(self, role: str, handoff: dict, own: str, head: str) -> None:
        """Save what was accepted as references. The text stays in the committed handoffs."""
        following, fields = VERIFICATION, {}
        if role == PLANNER:
            following = DEVELOPER if "exception" in handoff else TESTER
        elif role == TESTER:
            # The gate was found in the pinned catalog, so its ID is not free text.
            following, fields = DEVELOPER, {"red": {"gate": handoff["red"]["gate"], "commit": head, "handoff": own}}
        elif role == DEVELOPER:
            following, fields = REVIEWER, {"approved_commit": head}
        elif handoff["verdict"] != "approved":
            # Without corrections left, the refused review stays as the last stage.
            following = DEVELOPER if self.corrections_left else REVIEWER
            fields = {"correction": own, "corrections_left": max(self.corrections_left - 1, 0)}
        self.delivery.execution.accept(own, head, following, **fields)

    def _session(self, role: str, attempt: int, own: str, start: str, justified: set[str],
                 details: Sequence[str], accept: Callable[[dict, str], None]) -> dict:
        """Run one session and record its numbers, whatever the outcome."""
        agent = self.delivery.agents[role]
        metrics, overage, reported = Metrics(), None, {}
        result = cause = None
        prompt = self.delivery.make_prompt(self.task, role, [
            f"Commit inicial da tarefa: {self.base}", f"Handoff a gravar: {own}",
            f"Handoffs anteriores: {', '.join(stage['handoff'] for stage in self.stages) or 'nenhum'}", *details])
        before = git(self.root, "rev-parse", "HEAD")
        try:
            try:
                session = open_session(agent, role, self.task.id, prompt, self.root, self.delivery.records.log,
                                       self.delivery.execution.identify)
                metrics, overage = session.metrics, session.overage
            except HarnessError as exc:
                # A refused permission replaces the cause, not what the harness reported.
                metrics, overage, reported = exc.metrics, exc.overage, {"renews_at": exc.renews_at, "limit": exc.limit}
                self._check_denials(role, metrics, f" {exc}")
                raise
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
            self.delivery.overage = self.delivery.overage or overage is True
            self.delivery.records.record(telemetry.Record(
                self.task.id, role, attempt, agent.harness.name, agent.model, agent.effort, metrics, result,
                cause, overage=overage, **reported))

    def _check_denials(self, role: str, metrics: Metrics, detail: str = "") -> None:
        if metrics.denials:
            raise PermissionDenied(f"{self.task.id}: {role} teve {metrics.denials} permissão(ões) recusada(s). "
                                   f"Revise a recusa antes de continuar. Parado.{detail}")

    def _read_result(self, role: str, own: str, before: str, start: str, justified: set[str]) -> dict:
        """Validate what the session committed. Only an incomplete handoff can be recovered."""
        BASELINE["check_clean_git"](self.root)
        changed = changes(self.root, before, git(self.root, "rev-parse", "HEAD"))
        outside = [path for path in changed if not in_scope(role, path, own)]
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
        tasks = parse_tasks((self.root / BACKLOG).read_text(encoding="utf-8"))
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

    def _check_development(self, developed: dict, own: str, findings: list[str]) -> None:
        answered = [item["finding"] for item in developed.get("resolutions", ())]
        if sorted(answered) != sorted(findings):
            raise RecoverableError(f"{own}: responda exatamente aos achados da revisão "
                                   f"({', '.join(findings) or 'nenhum'}).")
        missing = [path for path in developed["evidence"] if not versionable(self.root, path)]
        if missing:
            raise RecoverableError(f"{own}: evidência não encontrada: {', '.join(missing)}.")
        self.delivery.check_gates(self.root)

    def _check_review(self, review: dict, own: str, exempt: bool, altered: set[str]) -> None:
        if {item["path"] for item in review.get("test_changes", ())} != altered:
            raise DeliveryError(f"{own}: test_changes precisa avaliar exatamente os testes existentes alterados "
                                f"({listed(altered)}).")
        if ("exception" in review) != exempt:
            raise DeliveryError(f"{own}: avalie a exceção ao RED em exception somente quando ela existir.")
