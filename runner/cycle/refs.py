"""Refs where the Runner keeps the initial commits and the accepted handoffs of a cycle."""
from __future__ import annotations

from pathlib import Path
import subprocess

from runner.cycle.backlog import BASELINE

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


def integration_prefix(task_id: str, prefix: str | None = None) -> str:
    """Name the refs of the updates that the Runner made to integrate a task."""
    return f"{prefix or ROOT}/integration/{task_id}/"


def integration_ref(task_id: str, review: str, prefix: str | None = None) -> str:
    """Name the ref of the update of an approval, by the handoff of the review that gave it."""
    return integration_prefix(task_id, prefix) + Path(review).stem


def update_title(task_id: str) -> str:
    """Start of the title of the commit that updates the branch of an execution with its source branch."""
    return f"chore({task_id}): atualizar a branch com "


def update_commits(root: Path, task_id: str, prefix: str | None = None) -> dict[str, str]:
    """Map each update that a ref of the Runner confirms to the commit of the source that it brought.

    An update made on top of another one, because the source moved, is confirmed by the ref of the later one.
    """
    found: dict[str, str] = {}
    refs = git(root, "for-each-ref", "--format=%(objectname)", integration_prefix(task_id, prefix)).split()
    for commit in refs:
        while True:
            parents, _, title = git(root, "log", "-1", "--no-show-signature", "--format=%P%x00%s",
                                    commit).partition("\0")
            parents = parents.split()
            if len(parents) != 2 or not title.startswith(update_title(task_id)):
                break
            found[commit] = parents[1]
            commit = parents[0]
    return found


def compared_base(root: Path, task_id: str, base: str, prefix: str | None = None) -> str:
    """The initial commit of the task or, after updates with the source branch, the source that the last one brought."""
    updates = update_commits(root, task_id, prefix)
    chain = git(root, "rev-list", "--first-parent", f"{base}..HEAD").split() if updates else []
    return next((updates[commit] for commit in chain if commit in updates), base)


def plan_update(root: Path, task_id: str, plan: str, prefix: str | None = None) -> tuple[str, str] | None:
    """The update applied after an accepted plan and the commit of the source that it brought, or None.

    Its ref is named by the handoff of the plan. An update that did not reach HEAD does not count.
    """
    commit = git(root, "for-each-ref", "--format=%(objectname)", integration_ref(task_id, plan, prefix))
    updates = update_commits(root, task_id, prefix)
    while commit in updates:
        if ancestor(root, commit, "HEAD"):
            return commit, updates[commit]
        commit = git(root, "rev-parse", f"{commit}^1")
    return None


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
