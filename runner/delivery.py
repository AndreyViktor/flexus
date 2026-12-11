"""Deliver one task through separate role sessions joined by validated handoffs.

The Runner owns the order, the RED and GREEN executions and the limits. The meaning of a plan, a test or a review
belongs to the roles.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Callable

from jsonschema import Draft202012Validator

from flexus_config.configuration import ConfigError, unique_json_object, validate
from providers import Agent, HarnessError
from providers.contract import Metrics
from runner.backlog import BASELINE, Task, parse_tasks
from runner.gates import versionable

git = BASELINE["git"]
ROLES = PLANNER, TESTER, DEVELOPER, REVIEWER = ("technical_planner", "tester", "developer", "reviewer")
SCHEMA = Path(__file__).resolve().parents[1] / "schemas/handoff-0.1.0.schema.json"
HANDOFFS = "docs/handoffs"
BACKLOG = "docs/TASKS.md"
TRACKING = (BACKLOG, "docs/PROGRESS.md")
MAX_CORRECTIONS = 2
TEST_FILE = re.compile(r"(^|/)((?i:tests?|__tests__|__snapshots__|e2e)|[^/]*Tests)/|(^|/)(test_|conftest\.)[^/]*$"
                       r"|[._-](test|spec)\.[^/.]+$|Tests?\.swift$")


class DeliveryError(RuntimeError):
    """A session broke the role contract. Its commits and the backlog state are preserved."""


class HumanWait(Exception):
    """A role recorded a wait for a person, which ends the flow without an error."""


def report(kind: str, text: str) -> None:
    prefix = {"started": "Sessão ", "warning": "Aviso: "}.get(kind, "")
    print(f"{prefix}{text}", flush=True)


def describe(metrics: Metrics) -> str:
    parts = [f"{metrics.duration_seconds:.1f}s"]
    for label, value in (("tokens de entrada", metrics.input_tokens), ("em cache", metrics.cached_input_tokens),
                         ("de saída", metrics.output_tokens), ("recusas", metrics.denials)):
        if value is not None:
            parts.append(f"{label} {value}")
    if metrics.cost_usd is not None:
        parts.append(f"custo estimado US$ {metrics.cost_usd:.4f}")
    return " · ".join(parts)


def open_session(agent: Agent, role: str, task_id: str, prompt: str, root: Path) -> None:
    print(f"Nova sessão {agent.harness.label} para {task_id} · {role} · {agent.model}", flush=True)
    try:
        session = agent.harness.launch(prompt, root, agent.model, report)
    except HarnessError as exc:
        raise HarnessError(f"{exc} {task_id} interrompida; confira o estado Git.") from exc
    print(f"{task_id}: sessão {session.id} · {describe(session.metrics)}", flush=True)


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


def in_scope(role: str, path: str, own: str) -> bool:
    if path in (own, *TRACKING):
        return True
    if path.startswith(f"{HANDOFFS}/"):
        return False
    return role == DEVELOPER or (role == TESTER and bool(TEST_FILE.search(path)))


class Delivery:
    """check_gates validates HEAD in the task stage. confirm_red proves the failure that a tester declared."""

    def __init__(self, root: Path, agents: dict[str, Agent], make_prompt: Callable[[Task, str, list[str]], str],
                 check_gates: Callable[[Path], None], confirm_red: Callable[[dict], None]):
        self.root = root
        self.agents = agents
        self.make_prompt = make_prompt
        self.check_gates = check_gates
        self.confirm_red = confirm_red

    def check(self) -> None:
        for harness in {agent.harness.name: agent.harness for agent in self.agents.values()}.values():
            harness.check()

    def __call__(self, task: Task) -> None:
        try:
            Flow(self, task).run()
        except HumanWait:
            print(f"{task.id}: fluxo interrompido por espera humana.", flush=True)


class Flow:
    """State of one delivery."""

    def __init__(self, delivery: Delivery, task: Task):
        self.delivery = delivery
        self.root = delivery.root
        self.task = task
        self.base = git(self.root, "rev-parse", "HEAD")
        self.handoffs: list[str] = []
        self.altered_tests: set[str] = set()

    def run(self) -> None:
        origin, exempt = self._prepare()
        findings: list[str] = []
        correction: list[str] = []
        for _ in range(MAX_CORRECTIONS + 1):
            developed = self._session(DEVELOPER, [origin, *correction])
            answered = [item["finding"] for item in developed.get("resolutions", ())]
            if sorted(answered) != sorted(findings):
                raise DeliveryError(f"{self.handoffs[-1]}: responda exatamente aos achados da revisão "
                                    f"({', '.join(findings) or 'nenhum'}).")
            missing = [path for path in developed["evidence"] if not versionable(self.root, path)]
            if missing:
                raise DeliveryError(f"{self.handoffs[-1]}: evidência não encontrada: {', '.join(missing)}.")
            self.delivery.check_gates(self.root)
            review = self._session(REVIEWER, [
                origin, f"Gates da etapa task aprovados em: {git(self.root, 'rev-parse', 'HEAD')}",
                f"Testes existentes alterados: {', '.join(sorted(self.altered_tests)) or 'nenhum'}"])
            self._check_review(review, exempt)
            if review["verdict"] == "approved":
                return
            findings = [item["id"] for item in review["findings"]]
            correction = [f"Correção dirigida: {self.handoffs[-1]}"]
        raise DeliveryError(f"{self.task.id}: revisão não aprovada após {MAX_CORRECTIONS} correções. Parado.")

    def _prepare(self) -> tuple[str, bool]:
        """Plan and prove RED. Return what the next roles need to know and whether RED was waived."""
        if self.task.trivial:
            return "Exceção ao RED: tarefa marcada como trivial no backlog", True
        plan = self._session(PLANNER)
        if "exception" in plan:
            return f"Exceção ao RED: {plan['exception']}", True
        red = self._session(TESTER)["red"]
        self.delivery.confirm_red(red)
        commit = git(self.root, "rev-parse", "HEAD")
        return f"RED confirmado em {commit}: gate {red['gate']} · {red['test']} · {red['cause']}", False

    def _session(self, role: str, details: list[str] | None = None) -> dict:
        own = f"{HANDOFFS}/{self.task.id}/{len(self.handoffs) + 1}-{role}.json"
        details = [f"Commit inicial da tarefa: {self.base}", f"Handoff a gravar: {own}",
                   f"Handoffs anteriores: {', '.join(self.handoffs) or 'nenhum'}", *(details or ())]
        before = git(self.root, "rev-parse", "HEAD")
        prompt = self.delivery.make_prompt(self.task, role, details)
        open_session(self.delivery.agents[role], role, self.task.id, prompt, self.root)
        BASELINE["check_clean_git"](self.root)
        changed = changes(self.root, before, git(self.root, "rev-parse", "HEAD"))
        outside = [path for path in changed if not in_scope(role, path, own)]
        if outside:
            raise DeliveryError(f"{self.task.id}: {role} alterou arquivos fora do papel: {', '.join(outside)}. Parado.")
        state = self._state()
        if changed.get(own) in (None, "D"):
            raise DeliveryError(f"{self.task.id}: {role} não gravou {own} nesta sessão. Parado.")
        handoff = read_handoff(git(self.root, "show", f"HEAD:{own}"), role, self.task.id, own)
        expected = "DONE" if handoff.get("verdict") == "approved" else "IN_PROGRESS"
        if state != expected:
            raise DeliveryError(f"{self.task.id}: {role} deixou o estado {state!r}; esperado {expected}. Parado.")
        if role in (TESTER, DEVELOPER):
            altered = existing_tests(changed)
            if altered != {item["path"] for item in handoff.get("test_changes", ())}:
                raise DeliveryError(f"{own}: test_changes precisa declarar exatamente os testes existentes alterados "
                                    f"({', '.join(sorted(altered)) or 'nenhum'}).")
            self.altered_tests |= altered
        self.handoffs.append(own)
        return handoff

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

    def _check_review(self, review: dict, exempt: bool) -> None:
        own = self.handoffs[-1]
        if {item["path"] for item in review.get("test_changes", ())} != self.altered_tests:
            raise DeliveryError(f"{own}: test_changes precisa avaliar exatamente os testes existentes alterados "
                                f"({', '.join(sorted(self.altered_tests)) or 'nenhum'}).")
        if ("exception" in review) != exempt:
            raise DeliveryError(f"{own}: avalie a exceção ao RED em exception somente quando ela existir.")
