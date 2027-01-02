"""Roles, the files that each one may change and the existing tests that a stage altered."""
from __future__ import annotations

from pathlib import Path
import re
from typing import Iterable, Sequence

from runner.cycle.reading import git

ROLES = PLANNER, TESTER, DEVELOPER, REVIEWER = ("technical_planner", "tester", "developer", "reviewer")
# The second review keeps the scope and the handoff schema of the reviewer. ROLES keeps the four roles of every profile.
SECOND_REVIEWER = "second_reviewer"
REVIEWERS = (REVIEWER, SECOND_REVIEWER)
# Neither review learns about the other one.
OTHER_REVIEW = {REVIEWER: SECOND_REVIEWER, SECOND_REVIEWER: REVIEWER}
HANDOFFS = "docs/handoffs"
BACKLOG = "docs/TASKS.md"
TRACKING = (BACKLOG, "docs/PROGRESS.md")
# The reviewer that approves moves the section of its task here, one file per task.
PROGRESS_HISTORY = "docs/history/progress"
# Backlog of the findings that do not block. Only the reviews write it.
FINDINGS = "docs/FINDINGS.md"
TEST_FILE = re.compile(r"(^|/)((?i:tests?|__tests__|__snapshots__|e2e)|[^/]*Tests)/|(^|/)(test_|conftest\.)[^/]*$"
                       r"|[._-](test|spec)\.[^/.]+$|Tests?\.swift$")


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


def in_scope(role: str, path: str, own: str, task_id: str) -> bool:
    if path in (own, *TRACKING):
        return True
    if role in REVIEWERS and path == f"{PROGRESS_HISTORY}/{task_id}.md":
        return True
    if path == FINDINGS:
        return role in REVIEWERS
    if path.startswith(f"{HANDOFFS}/"):
        return False
    return role == DEVELOPER or (role == TESTER and bool(TEST_FILE.search(path)))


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
