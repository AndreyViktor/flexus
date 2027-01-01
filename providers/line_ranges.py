"""Which lines of a file a read command shows, or that it cannot be known.

A spec is a list of (first, last) pairs before the size of the file is known: a negative first counts from the end and
a None last is the end. None in place of a spec is a read whose lines cannot be known.
"""
from __future__ import annotations

from pathlib import Path
import re

from . import shell

SHELLS = frozenset({"sh", "bash", "zsh"})
ALL = [(1, None)]
SED_FLAGS = frozenset({"-n", "--quiet", "--silent", "-E", "-r"})
SED_PRINT = re.compile(r"(\d+|\$)(?:,(\d+|\$))?p")
# Options of head and tail that do not change which lines are shown.
NEUTRAL = frozenset({"-q", "-v", "-f", "--quiet", "--follow"})
NUMBERED = re.compile(r"\s*(\d+)[\t→]")


def commands(command: str) -> list[tuple[list[str], bool]]:
    """Each simple command with its words and whether its output reaches the agent, with sh -c opened.

    Raises ValueError for what cannot be read."""
    script, found = shell.read(command), []
    # The output of a substitution becomes words of another command.
    substitution = "$(" in command or "`" in command
    for index, (words, _) in enumerate(script.commands):
        while words and shell.ASSIGNMENT.match(words[0]):
            words = words[1:]
        seen = not substitution and index not in script.hidden
        if len(words) >= 3 and Path(words[0]).name in SHELLS and words[1] in ("-c", "-lc"):
            found.extend((inner, seen and visible) for inner, visible in commands(words[2]))
        elif words:
            found.append((words, seen))
    return found


def _whole(words: list[str]) -> list | None:
    return None if shell.program(words).action == "unknown" else ALL


def _sed(words: list[str]) -> list | None:
    flags = [word for word in words[1:] if word.startswith("-")]
    others = [word for word in words[1:] if not word.startswith("-")]
    # With more than one file, the line numbers run from one file into the next.
    if len(others) != 2 or not set(flags) <= SED_FLAGS or not {"-n", "--quiet", "--silent"} & set(flags):
        return None
    spec = []
    for part in others[0].split(";"):
        found = SED_PRINT.fullmatch(part.strip())
        if not found or found[1] == "0":
            return None
        first, last = found[1], found[2] or found[1]
        if first == "$":
            spec.append((-1, None))
        else:
            # A range that ends before it starts prints its first line.
            spec.append((int(first), None if last == "$" else max(int(first), int(last))))
    return spec


def _count(words: list[str]) -> str | None:
    """The number of lines that head or tail was asked for, or None for an option that counts something else."""
    value, remaining = "10", iter(words[1:])
    for word in remaining:
        if word in ("-n", "--lines"):
            value = next(remaining, "")
        elif word.startswith(("-n", "--lines=")):
            value = word.removeprefix("--lines=").removeprefix("-n")
        elif word[:1] == "-" and word[1:].isdigit():
            value = word[1:]
        elif word.startswith("-") and len(word) > 1 and word not in NEUTRAL:
            return None
    return value


def _head(words: list[str]) -> list | None:
    value = _count(words)
    return [(1, int(value))] if value and value.isdecimal() else None


def _tail(words: list[str]) -> list | None:
    value = _count(words) or ""
    if not value.removeprefix("+").isdecimal():
        return None
    if value.startswith("+"):
        return [(max(int(value), 1), None)]
    return [(-int(value), None)] if int(value) else []


FORMS = {"cat": _whole, "nl": _whole, "sed": _sed, "head": _head, "tail": _tail}


def shown(words: list[str]) -> list | None:
    """The spec of what one read command shows of each of its files."""
    form = FORMS.get(Path(words[0]).name)
    return form(words) if form else None


def numbered(text: str) -> list | None:
    """The spec of a result that numbers its lines, from the first number to the last one in sequence."""
    numbers: list[int] = []
    for line in text.split("\n"):
        found = NUMBERED.match(line)
        if not found or numbers and int(found[1]) != numbers[-1] + 1:
            break
        numbers.append(int(found[1]))
    return [(numbers[0], numbers[-1])] if numbers else None


def resolve(spec: list | None, content: bytes) -> list[list[int]] | None:
    """The [first, last] lines of the spec in a file with this content. A range outside the file shows nothing."""
    if spec is None:
        return None
    total = content.count(b"\n") + bool(content and not content.endswith(b"\n"))
    found = []
    for first, last in spec:
        if first < 0:
            first = max(total + first + 1, 1)
        last = total if last is None else min(last, total)
        if first <= last:
            found.append([first, last])
    return found
