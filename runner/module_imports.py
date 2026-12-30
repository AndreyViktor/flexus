"""Imports of a Python source and the files of the project that they name, read by the AST.

It imports no other module of the Runner, so that any of them may read imports without closing a cycle.
"""
from __future__ import annotations

import ast
from pathlib import PurePosixPath


def parse(source: bytes | None) -> ast.Module | None:
    """A source with a syntax error is left to the rule of syntax."""
    try:
        return None if source is None else ast.parse(source)
    except (SyntaxError, ValueError):
        return None


def resolve(module: str, tracked: set[str]) -> str | None:
    base = module.replace(".", "/")
    for candidate in (f"{base}.py", f"{base}/__init__.py"):
        if candidate in tracked:
            return candidate
    return None


def imported(path: str, tree: ast.AST) -> list[list[str]]:
    """Return, for each import, the module names that may satisfy it, in order of preference."""
    package = PurePosixPath(path).parent.parts
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend([alias.name] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                parts = list(package[:len(package) - node.level + 1]) if node.level <= len(package) else []
                if not parts:
                    continue
                base = ".".join([*parts, *([node.module] if node.module else [])])
            else:
                base = node.module
            found.extend([f"{base}.{alias.name}", base] for alias in node.names)
    return found
