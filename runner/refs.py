"""Refs where the Runner keeps the initial commits and the accepted handoffs of a cycle."""
from __future__ import annotations

from pathlib import Path
import subprocess

from runner.backlog import BASELINE

git = BASELINE["git"]
# Ref with the initial commit of the current cycle, written when its first task opens.
CYCLE_REF = "refs/flexus/cycle-base"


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
