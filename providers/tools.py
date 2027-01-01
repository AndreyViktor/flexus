"""Classify tool output and identify the tracked files that a session reads, without keeping text or commands."""
from __future__ import annotations

import hashlib
from pathlib import Path
import re
import shlex
import subprocess

from . import line_ranges

# Classes of Metrics.tool_output.
CLASSES = (READ, SEARCH, GIT, TEST, EDIT, OTHER) = ("read", "search", "git", "test", "edit", "other")
READERS = frozenset({"cat", "head", "tail", "sed", "nl", "less", "more", "bat"})
SEARCHERS = frozenset({"grep", "rg", "find", "fd", "ls", "tree"})
SEPARATORS = frozenset({";", "&&", "||", "|", "&", "(", ")", ";;"})
ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
BLOB = re.compile(r"[0-9a-f]{40}")


def _segments(command: str) -> list[list[str]]:
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    segments, current = [], []
    for token in lexer:
        if token in SEPARATORS or set(token) <= set(";&|()<>"):
            if current:
                segments.append(current)
            current = []
        else:
            current.append(token)
    if current:
        segments.append(current)
    result = []
    for words in segments:
        while words and ASSIGNMENT.match(words[0]):
            words = words[1:]
        if len(words) >= 3 and Path(words[0]).name in line_ranges.SHELLS and words[1] in ("-c", "-lc"):
            result.extend(_segments(words[2]))
        elif words:
            result.append(words)
    return result


def _kind(words: list[str]) -> str:
    program = Path(words[0]).name
    rest = words[1:]
    if program == "git":
        return GIT
    if program in READERS:
        return READ
    if program in SEARCHERS:
        return SEARCH
    if program == "apply_patch":
        return EDIT
    if program == "pytest" or (program.startswith("python") and len(rest) >= 2 and rest[0] == "-m"
                               and rest[1] in ("pytest", "unittest", "runner.gates")):
        return TEST
    if (program, rest[:1]) in (("make", ["test"]), ("npm", ["test"]), ("cargo", ["test"]), ("go", ["test"]),
                               ("swift", ["test"])):
        return TEST
    return OTHER


def _arguments(command: str, segments: list[list[str]]) -> list[tuple[str, list | None]]:
    """Each argument of a reader with the lines that its command shows of a file."""
    try:
        found = line_ranges.commands(command)
    except ValueError:
        # The arguments still name the files, but not what was seen of them.
        found = [(words, False) for words in segments]
    return [(argument, line_ranges.shown(words) if seen else None)
            for words, seen in found if _kind(words) == READ for argument in words[1:]]


def classify(command: str) -> tuple[str, str | None, list[tuple[str, list | None]]]:
    """Class of the first program other than cd, the directory of the last cd and the arguments of readers."""
    try:
        segments = _segments(command)
    except ValueError:
        return OTHER, None, []
    kind, directory = None, None
    for words in segments:
        if Path(words[0]).name == "cd":
            directory = words[1] if len(words) > 1 else directory
            continue
        kind = kind or _kind(words)
    return kind or OTHER, directory, _arguments(command, segments)


class Reads:
    """Tracked files read in one session, by relative path, with the blob ID and the lines of each read."""

    def __init__(self, cwd: Path):
        self.root = cwd.resolve()
        self.reads: dict[str, list[str]] = {}
        # For each blob of reads, the [first, last] lines that were seen, or None when they cannot be known.
        self.lines: dict[str, list[list[list[int]] | None]] = {}
        self._tracked: dict[str, bool] = {}

    def add(self, path: str, directory: str | None = None, spec: list | None = None) -> None:
        found = self._file(path, directory)
        if found:
            relative, content = found
            blob = hashlib.sha1(b"blob %d\0" % len(content) + content).hexdigest()
            self.reads.setdefault(relative, []).append(blob)
            self.lines.setdefault(relative, []).append(line_ranges.resolve(spec, content))

    def kept(self) -> tuple[dict, dict]:
        """The reads and their lines that may reach the metrics: relative paths inside the project and blob IDs."""
        paths = [path for path, blobs in self.reads.items()
                 if not Path(path).is_absolute() and ".." not in Path(path).parts
                 and all(BLOB.fullmatch(blob) for blob in blobs)]
        return {path: list(self.reads[path]) for path in paths}, {path: list(self.lines[path]) for path in paths}

    def _file(self, path: str, directory: str | None) -> tuple[str, bytes] | None:
        """The relative path and the content of a tracked file of the project."""
        try:
            base = self.root / directory if directory else self.root
            target = (base / path).resolve()
            relative = target.relative_to(self.root).as_posix()
            if not target.is_file() or relative == ".":
                return None
        except (ValueError, OSError):
            return None
        if relative not in self._tracked:
            self._tracked[relative] = subprocess.run(
                ["git", "ls-files", "--error-unmatch", "--", relative], cwd=self.root, capture_output=True,
                check=False).returncode == 0
        if not self._tracked[relative]:
            return None
        try:
            return relative, target.read_bytes()
        except OSError:
            return None
