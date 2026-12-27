"""Which agent costs, takes and fails less in each step, with one point for each finished task.

An agent is model and effort. A measure of a task exists only when every session of the step has it, because a partial
sum would look cheaper.
"""
from __future__ import annotations

from statistics import median

from flexus_config.workflows import NAMES
from panel.costs import measures
from panel.records import MINIMUM, STEPS

# Tasks behind each median of the evolution.
RECENT = 5
MEASURES = ("cost", "seconds", "max_context_tokens")
# What the headline compares.
CHANGED = ("cost", "seconds")
EVERY = "all"
DONE = "DONE"


def _agent(found: tuple) -> dict:
    return {"model": found[0], "effort": found[1]}


def _entry(task: str, used: list, workflow: str | None, quality: dict) -> dict:
    """A task in one step, from its sessions with their place in the records. Two agents or more make it mixed."""
    agents = list(dict.fromkeys((row["model"], row["effort"]) for _, row in used))
    if len(agents) > 1:
        return {"task": task, "workflow": workflow, "agents": [_agent(found) for found in agents]}
    taken = measures([row for _, row in used], None)
    return {"task": task, "workflow": workflow, **_agent(agents[0]),
            **{name: None if name in taken["missing"] else taken[name] for name in MEASURES},
            "approved": quality["first_review_approved"], "corrections": quality["corrections"],
            "first": used[0][0], "last": used[-1][0]}


def _middle(points: list[dict], name: str) -> float | None:
    known = [point[name] for point in points if point[name] is not None]
    return median(known) if len(known) >= MINIMUM else None


def _line(found: tuple, points: list[dict]) -> dict:
    reviewed = [point["approved"] for point in points if point["approved"] is not None]
    return {**_agent(found), "tasks": len(points), "medians": {name: _middle(points, name) for name in MEASURES},
            "approved": sum(reviewed), "reviewed": len(reviewed),
            "corrections": sum(point["corrections"] for point in points)}


def _compared(lines: list[dict]) -> dict | None:
    """The newest of the agents with the minimum sample against the one used before it. Lines come by their last use."""
    enough = [line for line in lines if line["tasks"] >= MINIMUM]
    if len(enough) < 2:
        return None
    before, now = enough[-2:]
    change = lambda new, old: new / old - 1 if new is not None and old else None
    return {"agent": {key: now[key] for key in ("model", "effort")},
            "against": {key: before[key] for key in ("model", "effort")},
            **{name: change(now["medians"][name], before["medians"][name]) for name in CHANGED}}


def _evolution(points: list[dict], name: str) -> list[dict]:
    known = [point for point in points if point[name] is not None]
    return [{"task": point["task"], "median": median(item[name] for item in known[index + 1 - RECENT:index + 1])
             if index + 1 >= RECENT else None} for index, point in enumerate(known)]


def _view(points: list[dict], mixed: list[dict]) -> dict:
    agents: dict[tuple, list] = {}
    for point in points:
        agents.setdefault((point["model"], point["effort"]), []).append(point)
    lines = {found: _line(found, own) for found, own in agents.items()}
    by_first = sorted(agents, key=lambda found: min(point["first"] for point in agents[found]))
    by_last = sorted(agents, key=lambda found: max(point["last"] for point in agents[found]))
    return {"agents": [lines[found] for found in by_first], "compared": _compared([lines[found] for found in by_last]),
            "mixed": [{key: item[key] for key in ("task", "agents")} for item in mixed],
            "missing": {name: [point["task"] for point in points if point[name] is None] for name in MEASURES},
            "evolution": {name: _evolution(points, name) for name in MEASURES}}


def _role(entries: list[dict]) -> dict:
    points = [item for item in entries if "agents" not in item]
    mixed = [item for item in entries if "agents" in item]
    present = [name for name in NAMES if any(item["workflow"] == name for item in entries)]
    own = lambda items, name: [item for item in items if name == EVERY or item["workflow"] == name]
    return {"points": [{key: value for key, value in point.items() if key not in ("first", "last")} for point in points],
            "views": {name: _view(own(points, name), own(mixed, name)) for name in (EVERY, *present)}}


def unfinished(backlog: dict, order: list[str]) -> list[str]:
    """Tasks that the backlog shows as not done, whose steps may still grow."""
    return [name for name in order if name in backlog and backlog[name]["state"] != DONE]


def comparison(rows: list[dict], tasks: list[dict], quality: dict, order: list[str]) -> dict:
    """Rows are the sessions of the deliveries, in the order in which they were written.

    Tasks are the ones of the board, quality has the values of the report and the order is the one in which they ran.
    A task that the backlog shows as not done stays out, because its steps may still grow.
    """
    backlog = {task["id"]: task for task in tasks}
    still = unfinished(backlog, order)
    steps: dict[str, dict[str, list]] = {}
    for index, row in enumerate(rows):
        steps.setdefault(row["role"], {}).setdefault(row["task"], []).append((index, row))
    roles = {}
    for role in STEPS:
        used = steps.get(role, {})
        entries = [_entry(name, used[name], (backlog.get(name, {}).get("workflow") or {}).get("name"), quality[name])
                   for name in order if name in used and name not in still]
        if entries:
            roles[role] = _role(entries)
    return {"minimum": MINIMUM, "recent": RECENT, "unfinished": still, "roles": roles}
