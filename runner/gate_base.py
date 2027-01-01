"""Git reads of the gates and the errors that their verifiers raise.

It imports nothing of the Runner, so that a verifier may use it without closing a cycle with runner.gates.
"""
from __future__ import annotations

from pathlib import Path
import subprocess
from typing import Iterable

from providers.contract import CONFIGURATION


class GateError(RuntimeError):
    """The gates cannot support the conclusion of the stage."""

    # A gate that impedes exceeded its time limit again after being repeated.
    exceeded = False


class GateUnavailable(GateError):
    """A mandatory gate could not run or none applies. Another session does not correct this."""

    cause = CONFIGURATION


def git(root: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=root, text=True, encoding="utf-8", capture_output=True)
    if result.returncode:
        raise GateError(f"git {' '.join(args)}: {result.stderr.strip() or result.stdout.strip()}")
    return result.stdout


def blobs(root: Path, names: Iterable[str]) -> list[bytes]:
    """Contents of Git objects, each named by its ID or as revision:path, read by one process."""
    names = list(names)
    result = subprocess.run(["git", "cat-file", "--batch"], cwd=root, capture_output=True,
                            input="".join(f"{name}\n" for name in names).encode())
    if result.returncode:
        raise GateError(f"git cat-file: {result.stderr.decode(errors='replace').strip()}")
    output, found, position = result.stdout, [], 0
    for _ in names:
        start = output.index(b"\n", position) + 1
        size = int(output[position:start].split()[2])
        found.append(output[start:start + size])
        position = start + size + 1
    return found
