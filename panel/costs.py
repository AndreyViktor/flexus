"""Where the money goes: by task, model, type of token and repeated work. Every view has the same total."""
from __future__ import annotations

from collections import Counter

from flexus_config.workflows import NAMES
from panel.records import FIRST, KINDS, PASSES, middle, total

# Finished deliveries compared with the same number before them.
RECENT = 10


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


def _parts(rows: list[dict]) -> dict:
    """Cost by type of token, only of the sessions whose tokens and prices are known."""
    known = [row for row in rows if row["parts"]]
    return {"cost": total(known, "cost") or 0,
            "roles": {role: {kind: sum(row["parts"][kind] for row in own) for kind in KINDS}
                      for role, own in _groups(known, lambda row: row["role"]).items()}}


def usual_workflow(done: list[dict]) -> str | None:
    """The workflow of most deliveries with a cost. Of two with as many, the one of the latest delivery."""
    names = Counter(task["workflow"]["name"] for task in done if task["cost"] is not None)
    return names.most_common(1)[0][0] if names else None


def by_workflow(done: list[dict]) -> dict:
    """What a delivery of each workflow usually takes, for who chooses the one of a task."""
    found = {}
    for name in NAMES:
        own = [task for task in done if task["workflow"]["name"] == name and task["cost"] is not None]
        reviewed = [task for task in own if task["first_review_approved"] is not None]
        if own:
            found[name] = {"of": len(own), "cost": middle(own, "cost"), "seconds": middle(own, "seconds"),
                           "approved": sum(task["first_review_approved"] for task in reviewed),
                           "reviewed": len(reviewed), "corrections": sum(task["corrections"] or 0 for task in own)}
    return found


def typical(done: list[dict]) -> dict:
    """Median cost of the finished deliveries, given from the latest to the oldest.

    The cost of a period follows how many tasks ran in it. The median of a delivery does not, but it would follow
    which workflows ran: only the usual one counts.
    """
    name = usual_workflow(done)
    known = [task for task in done if task["cost"] is not None and task["workflow"]["name"] == name]
    of = lambda own: {"cost": middle(own, "cost"), "of": len(own)}
    before = known[RECENT:2 * RECENT]
    return {"workflow": name, "all": of(known), "recent": of(known[:RECENT]),
            "before": of(before) if len(before) == RECENT else None}


def costs(rows: list[dict], lines: dict, done: list[dict] = ()) -> dict | None:
    """Rows are the sessions of one purpose. Lines has the cost per thousand lines that the report gives each task.

    Done has the finished deliveries, the latest first.
    """
    if not rows:
        return None
    tasks = _groups(rows, lambda row: row["task"])
    # The latest task to run comes first. The number of a task does not tell when it ran.
    order = sorted(tasks, key=lambda task: max(row["started_at"] or row["day"] for row in tasks[task]), reverse=True)
    entries = [{"task": task, "roles": _by_role(tasks[task]), "sessions": len(tasks[task]),
                "without_cost": sum(row["cost"] is None for row in tasks[task]),
                "again": total([row for row in tasks[task] if row["pass"] != FIRST], "cost") or 0,
                "per_thousand_lines": lines.get(task)} for task in order]
    models = _groups(rows, lambda row: (row["harness"], row["model"]))
    passes = _groups(rows, lambda row: row["pass"])
    read = [row for row in rows if row["cache_read_tokens"] is not None and row["input_tokens"]]
    return {"total": total(rows, "cost"), "sessions": len(rows),
            "without_cost": sum(row["cost"] is None for row in rows),
            "median_session": middle(rows, "cost"), "typical": typical(done), "workflows": by_workflow(done),
            "cache_share": sum(row["cache_read_tokens"] for row in read) / sum(row["input_tokens"] for row in read)
            if read else None,
            "tasks": entries, "parts": _parts(rows),
            "models": sorted(({"harness": harness, "model": model, "sessions": len(own), "cost": total(own, "cost"),
                               "median": middle(own, "cost")} for (harness, model), own in models.items()),
                             key=lambda item: -(item["cost"] or 0)),
            "passes": {name: {"sessions": len(passes[name]), "cost": total(passes[name], "cost") or 0}
                       for name in PASSES if name in passes}}
