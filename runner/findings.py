"""Findings that do not block the delivery: one line of docs/FINDINGS.md for each medium or low one of an approval.

Pure functions over the text of the file, so nothing here reads Git. Only a person changes an existing line, to decide
what becomes of the finding.
"""
from __future__ import annotations

from collections import Counter
import re

from runner.outcomes import DeliveryError, ScopeViolation

BACKLOGGED = ("medium", "low")
OPEN = "aberto"
# The first cell of a line of a finding: task, session number of its review and ID in that review.
FINDING_LINE = re.compile(r"^\|\s*T\d{3}/\d+#")


def parse(text: str) -> tuple[list[str], list[tuple[str, ...]]]:
    """Split the file in the lines before the first finding and the cells of each line from it on, without blank lines."""
    lines = [line.strip() for line in text.split("\n") if line.strip()]
    first = next((index for index, line in enumerate(lines) if FINDING_LINE.match(line)), len(lines))
    return lines[:first], [_cells(line) for line in lines[first:]]


def _cells(line: str) -> tuple[str, ...]:
    parts = re.split(r"(?<!\\)\|", line)
    if len(parts) < 3 or parts[0] or parts[-1]:
        return (line,)
    return tuple(part.strip().replace("\\|", "|") for part in parts[1:-1])


def expected(review: dict, task_id: str, number: int) -> list[tuple[str, ...]]:
    """Cells of the lines that an approval of the session `number` writes, in the order of its findings."""
    if review["verdict"] != "approved":
        return []
    return [tuple(value.strip() for value in (
        f"{task_id}/{number}#{item['id']}", task_id, item["severity"], item["category"], item["file"],
        item["problem"], item["correction"], OPEN))
        for item in review.get("findings", ()) if item["severity"] in BACKLOGGED]


def added(before: str | None, after: str | None) -> Counter:
    """The finding lines that a stage wrote."""
    return Counter(parse(after or "")[1]) - Counter(parse(before or "")[1])


def check(before: str | None, after: str | None, review: dict, new: list[tuple[str, ...]], own: Counter,
          label: str) -> None:
    """Compare the file of the session with the one at the initial commit of the role, None when it does not exist.

    new holds the lines of this review. own holds those that accepted reviews of the same role wrote in this delivery:
    an approval replaces them, and a request for changes leaves them.
    """
    if before == after and not new:
        return
    preamble, rows = parse(before or "")
    current_preamble, current = parse(after or "")
    owned = Counter(own if review["verdict"] == "approved" else ())
    kept = []
    # From the end, so an equal line that was already there keeps its place.
    for row in reversed(rows):
        if owned[row]:
            owned[row] -= 1
        else:
            kept.append(row)
    kept.reverse()
    altered = before is not None and (after is None or current_preamble != preamble)
    if altered or current[:len(kept)] != kept:
        raise ScopeViolation(f"{label}: docs/FINDINGS.md teve conteúdo existente alterado, removido ou reordenado, "
                             "o que só uma pessoa pode fazer. Parado.")
    if current[len(kept):] != new or (before is None and after is not None and not new):
        wanted = ", ".join(row[0] for row in new) or "nenhuma"
        raise DeliveryError(f"{label}: as linhas acrescentadas a docs/FINDINGS.md precisam ser exatamente as dos "
                            f"achados medium e low de um parecer approved, na ordem do handoff ({wanted}).")
