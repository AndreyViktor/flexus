"""What a cycle reads from the backlog, in the checkout or in a commit, and what it refuses to see changed there."""
from __future__ import annotations

from pathlib import Path

from runner.backlog import (BASELINE, Task, check_records, parse_tasks, validate_acceptance, validate_profiles,
                            validate_separations, validate_trivial)
from runner.delivery import BACKLOG
from runner.reading import git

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
