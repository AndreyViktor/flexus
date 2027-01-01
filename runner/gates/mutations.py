"""Lines that a change adds to Python code, and one small mutation for each of them (T118).

The only process here is git. Each mutation swaps a token or one node, chosen by the syntax tree, and one that does not
compile is discarded.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass
import io
from pathlib import Path
import re
import tokenize
import warnings

from runner.cycle.reading import content, git
from runner.delivery.roles import TEST_FILE

HUNK = re.compile(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@")
# The operator that replaces each comparison.
COMPARISONS = {ast.Eq: "!=", ast.NotEq: "==", ast.Lt: "<=", ast.LtE: "<", ast.Gt: ">=", ast.GtE: ">",
               ast.In: "not in", ast.NotIn: "in", ast.Is: "is not", ast.IsNot: "is"}
OPERATORS = frozenset(("==", "!=", "<", "<=", ">", ">=", "in", "not", "is"))
# The order of preference among the mutations of one line.
COMPARE, BOOLEAN, NEGATION, CALL, RETURN, CONSTANT = range(6)


@dataclass(frozen=True)
class Mutation:
    path: str
    line: int
    # Lines of the changed node: a test that runs one of them is linked to the mutation.
    span: range
    before: str
    after: str
    source: bytes


@dataclass(frozen=True)
class _Candidate:
    priority: int
    start: int
    end: int
    replacement: bytes
    # Lines that may name the mutation, and the lines of the node.
    lines: range
    span: range


def changed_lines(root: Path, base: str, commit: str, only: str | None = None) -> dict[str, set[int]]:
    """Lines added or changed from base to commit in Python files that are not tests."""
    fields = git(root, "diff", "--name-status", "-M", "-z", base, commit).split("\0")
    found: dict[str, set[int]] = {}
    index = 0
    while index < len(fields) - 1:
        width = 3 if fields[index].startswith(("R", "C")) else 2
        status, paths = fields[index], fields[index + 1:index + width]
        index += width
        path = paths[-1]
        if status == "D" or not path.endswith(".py") or TEST_FILE.search(path) or only not in (None, path):
            continue
        diff = git(root, "diff", "-U0", "-M", "--no-color", "--no-ext-diff", "--no-textconv", base, commit, "--",
                   *(f":(literal){name}" for name in paths))
        lines = {number for match in filter(None, map(HUNK.match, diff.splitlines()))
                 for number in range(int(match[1]), int(match[1]) + int(match[2] or 1))}
        if lines:
            found[path] = lines
    return found


def every_line(root: Path, commit: str, path: str) -> dict[str, set[int]]:
    return {path: set(range(1, len(content(root, commit, path).splitlines()) + 1))}


class _Source:
    def __init__(self, data: bytes):
        self.data = data
        self.lines = data.splitlines(keepends=True)
        self.starts = [0]
        for line in self.lines:
            self.starts.append(self.starts[-1] + len(line))
        self.tokens = [(self._token_offset(token.start), self._token_offset(token.end), token)
                       for token in tokenize.tokenize(io.BytesIO(data).readline)
                       if token.type in (tokenize.OP, tokenize.NAME)]

    def _token_offset(self, position: tuple[int, int]) -> int:
        """Tokens count characters, and the tree counts bytes."""
        row, column = position
        return self.starts[row - 1] + len(self.lines[row - 1].decode("utf-8")[:column].encode("utf-8"))

    def start(self, node: ast.AST) -> int:
        return self.starts[node.lineno - 1] + node.col_offset

    def end(self, node: ast.AST) -> int:
        return self.starts[node.end_lineno - 1] + node.end_col_offset

    def between(self, left: ast.AST, right: ast.AST, words: frozenset[str]):
        return [item for item in self.tokens
                if item[0] >= self.end(left) and item[1] <= self.start(right) and item[2].string in words]


def _span(node: ast.AST) -> range:
    return range(node.lineno, node.end_lineno + 1)


def _operator(priority: int, tokens: list, replacement: str, node: ast.AST) -> _Candidate:
    line = tokens[0][2].start[0]
    return _Candidate(priority, tokens[0][0], tokens[-1][1], replacement.encode(), range(line, line + 1), _span(node))


def _whole(priority: int, source: _Source, node: ast.AST, replacement: bytes, statement: ast.AST) -> _Candidate:
    start = source.start(node)
    if source.data[start - 1:start].isalnum():
        replacement = b" " + replacement
    return _Candidate(priority, start, source.end(node), replacement, _span(statement), _span(statement))


def _compare(source: _Source, node: ast.Compare):
    # Swapping the test of __main__ would run the program when a test imports the module.
    if isinstance(node.left, ast.Name) and node.left.id == "__name__":
        return
    operands = [node.left, *node.comparators]
    for operator, left, right in zip(node.ops, operands, operands[1:]):
        tokens = source.between(left, right, OPERATORS)
        if tokens:
            yield _operator(COMPARE, tokens, COMPARISONS[type(operator)], node)


def _boolean(source: _Source, node: ast.BoolOp):
    word, other = ("and", "or") if isinstance(node.op, ast.And) else ("or", "and")
    for left, right in zip(node.values, node.values[1:]):
        tokens = source.between(left, right, frozenset((word,)))
        if tokens:
            yield _operator(BOOLEAN, tokens, other, node)


def _negation(source: _Source, node: ast.UnaryOp):
    if isinstance(node.op, ast.Not):
        start = source.start(node)
        end = start + len(b"not")
        while source.data[end:end + 1] in (b" ", b"\t"):
            end += 1
        yield _Candidate(NEGATION, start, end, b"", range(node.lineno, node.lineno + 1), _span(node))


def _call(source: _Source, node: ast.Expr):
    if isinstance(node.value, ast.Call):
        yield _whole(CALL, source, node, b"pass", node)


def _return(source: _Source, node: ast.Return):
    empty = isinstance(node.value, ast.Constant) and node.value.value is None
    if node.value is not None and not empty:
        yield _whole(RETURN, source, node.value, b"None", node)


def _constant(source: _Source, node: ast.Constant):
    if isinstance(node.value, bool):
        yield _whole(CONSTANT, source, node, str(not node.value).encode(), node)


HANDLERS = {ast.Compare: _compare, ast.BoolOp: _boolean, ast.UnaryOp: _negation, ast.Expr: _call,
            ast.Return: _return, ast.Constant: _constant}


def _candidates(source: _Source, node: ast.AST):
    # Python 3.9 gives wrong positions inside an f-string.
    if isinstance(node, ast.JoinedStr):
        return
    handler = HANDLERS.get(type(node))
    if handler:
        yield from handler(source, node)
    for child in ast.iter_child_nodes(node):
        yield from _candidates(source, child)


def _compiles(data: bytes, path: str) -> bool:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            compile(data, path, "exec", dont_inherit=True)
    except (SyntaxError, ValueError):
        return False
    return True


def _excerpt(data: bytes, start: int, end: int, replacement: bytes) -> list[str]:
    """The whole lines of the replaced bytes, before and after the change."""
    first = data.rfind(b"\n", 0, start) + 1
    last = data.find(b"\n", end)
    last = len(data) if last < 0 else last
    return [text.decode("utf-8", errors="replace").strip()
            for text in (data[first:last], data[first:start] + replacement + data[end:last])]


def mutations(path: str, data: bytes, lines: set[int]) -> list[Mutation]:
    """At most one mutation for each of the lines, in line order. A file that does not parse has none."""
    if not _compiles(data, path):
        return []
    try:
        data.decode("utf-8")
        candidates = list(_candidates(_Source(data), ast.parse(data)))
    except (UnicodeDecodeError, tokenize.TokenError, SyntaxError):
        return []
    found: dict[int, Mutation] = {}
    for item in sorted(candidates, key=lambda item: (item.priority, item.start)):
        line = next((number for number in item.lines if number in lines and number not in found), None)
        if line is None:
            continue
        source = data[:item.start] + item.replacement + data[item.end:]
        if _compiles(source, path):
            before, after = _excerpt(data, item.start, item.end, item.replacement)
            found[line] = Mutation(path, line, item.span, before, after, source)
    return [found[line] for line in sorted(found)]
