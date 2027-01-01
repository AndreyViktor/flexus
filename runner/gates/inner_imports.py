"""Imports outside the top of a Python file, which need a reason written beside them (T132).

The reason is a comment, ``# import interno: <motivo>`` at the end of a line of the import or alone on the line above,
or ``# imports internos: <motivo>`` alone at column 0 for the whole file. Only what the task introduced is judged.
"""
from __future__ import annotations

import ast
from collections import Counter
import io
from pathlib import Path
import re
import tokenize
from typing import NamedTuple

from runner.gates.changed_code import Change, Violation, only, reference_sources
from runner.gates.module_imports import imported, parse

LINE_MARK = re.compile(r"#\s*import interno:\s*(\S.*)")
FILE_MARK = re.compile(r"#\s*imports internos:\s*(\S.*)")
SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
IMPORTS = (ast.Import, ast.ImportFrom)


class Found(NamedTuple):
    """One module imported outside the top. Each reason is None when it is not written."""
    line: int
    module: str
    own: str | None
    file: str | None


def _comments(source: bytes) -> dict[int, tuple[str, bool]]:
    """Text of the comment of each line and whether it is alone there. A mark inside a string is not a comment."""
    return {token.start[0]: (token.string, not token.line[:token.start[1]].strip())
            for token in tokenize.tokenize(io.BytesIO(source).readline) if token.type == tokenize.COMMENT}


def _file_reason(source: bytes, comments: dict) -> str | None:
    lines = source.splitlines()
    marks = (FILE_MARK.match(text) for number, (text, _) in sorted(comments.items())
             if lines[number - 1].startswith(b"#"))
    return next((mark[1].strip() for mark in marks if mark), None)


def _line_reason(node: ast.stmt, comments: dict) -> str | None:
    above = comments.get(node.lineno - 1)
    texts = [above[0]] if above and above[1] else []
    texts += [comments[line][0] for line in range(node.lineno, node.end_lineno + 1) if line in comments]
    marks = map(LINE_MARK.match, texts)
    return next((mark[1].strip() for mark in marks if mark), None)


def _modules(path: str, node: ast.stmt) -> list[str]:
    """Full name of each imported module. A relative import above the root keeps the text written in the code."""
    names = [options[0] for options in imported(path, node)]
    return names or [f"{'.' * node.level}{node.module or ''}.{alias.name}" for alias in node.names]


def _inner(path: str, source: bytes | None) -> list[Found]:
    """The imports of a function or of a class body, by line."""
    tree = parse(source)
    if tree is None:
        return []
    nodes = {node for scope in ast.walk(tree) if isinstance(scope, SCOPES)
             for node in ast.walk(scope) if isinstance(node, IMPORTS)}
    if not nodes:
        return []
    comments = _comments(source)
    whole = _file_reason(source, comments)
    return [Found(node.lineno, module, _line_reason(node, comments), whole)
            for node in sorted(nodes, key=lambda item: (item.lineno, item.col_offset))
            for module in _modules(path, node)]


def _without_reason(path: str, source: bytes | None) -> list[Found]:
    return [item for item in _inner(path, source) if not (item.own or item.file)]


def judge(changes: list[Change]) -> list[Violation]:
    """An import without a reason that was not there, as often, in the reference. A moved one is the same."""
    code = only(changes, ".py")
    known = Counter((change.former, item.module)
                    for change in code for item in _without_reason(change.former, change.before))
    pending = []
    for change in code:
        for item in _without_reason(change.path, change.after):
            if known[(change.former, item.module)]:
                known[(change.former, item.module)] -= 1
            else:
                pending.append((change.path, item))
    # What is left in the reference may have gone to another file.
    moved = Counter(module for _, module in known.elements())
    found = []
    for path, item in pending:
        if moved[item.module]:
            moved[item.module] -= 1
        else:
            found.append(Violation(f"{path}:{item.line} import de {item.module} fora do topo sem motivo: suba-o ou "
                                   "escreva ao lado '# import interno: <motivo>'", path))
    return found


def _reasons(sources: dict[str, bytes]) -> list[tuple[tuple[str, ...], str]]:
    """Key and line for the review of each reason written. The key has no path, so that a moved file adds nothing."""
    found = []
    for path, source in sorted(sources.items()):
        items = _inner(path, source)
        found += [((item.module, item.own), f"Motivo de import interno: {path} · {item.module} · {item.own}")
                  for item in items if item.own]
        if items and items[0].file:
            found.append(((items[0].file,), f"Motivo de imports internos: {path} · {items[0].file}"))
    return found


def claims(root: Path, base: str, head: str) -> list[str]:
    """One line for each reason that the delivery writes, for the review to judge."""
    before, after = (reference_sources(root, revision, ".py") for revision in (base, head))
    known = Counter(key for key, _ in _reasons(
        {path: source for path, source in before.items() if after.get(path) != source}))
    found = []
    for key, line in _reasons({path: source for path, source in after.items() if before.get(path) != source}):
        if known[key]:
            known[key] -= 1
        else:
            found.append(line)
    return found
