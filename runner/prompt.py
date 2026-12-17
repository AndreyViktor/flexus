"""Text of the session prompt: block headers, Markdown sections and short notes."""
from __future__ import annotations

import re
from typing import Iterable

from runner import telemetry

# Headers of the prompt blocks. What the Runner checked in Git and in its gates stays apart from what a role wrote.
FACTS = "Fatos verificados pelo Runner"
CLAIMS = "Alegações de papéis anteriores, a conferir antes de usar"
REQUIREMENT = "Requisito original da tarefa"


def one_line(text: str) -> str:
    return " ".join(text.split())


def slug(title: str) -> str:
    return re.sub(r"[^\w\- ]", "", title.strip().lower()).replace(" ", "-")


def section(text: str | None, anchor: str) -> list[str] | None:
    """Lines of the Markdown heading whose slug is the anchor, until the next heading of the same or a higher level."""
    lines = (text or "").splitlines()
    for start, line in enumerate(lines):
        heading = re.match(r"(#{1,6})\s+(.*)", line)
        if heading and slug(heading[2]) == anchor:
            level = len(heading[1])
            end = next((index for index in range(start + 1, len(lines))
                        if (other := re.match(r"(#{1,6})\s", lines[index])) and len(other[1]) <= level), len(lines))
            return lines[start:end]
    return None


def quoted(lines: Iterable[str]) -> list[str]:
    return [f"> {line}".rstrip() for line in lines]


def failed_note(error: Exception) -> str:
    """Masked identifiers of the failed tests of a gate, or a note that none was identified."""
    tests = getattr(error, "tests", ())
    return " ".join(telemetry.mask(", ".join(tests)).split()) if tests else "nenhum identificado"


def listed(paths: Iterable[str]) -> str:
    return ", ".join(sorted(paths)) or "nenhum"
