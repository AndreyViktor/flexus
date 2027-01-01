"""What a cycle reads from the backlog, in the checkout or in a commit, and what it refuses to see changed there."""
from __future__ import annotations

from pathlib import Path

from providers.contract import INTERRUPTED
from runner.cycle.backlog import (BASELINE, Task, check_records, parse_tasks, validate_acceptance, validate_profiles,
                                  validate_separations, validate_trivial)
from runner.cycle.reading import git
from runner.delivery.delivery import BACKLOG, completed_ref, ref_at
from runner.machine.state import DONE, ENDED, HUMAN_WAIT, Execution, StateError

check_pending_tasks = BASELINE["check_pending_tasks"]
validate_split = BASELINE["validate_split"]


def read_backlog(root: Path, resumed: str | None = None) -> list[Task]:
    """Only the task of a resumed cycle may be in progress."""
    path = root / BACKLOG
    tasks = parse_tasks(path.read_text(encoding="utf-8"))
    check_records(tasks, path.parent)
    check_pending_tasks([task for task in tasks if task.id != resumed])
    return tasks


def backlog_at(root: Path, revision: str) -> list[Task]:
    try:
        return parse_tasks(git(root, "show", f"{revision}:{BACKLOG}"))
    except RuntimeError as exc:
        raise RuntimeError(f"Retomada recusada: o backlog do commit {revision[:12]} não pode ser lido.") from exc


def unmet(task: Task, by_id: dict[str, Task]) -> list[str]:
    return [dep for dep in task.dependencies if dep not in by_id or by_id[dep].state != "DONE"]


def check_backlog(known: list[Task], updated: list[Task], task_id: str, done: bool) -> None:
    """Refuse what only a person changes in the backlog, comparing with the one that the change started from."""
    validate_acceptance(known, updated)
    validate_trivial(known, updated)
    validate_profiles(known, updated)
    validate_separations(known, updated)
    if done:
        validate_split(known, updated, task_id)


def interrupted_execution(execution: Execution) -> dict | None:
    """Return the record of a task that has not ended. The cycle refuses an unreadable state before writing over it."""
    try:
        document = execution.load()
    except StateError:
        return None
    if document and document["state"] not in ENDED and (document["state"] == "paused"
                                                        or document["task"]["stage"] != HUMAN_WAIT):
        return document
    return None


def opening_backlog(root: Path, execution: Execution) -> list[Task]:
    """The first read of a new cycle also says when an interrupted execution explains what it finds."""
    document = interrupted_execution(execution)
    task_id = document["task"]["id"] if document else None
    states = {task.id: task.state for task in parse_tasks((root / BACKLOG).read_text(encoding="utf-8"))}
    try:
        tasks = read_backlog(root)
    except RuntimeError as exc:
        if states.get(task_id) != "IN_PROGRESS" or document["task"]["stage"] == DONE:
            raise
        raise RuntimeError(f"{exc} Há execução retomável: {task_id}, etapa {document['task']['stage']}, causa "
                           f"{document['cause'] or INTERRUPTED}. Continue com run --resume.") from exc
    if states.get(task_id) == "DONE":
        recorded = document["task"]
        accepted = completed_ref(task_id, execution.refs)
        if recorded["stage"] != DONE or not ref_at(root, accepted, recorded["approved_commit"]):
            print(f"Aviso: {task_id} está DONE no backlog sem revisão aceita pelo Runner: o ciclo parou na etapa "
                  f"{recorded['stage']}. run --resume abre outra revisão.", flush=True)
    return tasks
