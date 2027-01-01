"""Choose the recorded results that decide a reuse before a session.

The results of HEAD come from the events of every recorded cycle and promotion. Without one, a new cycle of Flexus may
reuse a PASS when only planning documents changed since it. The decision itself is gates.last_pass.
"""
from __future__ import annotations

import importlib.metadata
import json
from pathlib import Path
import subprocess
import sys
from typing import Sequence

from runner.gates import gates
from runner.records import telemetry

# Documents of planning that no command gate reads. tests/config/test_planning_documents.py keeps it true.
PLANNING_FILES = frozenset({"docs/TASKS.md", "docs/PROGRESS.md", "docs/ROADMAP.md", "docs/FINDINGS.md"})
PLANNING_DIRECTORIES = ("docs/specs/", "docs/design/")
# Records of the gates of a promotion, apart from the cycles, which report and panel read one per file.
PROMOTIONS = "flexus-promotions"


def environment() -> str:
    """Versions of what runs the gates: Python and its installed packages, Git and Node."""
    tools = []
    for name in ("git", "node"):
        try:
            result = subprocess.run([name, "--version"], capture_output=True, text=True, errors="replace", timeout=30)
            tools.append(f"{name} {result.returncode} {result.stdout.strip()}")
        except (OSError, subprocess.SubprocessError):
            tools.append(f"{name} ausente")
    packages = {f"{found.metadata['Name']}=={found.version}" for found in importlib.metadata.distributions()}
    return json.dumps([sys.version, *tools, sorted(packages)])


def before_session(root: Path, gate: gates.Gate, signature: str, recorded: Sequence[dict], wider: Sequence[dict],
                   files: frozenset[str], directories: tuple[str, ...]) -> str | None:
    """The results of HEAD itself decide, from any task, cycle or promotion. Without one, the wider list of the case."""
    head = gates.git(root, "rev-parse", "HEAD").strip()
    here = [event for event in recorded if event.get("commit") == head and event.get("gate") == gate.id
            and event.get("definition") == signature]
    return gates.last_pass(root, gate, signature, here or wider, files, directories)


def cycle_events(common: Path, current: Sequence[dict], resumed: bool) -> list[dict]:
    """Events of this cycle and, on a resume, those of earlier cycles recorded in the repository."""
    earlier = []
    if resumed:
        for path in sorted((common / telemetry.DIRECTORY).glob(f"*.{telemetry.CYCLE_EVENTS}")):
            try:
                earlier += telemetry.load_events(path)
            except (OSError, ValueError):
                continue
    names = {event.get("cycle") for event in current}
    return [*(event for event in earlier if event.get("cycle") not in names), *current]


def recorded_gates(common: Path, current: Sequence[dict]) -> list[dict] | None:
    """Gate results of every record of the repository and of this cycle, oldest first.

    None when a record cannot be read, since the result it hides could be the last one.
    """
    paths = []
    for name in (telemetry.DIRECTORY, PROMOTIONS):
        path = common / name
        try:
            paths += [item for item in path.iterdir() if item.name.endswith(f".{telemetry.CYCLE_EVENTS}")]
        except FileNotFoundError:
            continue
        except OSError:
            return _unreadable(path)
    events = []
    # Names start with the time of the cycle, so results of the same second keep their order.
    for path in sorted(paths, key=lambda item: item.name):
        try:
            events += telemetry.load_events(path)
        except (OSError, ValueError, TypeError):
            return _unreadable(path)
    names = {event.get("cycle") for event in current}
    events = [*(event for event in events if event.get("cycle") not in names), *current]
    return sorted((event for event in events
                   if event.get("event") == "gate" and event.get("status") != gates.NOT_APPLICABLE),
                  key=lambda event: str(event.get("at")))


def _unreadable(path: Path) -> None:
    print(f"Aviso: registro ilegível {path.name}; nenhum PASS anterior é reaproveitado.", file=sys.stderr, flush=True)
