"""Closing of a task in a cycle: its delivery is verified, integrated when there is a source branch, and recorded."""
from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
import re
from typing import TYPE_CHECKING, Callable

from runner import parallel
from runner.cycle.backlog import PENDING, Task, check_records, parse_tasks
from runner.cycle.cycle_backlog import backlog_at, check_backlog, read_backlog
from runner.cycle.reading import git
from runner.cycle.refs import plan_update
from runner.delivery.delivery import BACKLOG, MAX_CORRECTIONS, PLANNER, DeliveryError, NoProgress, completed_ref
from runner.delivery.roles import changes
from runner.machine.integration import Integration, Rejection
from runner.machine.state import DONE, HUMAN_WAIT, Execution
from runner.records import telemetry

if TYPE_CHECKING:
    from runner.cycle.cycle import Executor


@dataclass
class Pending:
    """What the cycle reports to a person when it ends."""
    waiting: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    recommended: list[str] = field(default_factory=list)

    def close(self, root: Path, task: Task, before: str, after: str) -> None:
        """Add what a task that ended between the two commits leaves to a person."""
        self.waiting.extend(pending_entries(task))
        self.recommended.extend(recommendation(root, task.id, before, after))

    def report(self) -> int:
        """Show the end of the cycle and return its exit code."""
        if self.waiting or self.skipped or self.recommended:
            clause = f"; perfis recomendados: {', '.join(self.recommended)}" if self.recommended else ""
            print(f"Pendências: aguardam ação humana: {', '.join(self.waiting) or 'nenhuma'}; "
                  f"dependências: {', '.join(self.skipped) or 'nenhuma'}{clause}.")
            return 2
        print("Ciclo concluído. Revise os commits antes de continuar.")
        return 0


def verify_delivery(root: Path, task_id: str, before: str, after: str) -> None:
    if before == after:
        raise DeliveryError(f"{task_id} marcada DONE sem commit. Parado.")
    messages = git(root, "log", "--format=%s", f"{before}..{after}").splitlines()
    if not any(task_id in message for message in messages):
        raise DeliveryError(f"{task_id} não aparece no título de commit. Parado.")


def pending_entries(task: Task) -> list[str]:
    """What the cycle reports about a task that it ended."""
    if task.state == "BLOCKED":
        return [task.id]
    found = [f"{task.id} → {task.continuation}"] if task.continuation else []
    return found + ([f"{task.id} (aceite manual)"] if task.awaits_person else [])


def recommendation(root: Path, task_id: str, before: str, after: str) -> list[str]:
    """The profile recommended by the last plan of the task committed between the two commits, with its handoff."""
    plan = re.compile(rf"docs/handoffs/{task_id}/(\d+)-{PLANNER}\.json")
    added = [(int(found.group(1)), path) for path, status in changes(root, before, after).items()
             if status == "A" and (found := plan.fullmatch(path))]
    if not added:
        return []
    path = max(added)[1]
    recommended = json.loads(git(root, "show", f"{after}:{path}")).get("profile_recommendation")
    return [f"{task_id} → {recommended['profile']} · {path}"] if recommended else []


@dataclass(frozen=True)
class Closing:
    """Integration is that of an execution in a worktree, whose task enters the source branch before it is DONE."""
    root: Path
    delivery: Executor
    check_clean_git: Callable[[Path], None]
    execution: Execution
    records: telemetry.Telemetry
    integration: Integration | None
    pending: Pending

    def verified_result(self, task_id: str, known: list[Task], before: str) -> tuple[Task, str]:
        """Verify the delivery against the backlog of its initial commit."""
        updated = read_backlog(self.root)
        current = next((item for item in updated if item.id == task_id), None)
        if current is None or current.state not in {"DONE", "BLOCKED"}:
            state = current.state if current else None
            raise DeliveryError(f"{task_id} terminou como {state!r}; corrigir ou tratar bloqueio. Parado.")
        after = git(self.root, "rev-parse", "HEAD")
        verify_delivery(self.root, task_id, before, after)
        self.check_clean_git(self.root)
        check_backlog(known, updated, task_id, current.state == "DONE")
        return current, after

    def received(self, task_id: str, known: list[Task], document: dict | None) -> list[Task]:
        """The backlog of the source that entered after the plan, when there is one, or else the known one."""
        recorded = (self.execution.document or document or {}).get("task", {})
        stages = recorded.get("roles") if recorded.get("id") == task_id else None
        if stages and stages[0]["role"] == PLANNER and stages[0]["handoff"]:
            if found := plan_update(self.root, task_id, stages[0]["handoff"], self.execution.refs):
                return backlog_at(self.root, found[1])
        return known

    def finish(self, task: Task, known: list[Task], before: str, document: dict | None = None,
               verified: tuple[Task, str] | None = None) -> None:
        """Verify and, in a worktree, integrate. A rejected integration delivers a correction and verifies it again."""
        known = self.received(task.id, known, document)
        current, after = verified or self.verified_result(task.id, known, before)
        while True:
            if current.state == "BLOCKED":
                self._hold(current, before, after, document)
                return
            entered = self._enter(task.id, after)
            if not isinstance(entered, Rejection):
                break
            self._correct(task, entered)
            # The update brought what a person changed in the source, so the correction is judged against it.
            current, after = self.verified_result(task.id, backlog_at(self.root, entered.source), before)
        self._conclude(current, before, after, entered)

    def _hold(self, current: Task, before: str, after: str, document: dict | None) -> None:
        """End a task that waits for a person."""
        self.pending.close(self.root, current, before, after)
        if document and not self.execution.document:
            self.execution.adopt(document)
            self.records.begin(current.id, self.execution.document, document)
            self.execution.wait()
        self.execution.conclude(HUMAN_WAIT, after)
        self.records.task_end(telemetry.HUMAN_WAIT, after)
        print(f"{current.id}: aguardando intervenção humana; commit {after[:8]} verificado.", flush=True)

    def _enter(self, task_id: str, after: str) -> str | Rejection:
        """Record the verified commit, then integrate it. Return the final commit or why the source refused it."""
        if not self.execution.document:
            return after
        git(self.root, "update-ref", completed_ref(task_id, self.execution.refs), after)
        return self._integrate(task_id) if self.integration else after

    def _conclude(self, current: Task, before: str, after: str, final: str) -> None:
        self.pending.close(self.root, current, before, after)
        self.execution.conclude(DONE, final)
        self.records.task_end(telemetry.DONE, final, acceptance_pending=current.acceptance == PENDING)
        entered = f" e integrado em {self.integration.source}" if self.integration else ""
        print(f"{current.id}: DONE, commit local {final[:8]} verificado{entered}. Contexto encerrado.", flush=True)

    def _integrate(self, task_id: str) -> str | Rejection:
        integration = self.integration

        def verify(source: str, head: str) -> None:
            updated = parse_tasks(git(self.root, "show", f"{head}:{BACKLOG}"))
            check_records(updated, (self.root / BACKLOG).parent)
            check_backlog(backlog_at(self.root, source), updated, task_id, True)

        stages = self.execution.document["task"]["roles"]
        used = parallel.borrowed(integration.common, integration.record, stages)
        for other, paths in used.items():
            print(f"{task_id}: arquivos fora do plano em uso por {other}: {', '.join(paths)}.", flush=True)
        result = integration.integrate(stages[-1]["handoff"], verify)
        rejected = isinstance(result, Rejection)
        self.records.integration(("conflict" if result.conflicts else "gates") if rejected else "entered",
                                 list(result.conflicts) if rejected else [],
                                 sorted({path for paths in used.values() for path in paths}))
        return result

    def _correct(self, task: Task, rejection: Rejection) -> None:
        """Spend a correction on a rejected integration and reopen the delivery from the record of the execution."""
        recorded = self.execution.document["task"]
        left = recorded["corrections_left"]
        if not left:
            cause = f"conflitos em {', '.join(rejection.conflicts)}" if rejection.conflicts else "gates reprovados"
            raise NoProgress(f"{task.id}: integração recusada ({cause}) sem correção disponível. A branch "
                             f"{self.integration.source} não mudou. Parado.")
        total = recorded.get("workflow", {}).get("corrections", MAX_CORRECTIONS)
        self.integration.reject(rejection)
        self.records.correction(total - left + 1, 0, rejection.review)
        self.delivery.failed_tests = rejection.failed
        print(f"{task.id}: integração recusada; correção dirigida ao developer.", flush=True)
        self.delivery.resume(task, self.execution.load())
