"""Secrets written in the code that a task changes (T119). No message holds a value, a part of it or its hash."""
from __future__ import annotations

import ast
import re

from runner.gates.changed_code import Change, Violation, only
from runner.records import telemetry

# The formats that hide the whole credential. The others keep what surrounds it and also match ordinary code.
FORMATS = tuple(pattern for pattern, replacement in telemetry.CREDENTIALS if replacement == telemetry.MASK)
# A literal with letters and digits that a sensitive name receives. It only warns, since fixtures look like it.
SUSPECT = re.compile(r"(?=.*[A-Za-z])(?=.*\d)\S{16,}")


def _found(source: bytes | None):
    text = (source or b"").decode("utf-8", errors="replace")
    for pattern in FORMATS:
        for match in pattern.finditer(text):
            yield text.count("\n", 0, match.start()) + 1, match[0]


def judge(changes: list[Change]) -> list[Violation]:
    """A secret already in a changed file, even one that moved to another, passes."""
    known = {value for change in changes for _, value in _found(change.before)}
    return [Violation(f"{change.path}:{line} segredo gravado no código", change.path) for change in changes
            for line in sorted({line for line, value in _found(change.after) if value not in known})]


def _assignments(source: bytes | None):
    """Line, name and value of each literal that a sensitive name receives."""
    try:
        tree = ast.parse(source or b"")
    except (SyntaxError, ValueError):
        return
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            pairs = [(target, node.value) for target in node.targets]
        elif isinstance(node, (ast.AnnAssign, ast.keyword)):
            pairs = [(getattr(node, "target", None) or node, node.value)]
        else:
            continue
        for target, value in pairs:
            name = getattr(target, "id", None) or getattr(target, "attr", None) or getattr(target, "arg", None)
            text = getattr(value, "value", None)
            if name and telemetry.SENSITIVE_NAME.search(name) and isinstance(text, str) and SUSPECT.fullmatch(text):
                yield value.lineno, name, text


def suspects(changes: list[Change]) -> list[str]:
    code = only(changes, ".py")
    known = {value for change in code for _, _, value in _assignments(change.before)}
    return [f"Atribuição suspeita: {change.path}:{line} · texto literal em `{name}`" for change in code
            for line, name, value in _assignments(change.after) if value not in known]
