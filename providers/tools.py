"""Classify tool output and identify the tracked files that a session reads, without keeping text or commands."""
from __future__ import annotations

import hashlib
from pathlib import Path
import re
import shlex
import subprocess

# Classes of Metrics.tool_output.
CLASSES = (READ, SEARCH, GIT, TEST, EDIT, OTHER) = ("read", "search", "git", "test", "edit", "other")
READERS = frozenset({"cat", "head", "tail", "sed", "nl", "less", "more", "bat"})
SEARCHERS = frozenset({"grep", "rg", "find", "fd", "ls", "tree"})
SHELLS = frozenset({"sh", "bash", "zsh"})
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
        if len(words) >= 3 and Path(words[0]).name in SHELLS and words[1] in ("-c", "-lc"):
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


def classify(command: str) -> tuple[str, str | None, list[str]]:
    """Class of the first program other than cd, the directory of the last cd and the arguments of readers."""
    try:
        segments = _segments(command)
    except ValueError:
        return OTHER, None, []
    kind, directory, arguments = None, None, []
    for words in segments:
        if Path(words[0]).name == "cd":
            directory = words[1] if len(words) > 1 else directory
            continue
        current = _kind(words)
        kind = kind or current
        if current == READ:
            arguments.extend(words[1:])
    return kind or OTHER, directory, arguments


class Reads:
    """Tracked files read in one session, by relative path, with the blob ID of each read."""

    def __init__(self, cwd: Path):
        self.root = cwd.resolve()
        self.reads: dict[str, list[str]] = {}
        self._tracked: dict[str, bool] = {}

    def add(self, path: str, directory: str | None = None) -> None:
        found = self.blob(path, directory)
        if found:
            self.reads.setdefault(found[0], []).append(found[1])

    def blob(self, path: str, directory: str | None = None) -> tuple[str, str] | None:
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
            content = target.read_bytes()
        except OSError:
            return None
        return relative, hashlib.sha1(b"blob %d\0" % len(content) + content).hexdigest()
