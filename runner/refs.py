"""Refs where the Runner keeps the initial commits and the accepted handoffs of a cycle."""
from __future__ import annotations

from pathlib import Path
import subprocess

from runner.backlog import BASELINE

git = BASELINE["git"]
# Ref with the initial commit of the current cycle, written when its first task opens.
# Prefix of the refs of the principal checkout. An execution in a worktree has its own, so none reads another.
ROOT = "refs/flexus"
CYCLE_REF = f"{ROOT}/cycle-base"


def cycle_ref(prefix: str | None = None) -> str:
    return f"{prefix}/cycle-base" if prefix else CYCLE_REF


def ancestor(root: Path, revision: str, descendant: str) -> bool:
    """A commit that does not exist is not an ancestor."""
    return subprocess.run(["git", "merge-base", "--is-ancestor", revision, descendant], cwd=root,
                          capture_output=True).returncode == 0


def task_base_ref(task_id: str, prefix: str | None = None) -> str:
    """Name the ref with the initial commit of the current attempt of a task, written when it opens."""
    return f"{prefix or ROOT}/task-base/{task_id}"


def completed_ref(task_id: str, prefix: str | None = None) -> str:
    """Name the ref that the Runner writes after the final verification of a task."""
    return f"{prefix or ROOT}/completed/{task_id}"


def ref_at(root: Path, ref: str, commit: str) -> bool:
    """Tell whether a ref of the Runner points to exactly this commit. It backs what the record alone cannot."""
    return git(root, "for-each-ref", "--format=%(objectname) %(refname)", ref) == f"{commit} {ref}"


def accepted_prefix(task_id: str, prefix: str | None = None) -> str:
    """Name the refs of the handoffs that the Runner accepted in the current attempt of a task."""
    return f"{prefix or ROOT}/accepted/{task_id}/"


def accepted_ref(task_id: str, handoff: str, prefix: str | None = None) -> str:
    """Name the ref that points to the commit where the Runner accepted this handoff."""
    return accepted_prefix(task_id, prefix) + Path(handoff).stem


def confirmations(root: Path, task_id: str, prefix: str | None = None) -> dict[str, str]:
    """Map each acceptance ref of a task to its commit."""
    lines = git(root, "for-each-ref", "--format=%(refname) %(objectname)", accepted_prefix(task_id, prefix)).splitlines()
    return dict(line.split(" ") for line in lines)


def discard_confirmations(root: Path, task_id: str, prefix: str | None = None) -> None:
    """A new attempt starts with nothing accepted, and its session numbers start again."""
    for ref in confirmations(root, task_id, prefix):
        git(root, "update-ref", "-d", ref)
