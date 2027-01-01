"""Reads of a checkout for the commands: raw Git, a file of a commit and the commit that must be validated."""
from __future__ import annotations

from pathlib import Path
import subprocess

from runner.cycle import reading


def git(root: Path, *args: str, strip: bool = True) -> str:
    result = subprocess.run(
        ["git", *args], cwd=root, capture_output=True,
    )
    if result.returncode:
        message = (result.stderr.strip() or result.stdout.strip()).decode("utf-8", errors="replace")
        raise RuntimeError(f"git {' '.join(args)}: {message}")
    output = result.stdout.decode("utf-8")
    return output.strip() if strip else output


def require_commit(root: Path, revision: str) -> None:
    state = reading.checkout(root)
    head = state.head or git(root, "rev-parse", "HEAD")
    if state.branch == "HEAD" or head != revision:
        raise RuntimeError(f"Valide o HEAD de uma branch em {root}.")
    if state.dirty:
        raise RuntimeError(f"{root} contém alterações locais. Confira git status.")


def tracked(root: Path, revision: str, path: str) -> str | None:
    """Return a regular file of a commit, or None when it is absent there."""
    entry = git(root, "ls-tree", revision, "--", path)
    if not entry:
        return None
    if not entry.startswith("100"):
        raise RuntimeError(f"{revision[:12]}:{path} precisa ser um arquivo regular.")
    return git(root, "show", f"{revision}:{path}", strip=False)
