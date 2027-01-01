"""Reads the gate catalog of a project and describes each gate for the page.

The sentence of a gate is read here, straight from the JSON, and stays out of the Gate that the Runner compares.
"""
from __future__ import annotations

import json
from pathlib import Path
import shlex

from panel import runtime

CATALOGS = ("quality-gates/dogfood.json", "quality-gates/project.json")


def _entries(project: Path) -> list[dict]:
    """The gates of the first catalog that the project has, in either form, or none when it cannot be read."""
    path = next((project / name for name in CATALOGS if (project / name).is_file()), None)
    if path is None:
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        found = raw if isinstance(raw, list) else raw["gates"]
        return [entry for entry in found if isinstance(entry, dict) and isinstance(entry.get("id"), str)]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def gates(project: Path) -> list[dict]:
    """The gates of the project with when each one runs and whether it may stop a delivery."""
    return [{"id": entry["id"], "stages": entry.get("stages"), "profiles": entry.get("profiles", []),
             "required": entry.get("mode", "required") == "required"} for entry in _entries(project)]


def _command(entry: dict) -> str | None:
    """The command in one line or, for a verification of Flexus, its name."""
    command = entry.get("command") or (["python", *entry["python"]] if "python" in entry else None)
    return shlex.join(map(str, command)) if command else entry.get("verifier")


def described(project: Path, promoted: Path | None, usual: dict[str, dict]) -> dict[str, dict]:
    """By name, what the page says of each gate: its sentence, its command, whether it is required and its usual time."""
    found = {entry["id"]: {"description": entry.get("description"), "command": _command(entry),
                           "required": entry.get("mode", "required") == "required"}
             for entry in [*runtime.methodology(promoted), *_entries(project)]}
    for name, lasted in usual.items():
        found.setdefault(name, {})["usual"] = lasted
    return {name: {key: value for key, value in gate.items() if value is not None} for name, gate in found.items()}
