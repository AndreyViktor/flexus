"""Continuation of an interrupted cycle: its recorded task, what it still has to report and how that task ends."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from runner.cycle.backlog import BASELINE, Task, effective
from runner.cycle.cycle_backlog import backlog_at, unmet
from runner.cycle.cycle_closing import Closing, pending_entries, recommendation
from runner.cycle.reading import git
from runner.machine.state import DONE, HUMAN_WAIT

if TYPE_CHECKING:
    from runner.cycle.cycle import Executor

check_pending_tasks = BASELINE["check_pending_tasks"]


@dataclass(frozen=True)
class Resumed:
    """The recorded task and what is left of it.

    Known is the backlog of its initial commit. Approved is the commit whose integration is pending. Role and lines
    come from the delivery, for a task that still needs a session.
    """
    document: dict
    task: Task
    known: list[Task]
    concluded: bool
    approved: str | None
    role: str | None = None
    lines: list[str] = field(default_factory=list)

    @property
    def record(self) -> dict:
        return self.document["task"]

    @property
    def cycle(self) -> dict:
        return self.document["cycle"]


def read_resumed(root: Path, document: dict, delivery: Executor | None, *, integrated: bool, prepared: bool,
                 dry_run: bool) -> Resumed:
    """Prepared says that the checkout will be prepared, so the task has to be eligible in HEAD."""
    record = document["task"]
    known = backlog_at(root, record["base"])
    task = next((task for task in known if task.id == record["id"]), None)
    if task is None:
        raise RuntimeError(f"Retomada recusada: {record['id']} não existe no backlog do commit inicial da tarefa.")
    concluded = record["stage"] in (DONE, HUMAN_WAIT) and delivery.confirm(task, document)
    approved = delivery.integration_pending(task, document) if integrated else None
    if prepared:
        _require_eligible(backlog_at(root, "HEAD"), task.id)
    role, lines = None, []
    if not concluded and not approved and (prepared or dry_run):
        role, lines = delivery.preview(task, document)
    return Resumed(document, task, known, concluded, approved, role, lines)


def _require_eligible(committed: list[Task], task_id: str) -> None:
    check_pending_tasks([task for task in committed if task.id != task_id])
    current = {task.id: task for task in effective(committed)}
    if task_id not in current or unmet(current[task_id], current):
        raise RuntimeError(f"Retomada recusada: {task_id} não está elegível no HEAD.")


def restore_pending(resumed: Resumed, tasks: list[Task], selected: list[str] | None, closing: Closing) -> None:
    """Rebuild what the interrupted cycle had to report, from Git and from its queue."""
    root, pending, cycle = closing.root, closing.pending, resumed.cycle
    initial = backlog_at(root, cycle["base"])
    # A worktree also reads what other executions brought to the source branch, which is not of this cycle.
    own = [task for task in tasks if not closing.integration or task.id == resumed.task.id]
    ended = _ended(initial, own, None if resumed.concluded else resumed.task.id)
    if not resumed.approved:
        pending.waiting.extend(entry for task in ended for entry in pending_entries(task))
    for task in ended:
        pending.recommended.extend(recommendation(root, task.id, cycle["base"], git(root, "rev-parse", "HEAD")))
    pending.skipped.extend(_skipped(resumed, tasks, selected or []))


def _ended(initial: list[Task], current: list[Task], resumed: str | None) -> list[Task]:
    """The tasks that the interrupted cycle ended, without the one that it left open."""
    states = {task.id: task.state for task in initial}
    return [task for task in current
            if task.id != resumed and task.state in ("DONE", "BLOCKED") and task.state != states.get(task.id)]


def _skipped(resumed: Resumed, tasks: list[Task], selected: list[str]) -> list[str]:
    """Selected tasks that left the queue without being done were skipped for their dependencies."""
    by_id = {task.id: task for task in effective(tasks)}
    left = selected[:len(selected) - len(resumed.cycle["queue"] or ())]
    return [f"{task_id} (depende de {', '.join(unmet(by_id[task_id], by_id))})" for task_id in left
            if task_id != resumed.task.id and task_id in by_id and by_id[task_id].state == "TODO"]


def continue_task(resumed: Resumed, maximum: int, closing: Closing) -> str | None:
    """End the recorded task. Return its final commit when it had already ended before the interruption."""
    task, base = resumed.task, resumed.record["base"]
    position = f"\n[{resumed.cycle['started']}/{maximum}] {task.id}"
    if resumed.concluded:
        head = _concluded_head(resumed, closing)
        print(f"{task.id}: encerrada antes da interrupção.", flush=True)
        return head
    if resumed.approved:
        print(f"{position} · integração pendente", flush=True)
        closing.execution.adopt(resumed.document)
        closing.records.begin(task.id, closing.execution.document, resumed.document)
        current = next(item for item in backlog_at(closing.root, resumed.approved) if item.id == task.id)
        closing.finish(task, resumed.known, base, resumed.document, (current, resumed.approved))
    else:
        print(f"{position} · retomada", flush=True)
        closing.delivery.resume(task, resumed.document)
        closing.finish(task, resumed.known, base, resumed.document)
    return None


def _concluded_head(resumed: Resumed, closing: Closing) -> str:
    if resumed.record["stage"] != HUMAN_WAIT:
        return git(closing.root, "rev-parse", "HEAD")
    known = closing.received(resumed.task.id, resumed.known, resumed.document)
    _, head = closing.verified_result(resumed.task.id, known, resumed.record["base"])
    return head
