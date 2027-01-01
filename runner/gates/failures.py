"""Identify a failed run of a gate from its output, without exposing the output."""
from __future__ import annotations

import hashlib
import os
import re
import tempfile

# What varies between two runs of the same failure. Only the first directory below a temporary root is random.
TEMPORARY = "|".join([*(re.escape(root) for root in sorted({tempfile.gettempdir(), os.path.realpath(tempfile.gettempdir())},
                                                           key=len, reverse=True)),
                      r"(?:/private)?/var/folders/[^/\s]+/[^/\s]+/T", r"(?:/private)?(?:/var)?/tmp"])
VOLATILE = (
    (re.compile(rf"(?:{TEMPORARY})/[^/\s'\":,)]+"), "<tmp>"),
    (re.compile(r"\b0x[0-9a-fA-F]+\b"), "<address>"),
    (re.compile(r"(?:127\.0\.0\.1|localhost|\[::1\]):\d+"), "<address>"),
    (re.compile(r"\b\d{2}:\d{2}:\d{2}(?:[.,]\d+)?"), "<time>"),
    (re.compile(r"\b\d+(?:[.,]\d+)?\s?(?:ms|s|seconds?|segundos?)\b"), "<time>"),
)
# Only the name and the class of a failed unittest case, never what follows them on the line.
FAILED_TEST = re.compile(r"(?m)^(?:FAIL|ERROR): (\w+) \(([\w.]+)\)")
MAX_TESTS = 20


def failed_tests(text: str) -> tuple[str, ...]:
    found = dict.fromkeys(f"{name} ({owner})" for name, owner in FAILED_TEST.findall(text))
    return tuple(found)[:MAX_TESTS]


def fingerprint(text: str) -> str:
    for pattern, replacement in VOLATILE:
        text = pattern.sub(replacement, text)
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()
