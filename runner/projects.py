"""Consumers that the tick of Flexus visits: those whose execution still has an authorized automatic resumption.

Each one has a file of its own in the Git directory of Flexus, so that cycles of different projects never write the
same one. Nothing is written in the consumer.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from runner import state

DIRECTORY = "flexus-projects"
VERSION = "0.1.0"


def settle(common: Path, root: Path, project_common: Path) -> None:
    """Register or remove a consumer according to its recorded execution. The caller holds the lock of the project.

    An unreadable execution raises and leaves the record as it was.
    """
    record = record_path(common / DIRECTORY, root)
    try:
        document = json.loads((project_common / state.DIRECTORY / state.CURRENT).read_text(encoding="utf-8"))
    except FileNotFoundError:
        document = None
    if document is None or document["state"] in state.ENDED or "auto_resume" not in document["cycle"]:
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
