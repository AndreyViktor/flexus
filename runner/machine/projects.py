"""Consumers that the tick of Flexus visits: those whose execution still has an authorized automatic resumption.

Each one has a file of its own in the Git directory of Flexus, so that cycles of different projects never write the
same one. Nothing is written in the consumer.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from runner.machine import runbook, state

DIRECTORY = "flexus-projects"
VERSION = "0.1.0"
# Records of the panel of the machine, with the projects that it shows and those that a person hid.
PANEL = "flexus-panel"
KNOWN, HIDDEN = "projects", "hidden"


def settle(common: Path, root: Path, project_common: Path) -> None:
    """Register or remove a consumer according to its recorded execution and its runbook.

    The caller holds the lock of the project or runs its runbook. An unreadable file raises and leaves the record.
    """
    record = record_path(common / DIRECTORY, root)
    try:
        document = json.loads((project_common / state.DIRECTORY / state.CURRENT).read_text(encoding="utf-8"))
    except FileNotFoundError:
        document = None
    idle = document is None or document["state"] in state.ENDED or "auto_resume" not in document["cycle"]
    if idle and not runbook.is_open(project_common):
        record.unlink(missing_ok=True)
        return
    write_record(record, {"version": VERSION, "project": str(root)})


def record_path(directory: Path, root: Path) -> Path:
    return directory / f"{hashlib.sha256(os.fsencode(root)).hexdigest()}.json"


def write_record(record: Path, document: dict) -> None:
    """Replace the record of a project at once, so that a reader never sees half of it."""
    record.parent.mkdir(mode=0o700, exist_ok=True)
    temporary = record.with_suffix(f".{os.getpid()}.tmp")
    try:
        temporary.write_text(json.dumps(document) + "\n", encoding="utf-8")
        os.replace(temporary, record)
    finally:
        temporary.unlink(missing_ok=True)
    state.sync_directory(record.parent)


def registered(common: Path) -> list[tuple[Path, Path | None, str | None]]:
    """Return record, project and problem of each file. The readable ones come in the order of their project."""
    found = []
    for record in (common / DIRECTORY).glob("*.json"):
        try:
            data = json.loads(record.read_text(encoding="utf-8"))
            if data["version"] != VERSION or not os.path.isabs(data["project"]):
                raise ValueError("versão desconhecida ou caminho relativo")
            found.append((record, Path(data["project"]), None))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            found.append((record, None, f"{type(exc).__name__}: {exc}"))
    return sorted(found, key=lambda item: (str(item[1] or ""), item[0].name))


def _panel_record(common: Path, kind: str, root: Path) -> Path:
    return record_path(common / PANEL / kind, root)


def _keep(common: Path, kind: str, root: Path) -> None:
    (common / PANEL).mkdir(mode=0o700, exist_ok=True)
    write_record(_panel_record(common, kind, root), {"version": VERSION, "project": str(root)})


def remember(common: Path, root: Path) -> None:
    """Keep the project in the panel for good, unlike the records of tick and of the versions in use."""
    _keep(common, KNOWN, root)


def _require_known(common: Path, root: Path) -> None:
    if not _panel_record(common, KNOWN, root).exists():
        raise RuntimeError(f"O painel não conhece o projeto {root}.")


def hide(common: Path, root: Path) -> None:
    """A record apart from the project, so that a cycle that remembers it at the same time does not show it again."""
    _require_known(common, root)
    _keep(common, HIDDEN, root)


def show(common: Path, root: Path) -> None:
    _require_known(common, root)
    _panel_record(common, HIDDEN, root).unlink(missing_ok=True)


def visible(common: Path) -> list[Path]:
    """Projects that the panel shows: remembered, not hidden and still a Git checkout."""
    found = []
    for record in (common / PANEL / KNOWN).glob("*.json"):
        try:
            root = Path(json.loads(record.read_text(encoding="utf-8"))["project"])
            if (root.is_absolute() and (root / ".git").exists()
                    and not _panel_record(common, HIDDEN, root).exists()):
                found.append(root)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return sorted(found)
