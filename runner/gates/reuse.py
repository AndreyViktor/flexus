"""Choose the recorded results that decide a reuse before a session.

The results of HEAD come from the events of every recorded cycle and promotion. Without one, a new cycle of Flexus may
reuse a PASS when only planning documents changed since it, and a resumption of Flexus when only those and the tracking
files of its task did. A PASS counts for one definition of the gate, and after a session only when the tracking files of
the task are all that changed.
"""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
from pathlib import Path
import subprocess
import sys
from typing import Iterable, Sequence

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


def tracking_files(task: str) -> tuple[frozenset[str], tuple[str, ...]]:
    """Files and directories that record the progress of the task, never the code that its gates check."""
    return (frozenset({"docs/TASKS.md", "docs/PROGRESS.md", f"docs/history/progress/{task}.md",
                       f"docs/evidence/{task}.md", "docs/FINDINGS.md"}), (f"docs/handoffs/{task}/",))


def definition(gate: gates.Gate, runtime: str, environment: str = "") -> str:
    """Identify what the gate runs, the runtime that runs it and the versions of the tools around it."""
    text = json.dumps([gate.scope, list(gate.command), gate.verifier, gate.evidence, gate.timeout, runtime,
                       *([environment] if environment else [])])
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def task_passes(events: Iterable[dict], task: str, attempt: int | None) -> list[dict]:
    """Gate events of the task stage in the given attempt of the task, in the order recorded."""
    current: dict[str, object] = {}
    found = []
    for event in events:
        if event.get("task") != task:
            continue
        if event.get("event") == "task_start":
            current[event.get("cycle")] = event.get("task_attempt")
        elif (event.get("event") == "gate" and event.get("gate_stage") == "task" and attempt is not None
              and current.get(event.get("cycle"), None) == attempt and event.get("definition")):
            found.append(event)
    return found


def last_pass(root: Path, gate: gates.Gate, signature: str, events: Sequence[dict],
              files: frozenset[str], directories: tuple[str, ...]) -> str | None:
    """Return the commit of the last event of this definition when it is a PASS that HEAD can reuse.

    Since that commit, only the given files and the files under the given directories may have changed.
    """
    last = next((event for event in reversed(events)
                 if event.get("gate") == gate.id and event.get("definition") == signature), None)
    if last is None or last.get("status") != gates.PASS:
        return None
    commit = last.get("commit")
    if not isinstance(commit, str) or not commit:
        return None
    try:
        gates.git(root, "cat-file", "-e", f"{commit}^{{commit}}")
        gates.git(root, "merge-base", "--is-ancestor", commit, "HEAD")
    except gates.GateError:
        return None
    if any(not line.startswith("#") for line in gates.snapshot(root)):
        return None
    changed = gates.git(root, "diff", "--name-only", "--no-renames", "-z", commit, "HEAD", "--").split("\0")
    if all(path in files or path.startswith(directories) for path in changed if path):
        return commit
    return None


def before_session(root: Path, gate: gates.Gate, signature: str, recorded: Sequence[dict], wider: Sequence[dict],
                   files: frozenset[str], directories: tuple[str, ...]) -> str | None:
    """The results of HEAD itself decide, from any task, cycle or promotion. Without one, the wider list of the case."""
    head = gates.git(root, "rev-parse", "HEAD").strip()
    here = [event for event in recorded if event.get("commit") == head and event.get("gate") == gate.id
            and event.get("definition") == signature]
    return last_pass(root, gate, signature, here or wider, files, directories)


def in_history(root: Path, events: Sequence[dict]) -> list[dict]:
    """Leave out the PASS of another branch, which would hide one of this history. Every FAIL and BLOCKED stays."""
    history = set(gates.git(root, "rev-list", "HEAD").split())
    return [event for event in events if event.get("status") != gates.PASS or event.get("commit") in history]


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
