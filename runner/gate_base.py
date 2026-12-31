"""Git reads of the gates and the errors that their verifiers raise.

It imports nothing of the Runner, so that a verifier may use it without closing a cycle with runner.gates.
"""
from __future__ import annotations

from pathlib import Path
import subprocess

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
