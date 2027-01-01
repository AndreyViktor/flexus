"""One session: what the agent used, which files it read and what it delivered."""
from __future__ import annotations

import json
from pathlib import Path

from panel.records import EXPERIMENT, KINDS
from runner.delivery.roles import DEVELOPER, PLANNER, REVIEWERS, TESTER, handoff_path
from runner.records import telemetry

# Fields of the handoff that say what the session did. The others serve the next role and not a person.
DELIVERED = {PLANNER: ("criteria", "steps", "decisions", "risks", "files"), TESTER: ("red", "tests", "limitations"),
             DEVELOPER: ("summary", "deviations", "decisions", "components"),
             **dict.fromkeys(REVIEWERS, ("summary", "findings", "criteria"))}


def _item(item: object) -> dict | None:
    """What identifies the item, its verdict and its text. A field that the role left out stays empty."""
    if isinstance(item, str):
        return {"label": None, "mark": None, "text": item}
    if not isinstance(item, dict):
        return None
    # The planner may give a new file only its responsibility, with no reason.
    reason = item.get("reason") or item.get("responsibility")
    label, text = item.get("path"), item.get("problem") or reason or ", ".join(item.get("symbols") or ())
    if "id" in item or "status" in item:
        # The planner defines the criterion. The reviewer names it and gives the evidence.
        label, text = item.get("id") or item.get("criterion"), item.get("evidence") or item.get("criterion")
    elif "gate" in item:
        label, text = item["gate"], ": ".join(filter(None, (item.get("test"), item.get("cause"))))
    if not label and not text:
        return None
    return {"label": label, "mark": item.get("severity") or item.get("status"),
            "text": None if text == label else text or None}


def delivery(project: Path, row: dict) -> dict | None:
    """What the versioned handoff of the session says. An experiment leaves no handoff in the project."""
    if row["purpose"] == EXPERIMENT or row["number"] is None or row["role"] not in DELIVERED:
        return None
    path = handoff_path(row["task"], row["number"], row["role"])
    try:
        document = json.loads((project / path).read_text(encoding="utf-8"))
        found = {key: document.get(key) for key in DELIVERED[row["role"]]}
    except (OSError, ValueError, AttributeError):
        return None
    parts = []
    for key, value in found.items():
        items = [item for item in map(_item, value if isinstance(value, list) else [value]) if item]
        if items:
            parts.append({"id": key, "items": items})
    return {"path": path, "verdict": document.get("verdict"), "parts": parts}


def _context(record: dict) -> list[int] | None:
    """Tokens that each answer received: the context of the session as it grew."""
    return [uncached + write + read for _, uncached, write, read, _ in record["responses"] or ()] or None


def _tools(record: dict) -> list[dict] | None:
    if record["tool_output"] is None:
        return None
    return sorted(({"tool": name, "calls": used.get("calls"), "chars": used.get("chars")}
                   for name, used in record["tool_output"].items()), key=lambda item: -(item["chars"] or 0))


def _files(record: dict) -> list[dict] | None:
    """Files of the project that the session read. A read of an unchanged file is repeated."""
    if record["reads"] is None:
        return None
    return sorted(({"path": path, "reads": len(blobs),
                    "repeated": sum(blob == before for before, blob in zip(blobs, blobs[1:]))}
                   for path, blobs in record["reads"].items()), key=lambda item: (-item["reads"], item["path"]))


def _refusals(record: dict) -> list[dict] | None:
    """Refused permissions that the session resolved. A denied one stopped the cycle."""
    if record["refusals"] is None or record["result"] in (None, telemetry.DENIED):
        return None
    return [{key: item[key] for key in ("tool", "by", "action", "paths")} for item in record["refusals"]]


def detail(record: dict, row: dict, known: dict, project: Path) -> dict:
    """The row of the session with its raw record. Known has the usual times of panel.live."""
    return {**row, "stage": record["stage"], "tokens": {kind: record[key] for kind, key in KINDS.items()},
            "context": _context(record), "tools": _tools(record), "files": _files(record),
            "refusals": _refusals(record),
            "usual": known["session"].get((row["role"], row["model"], row["effort"])),
            "delivery": delivery(project, row)}
