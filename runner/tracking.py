"""Three way merge of the tracking documents, by task line and by section, so different tasks never conflict.

Pure functions over the text of the files, so nothing here reads Git. A block is a line of a task or of a finding, or
a section of the handoff. The text outside the blocks comes from the side that changed it.
"""
from __future__ import annotations

from collections import Counter
import re

BACKLOG, PROGRESS, FINDINGS = "docs/TASKS.md", "docs/PROGRESS.md", "docs/FINDINGS.md"
DOCUMENTS = (BACKLOG, PROGRESS, FINDINGS)
ROWS = {BACKLOG: re.compile(r"^\|\s*(T\d{3})\s*\|"), FINDINGS: re.compile(r"^\|\s*(T\d{3}/\d+#[^\s|]+)\s*\|")}


class RowConflict(Exception):
    """Both sides changed the same line, which only a person decides."""


class _Irreconcilable(Exception):
    pass


def _rows(text: str, pattern: re.Pattern) -> tuple[list[str], list[tuple], dict[tuple, str]]:
    """Return the lines outside the blocks, the order of the file and the text of each block."""
    outside, order, blocks, seen = [], [], {}, Counter()
    for line in text.splitlines():
        found = pattern.match(line)
        name = found[1] if found else line
        seen[bool(found), name] += 1
        atom = (bool(found), name, seen[bool(found), name])
        order.append(atom)
        if found:
            blocks[atom] = line
        else:
            outside.append(line)
    return outside, order, blocks


def _sections(text: str) -> tuple[list[str], list[tuple], dict[tuple, str]]:
    parts = re.split(r"(?m)^(?=## )", text)
    order, blocks, seen = [], {}, Counter()
    for part in parts[1:]:
        title = part.split("\n", 1)[0].rstrip()
        seen[title] += 1
        atom = (True, title, seen[title])
        order.append(atom)
        blocks[atom] = part.rstrip()
    return parts[0].rstrip().splitlines(), order, blocks


def _value(base: str | None, ours: str | None, theirs: str | None) -> str | None:
    """Merge one block or line. What both sides only appended to it is kept, the origin first."""
    if ours == theirs or theirs == base:
        return ours
    if ours == base:
        return theirs
    if base and ours and theirs and "\n" not in ours + theirs and ours.startswith(base) and theirs.startswith(base):
        return theirs + ours[len(base):]
    raise _Irreconcilable


def _outside(base: list[str], ours: list[str], theirs: list[str]) -> list[str]:
    if ours == theirs or theirs == base:
        return ours
    if ours == base:
        return theirs
    if len(base) == len(ours) == len(theirs):
        return [_value(*lines) for lines in zip(base, ours, theirs)]
    raise _Irreconcilable


def merge(path: str, base: str, ours: str, theirs: str) -> str | None:
    """Return the merged document, or None when its text outside the lines of the tasks cannot be reconciled.

    Theirs is the origin. Raise RowConflict when both sides changed the line of the same task or finding.
    """
    pattern = ROWS.get(path)
    (base_out, _, base_blocks), (ours_out, ours_order, ours_blocks), (theirs_out, theirs_order, theirs_blocks) = (
        _rows(text, pattern) if pattern else _sections(text) for text in (base, ours, theirs))
    try:
        outside = _outside(base_out, ours_out, theirs_out)
        blocks = {}
        for atom in {*base_blocks, *ours_blocks, *theirs_blocks}:
            try:
                value = _value(base_blocks.get(atom), ours_blocks.get(atom), theirs_blocks.get(atom))
            except _Irreconcilable:
                if pattern:
                    raise RowConflict(atom[1]) from None
                raise
            if value is not None:
                blocks[atom] = value
    except _Irreconcilable:
        return None
    # The origin gives the order, unless only the other side changed the lines between the blocks.
    own = bool(pattern) and theirs_out == base_out != ours_out
    main, other = (ours_order, theirs_order) if own else (theirs_order, ours_order)
    # Lines outside the blocks only exist in the order of rows.
    order = [atom for atom in main if atom in blocks or not atom[0]]
    for index, atom in enumerate(other):
        if atom not in blocks or atom in order:
            continue
        previous = next((item for item in reversed(other[:index]) if item in order), None)
        position = order.index(previous) + 1 if previous else len(order)
        # What the origin added at the same place stays first.
        while not own and position < len(order) and order[position][0] and order[position] not in base_blocks \
                and order[position] not in ours_blocks:
            position += 1
        order.insert(position, atom)
    if not pattern:
        return "\n\n".join(part for part in ("\n".join(outside), *(blocks[atom] for atom in order)) if part) + "\n"
    lines = iter(outside)
    written = [blocks[atom] if atom[0] else next(lines, None) for atom in order]
    return "".join(f"{line}\n" for line in [*written, *lines] if line is not None)
