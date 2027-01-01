"""Blocks of Python copied with other names (T119). The result informs the review and never rejects a delivery."""
from __future__ import annotations

import ast
from difflib import SequenceMatcher
from pathlib import Path

from runner.gates.changed_code import Change, current_sources, only

# The smallest block that counts as a copy.
LINES = 6
NODES = 60
# Lines given to the review. The rest is only counted.
NAMED = 10
BODIES = ("body", "orelse", "finalbody")
# Fields that hold a name chosen by who wrote the code.
NAMES = ("id", "arg", "attr", "name", "asname")


def _tokens(node, found: list) -> int:
    """Flatten a tree, with each name apart, and return how many nodes it has."""
    if isinstance(node, list):
        found.append("[")
        total = sum(_tokens(item, found) for item in node)
        found.append("]")
        return total
    if not isinstance(node, ast.AST):
        found.append(repr(node))
        return 0
    found.append(type(node).__name__)
    total = 1
    for field, value in ast.iter_fields(node):
        if field in NAMES and isinstance(value, str):
            found.append((value,))
        else:
            total += _tokens(value, found)
    return total


def _fingerprint(statements: list[tuple[list, int]]) -> int:
    """The same for two blocks that differ only in names, which are numbered by their first appearance."""
    order: dict[str, int] = {}
    return hash(tuple(order.setdefault(token[0], len(order)) if isinstance(token, tuple) else token
                      for tokens, _ in statements for token in tokens))


def _windows(tree: ast.Module):
    """For each start in each block, the shortest run of statements large enough: fingerprint, first and last line."""
    for parent in ast.walk(tree):
        for field in BODIES:
            body = getattr(parent, field, None)
            if not (isinstance(body, list) and body and isinstance(body[0], ast.stmt)):
                continue
            flat = []
            for statement in body:
                tokens: list = []
                nodes = _tokens(statement, tokens)
                flat.append((tokens, nodes))
            yield from _block(body, flat)


def _block(body: list[ast.stmt], flat: list):
    end, nodes = 0, 0
    for start, statement in enumerate(body):
        while end < len(body) and (end <= start or nodes < NODES or body[end - 1].end_lineno - statement.lineno
                                   < LINES - 1):
            nodes += flat[end][1]
            end += 1
        if nodes >= NODES and body[end - 1].end_lineno - statement.lineno >= LINES - 1:
            yield _fingerprint(flat[start:end]), statement.lineno, body[end - 1].end_lineno
        nodes -= flat[start][1]


def _altered_lines(change: Change) -> set[int]:
    before, after = ((side or b"").splitlines() for side in (change.before, change.after))
    return {number + 1 for tag, _, _, start, end in SequenceMatcher(None, before, after, autojunk=False).get_opcodes()
            if tag != "equal" for number in range(start, end)}


def _pairs(places: dict[int, list], altered: dict[str, set[int]]):
    """A block that crosses altered lines with another place that holds the same, each pair once."""
    seen = set()
    for found in places.values():
        for here in found:
            path, start, end = here
            if not altered.get(path, set()).intersection(range(start, end + 1)):
                continue
            for there in found:
                apart = there[0] != path or there[2] < start or there[1] > end
                if apart and (there, here) not in seen:
                    seen.add((here, there))
                    yield here, there
                    break


def _merged(pairs) -> list[list]:
    """Join the pairs whose two sides overlap or touch."""
    found: list[list] = []
    for here, there in sorted(pairs):
        for item in found:
            if all(new[0] == old[0] and new[1] <= old[2] + 1 and new[2] >= old[1] - 1
                   for new, old in zip((here, there), item)):
                for new, old in zip((here, there), item):
                    old[1], old[2] = min(old[1], new[1]), max(old[2], new[2])
                break
        else:
            found.append([list(here), list(there)])
    # A pair found from both sides is one.
    unique: dict = {}
    for here, there in found:
        unique.setdefault(frozenset([tuple(here), tuple(there)]), (here, there))
    return list(unique.values())


def notices(root: Path, changes: list[Change]) -> list[str]:
    altered = {change.path: _altered_lines(change) for change in only(changes, ".py") if change.after is not None}
    if not any(altered.values()):
        return []
    places: dict[int, list] = {}
    for path, source in current_sources(root, ".py").items():
        try:
            tree = ast.parse(source)
        except (SyntaxError, ValueError):
            continue
        for fingerprint, start, end in _windows(tree):
            places.setdefault(fingerprint, []).append((path, start, end))
    found = _merged(_pairs(places, altered))
    lines = [f"Duplicação: {a}:{b}-{c} repete {d}:{e}-{f}" for (a, b, c), (d, e, f) in found[:NAMED]]
    return lines + ([f"Duplicação: e mais {len(found) - NAMED}"] if len(found) > NAMED else [])
