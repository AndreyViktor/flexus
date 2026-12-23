"""Where the money goes: by day, task, model, type of token and repeated work. Every view has the same total."""
from __future__ import annotations

import datetime

from panel.records import KINDS, PASSES, middle, total
from statistics import median


def _by_role(rows: list[dict]) -> dict:
    found: dict[str, float] = {}
    for row in rows:
        if row["cost"] is not None:
            found[row["role"]] = found.get(row["role"], 0) + row["cost"]
    return found


def _groups(rows: list[dict], key) -> dict:
    found: dict = {}
    for row in rows:
        found.setdefault(key(row), []).append(row)
    return found


def _days(rows: list[dict]) -> list[dict]:
    """Every day of the period has a place, even without sessions."""
    found = _groups(rows, lambda row: row["day"])
    first, last = (datetime.date.fromisoformat(end) for end in (min(found), max(found)))
    names = [(first + datetime.timedelta(days=number)).isoformat() for number in range((last - first).days + 1)]
    return [{"day": name, "roles": _by_role(found.get(name, [])), "sessions": len(found.get(name, []))}
            for name in names]


def _parts(rows: list[dict]) -> dict:
    """Cost by type of token, only of the sessions whose tokens and prices are known."""
    known = [row for row in rows if row["parts"]]
    return {"cost": total(known, "cost") or 0,
            "roles": {role: {kind: sum(row["parts"][kind] for row in own) for kind in KINDS}
                      for role, own in _groups(known, lambda row: row["role"]).items()}}


def costs(rows: list[dict], lines: dict) -> dict | None:
    """Rows are the sessions of one purpose. Lines has the cost per thousand lines that the report gives each task."""
    if not rows:
        return None
    tasks = _groups(rows, lambda row: row["task"])
    # The latest task to run comes first. The number of a task does not tell when it ran.
    order = sorted(tasks, key=lambda task: max(row["started_at"] or row["day"] for row in tasks[task]), reverse=True)
    entries = [{"task": task, "roles": _by_role(tasks[task]), "sessions": len(tasks[task]),
                "without_cost": sum(row["cost"] is None for row in tasks[task]),
                "per_thousand_lines": lines.get(task)} for task in order]
    models = _groups(rows, lambda row: (row["harness"], row["model"]))
    passes = _groups(rows, lambda row: row["pass"])
    spent = [sum(entry["roles"].values()) for entry in entries if entry["roles"]]
    read = [row for row in rows if row["cache_read_tokens"] is not None and row["input_tokens"]]
    return {"total": total(rows, "cost"), "sessions": len(rows),
            "without_cost": sum(row["cost"] is None for row in rows),
            "median_task": median(spent) if spent else None, "median_session": middle(rows, "cost"),
            "cache_share": sum(row["cache_read_tokens"] for row in read) / sum(row["input_tokens"] for row in read)
            if read else None,
            "days": _days(rows), "tasks": entries, "parts": _parts(rows),
            "models": sorted(({"harness": harness, "model": model, "sessions": len(own), "cost": total(own, "cost")}
                              for (harness, model), own in models.items()), key=lambda item: -(item["cost"] or 0)),
            "passes": {name: {"sessions": len(passes[name]), "cost": total(passes[name], "cost") or 0}
                       for name in PASSES if name in passes}}
