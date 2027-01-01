"""Validity and isolation of the context package (T036).

Each item and rule of the package has an identity. A change in one part invalidates only the kinds that depend on it.
Abandoned attempts are defined by Git: handoffs of the task already at the initial commit of the attempt and unchanged.
"""
from __future__ import annotations

from dataclasses import dataclass, fields
import os
import re
import subprocess
from pathlib import Path
from typing import Iterable

from runner.cycle.attempts import PREFIX
from runner.delivery.roles import HANDOFFS

# Version of the package format built by runner.context.context.
VERSION = "0.2.0"
ITEM, DIFF, RUNTIME_RULE, LOCAL_RULE = "item do projeto", "item do Runner", "regra do runtime", "regra local"
# Parts of the identity on which each kind depends.
DEPENDS = {
    ITEM: ("project", "sha256", "version"),
    DIFF: ("project", "commit", "sha256", "version"),
    RUNTIME_RULE: ("runtime", "sha256"),
    LOCAL_RULE: ("project", "sha256"),
}


@dataclass(frozen=True)
class Identity:
    project: str
    commit: str
    sha256: str
    runtime: str | None
    version: str = VERSION


def invalidated(before: Identity, after: Identity, kind: str) -> tuple[str, ...]:
    """Parts changed between two identities on which the kind depends; empty when the item is still valid."""
    return tuple(name for name in (field.name for field in fields(Identity))
                 if name in DEPENDS[kind] and getattr(before, name) != getattr(after, name))


def _tree(root: Path, commit: str, task_id: str) -> dict[str, str]:
    result = subprocess.run(["git", "ls-tree", "-r", "-z", commit, "--", f"{HANDOFFS}/{task_id}/"], cwd=root,
                            env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"}, capture_output=True)
    if result.returncode:
        raise RuntimeError(f"git ls-tree: {os.fsdecode(result.stderr).strip()}")
    entries = {}
    for entry in os.fsdecode(result.stdout).split("\0"):
        if entry:
            meta, path = entry.split("\t", 1)
            entries[path] = meta.split()[2]
    return entries


def abandoned(root: Path, base: str, commit: str, task_id: str) -> frozenset[str]:
    """Handoffs of the task present at the initial commit of the attempt and unchanged at the commit."""
    before = _tree(root, base, task_id)
    after = _tree(root, commit, task_id)
    return frozenset(path for path, blob in before.items() if after.get(path) == blob)


def _citation(paths: Iterable[str], task_id: str, attempt: int) -> re.Pattern | None:
    names = [re.escape(path[len("docs/"):] if path.startswith("docs/") else path) for path in sorted(paths)]
    parts = [rf"(?<![\w-])(?:{'|'.join(names)})(?![\w.-])"] if names else []
    parts.append(rf"{re.escape(PREFIX)}/{re.escape(task_id)}-(?!{attempt}(?!\d))\d+(?!\d)")
    return re.compile("|".join(parts))


def omit(text: str, paths: Iterable[str], task_id: str, attempt: int) -> tuple[str, int]:
    """Remove the lines that cite an abandoned handoff or the ref of another attempt; return the text and the count."""
    pattern = _citation(paths, task_id, attempt)
    lines = text.splitlines(keepends=True)
    kept = [line for line in lines if not pattern.search(line)]
    return "".join(kept), len(lines) - len(kept)


def previous_refs(root: Path, task_id: str, attempt: int) -> list[str]:
    """Refs of the other attempts of the task, offered only with the authorization."""
    result = subprocess.run(["git", "for-each-ref", "--format=%(refname)", f"{PREFIX}/{task_id}-*"], cwd=root,
                            env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"}, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(f"git for-each-ref: {result.stderr.strip()}")
    own = re.compile(rf"{re.escape(PREFIX)}/{re.escape(task_id)}-(\d+)")
    return sorted(ref for ref in result.stdout.split()
                  if (match := own.fullmatch(ref)) and int(match.group(1)) != attempt)
