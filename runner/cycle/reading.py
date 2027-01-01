"""Git reads of the Runner with fewer processes (T105).

Only an answer that depends on nothing but the objects named by full commit IDs is kept. HEAD, branches, refs, the
index and the working tree change with a session, a gate, a commit or a branch change, so they are always read.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import re
import subprocess
from typing import NamedTuple

from runner.cycle.backlog import BASELINE

_FULL_ID = re.compile("[0-9a-f]{40}")
_KEPT = 256


def _fixed(args: tuple[str, ...]) -> bool:
    """A diff of names between two commits, or a show or ls-tree of one commit. A diff with one ID reads the tree."""
    command, rest = args[0], args[1:]
    revisions = [arg for arg in (rest[:rest.index("--")] if "--" in rest else rest) if not arg.startswith("-")]
    if command == "diff":
        # Not --numstat, which follows the .gitattributes of the working tree.
        return (("--name-status" in rest or "--name-only" in rest) and len(revisions) == 2
                and all(map(_FULL_ID.fullmatch, revisions)))
    if command == "show":
        commit, colon, _ = rest[0].partition(":") if len(rest) == 1 else ("", "", "")
        return bool(colon and _FULL_ID.fullmatch(commit))
    return command == "ls-tree" and len(revisions) == 1 and bool(_FULL_ID.fullmatch(revisions[0]))


# lru_cache keeps no exception, so a query of an object that does not exist yet is asked again.
@lru_cache(maxsize=_KEPT)
def _answer(root: str, args: tuple[str, ...]) -> str:
    return BASELINE["git"](Path(root), *args)


def once(read):
    """Ask read(root, commit, path) once when the commit is a full ID, and every time for any other revision."""
    kept = lru_cache(maxsize=_KEPT)(read)

    def reading(root: Path, commit: str, path: str):
        return (kept if _FULL_ID.fullmatch(commit) else read)(root, commit, path)

    return reading


@once
def content(root: Path, commit: str, path: str) -> bytes:
    """The bytes of a file at a commit, without the stripping of git()."""
    return subprocess.run(["git", "show", f"{commit}:{path}"], cwd=root, capture_output=True, check=True).stdout


def text(root: Path, commit: str, path: str) -> str:
    """content() as a text read, with universal newlines."""
    return content(root, commit, path).decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")


def git(root: Path, *args: str) -> str:
    """The git of phase A, asking a fixed question once."""
    if not _fixed(args):
        return BASELINE["git"](root, *args)
    if args[0] == "show":
        commit, _, path = args[1].partition(":")
        try:
            return text(root, commit, path).strip()
        except subprocess.CalledProcessError:
            return BASELINE["git"](root, *args)  # Fails with the message of phase A.
    return _answer(str(root), args)


class Checkout(NamedTuple):
    head: str | None  # None in a repository without commits, where rev-parse HEAD fails.
    branch: str  # "HEAD" when detached, as rev-parse --abbrev-ref HEAD says.
    dirty: bool


def checkout(root: Path, *options: str) -> Checkout:
    """HEAD, branch and tree of a checkout, read now by one process. It decides nothing."""
    lines = BASELINE["git"](root, "status", "--porcelain=v2", "--branch", "--no-ahead-behind",
                            "--untracked-files=all", *options).splitlines()
    header = dict(line[2:].split(" ", 1) for line in lines if line.startswith("# "))
    head, branch = header["branch.oid"], header["branch.head"]
    return Checkout(None if head == "(initial)" else head, "HEAD" if branch == "(detached)" else branch,
                    any(not line.startswith("# ") for line in lines))


def clean_checkout(root: Path) -> Checkout:
    """check_clean_git of phase A, with its messages, in one process. The returned HEAD is the one checked."""
    if not (root / ".git").exists():
        raise RuntimeError("Inicialize Git e crie o commit base (veja docs/WORKFLOW.md).")
    state = checkout(root)
    if state.dirty:
        raise RuntimeError("Há alterações não commitadas: confira git status antes de executar novas tarefas.")
    if state.head is None:
        git(root, "rev-parse", "HEAD")
    return state


def marked_conflicts(root: Path, conflicts) -> list[str]:
    """Paths of the conflicts that still hold a marker of Git."""
    paths = dict.fromkeys(conflicts)
    if not paths:
        return []
    found = subprocess.run(["git", "grep", "-I", "-l", "-z", "-E", "^(<{7}|>{7}) ", "HEAD", "--",
                            *(f":(literal){path}" for path in paths)], cwd=root, capture_output=True)
    return [name.partition(":")[2] for name in found.stdout.decode("utf-8", errors="replace").split("\0") if name]
