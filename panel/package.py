"""Which tasks ran with the context package, and what the finished deliveries of each group took.

A task belongs to a group only when every cycle of it with sessions is known and agrees. One that ran with and without
the package is mixed, and one with a cycle that nothing tells about is unknown: both only count in the whole.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import json
from pathlib import Path

from panel.records import EXPERIMENT, MINIMUM, middle
from runner import executions
from runner.machine import state

ALL, WITH, WITHOUT, UNKNOWN, MIXED = "all", "with", "without", "unknown", "mixed"
GROUPS = (WITH, WITHOUT)
MEASURES = ("cost", "seconds")


def recorded(common: Path) -> dict[tuple[str, int], set[bool]]:
    """Whether each recorded attempt used the package, from the states of the principal and of the worktrees.

    The archived attempts are read too. A file that cannot be read, of another version or of the experiment says nothing.
    """
    found: dict[tuple, set] = defaultdict(set)
    places = [common / state.DIRECTORY, *(common / executions.DIRECTORY).glob(f"*/{state.DIRECTORY}")]
    for path in (path for place in places for path in place.glob("*.json")):
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
            cycle, task = document["cycle"], document["task"]
            if document["version"] == state.VERSION and cycle.get("purpose") != EXPERIMENT:
                found[(task["id"], task["attempt"])].add(bool(cycle.get("context_builder")))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    return found


def _cycle(starts: list[dict], task: str, states: dict) -> bool | None:
    """Whether a cycle of the task used the package: what its start recorded or, before that, the state of the attempt.

    A start without a recorded attempt leaves only the states of the task, which must all agree.
    """
    found = {start.get("context_builder") for start in starts} - {None}
    if not found:
        attempts = {start.get("task_attempt") for start in starts} - {None}
        found = {value for (name, attempt), values in states.items()
                 if name == task and (not attempts or attempt in attempts) for value in values}
    return found.pop() if len(found) == 1 else None


def conditions(rows: list[dict], events: list[dict], states: dict) -> dict[str, str]:
    """The group of each task with sessions. Rows and events are the ones of the deliveries."""
    starts: dict[tuple, list] = defaultdict(list)
    for event in events:
        if event["event"] == "task_start":
            starts[(event["cycle"], event["task"])].append(event)
    seen: dict[str, set] = defaultdict(set)
    for cycle, task in dict.fromkeys((row["cycle"], row["task"]) for row in rows):
        seen[task].add(_cycle(starts[(cycle, task)], task, states))

    def group(values: set) -> str:
        if {True, False} <= values:
            return MIXED
        return UNKNOWN if None in values else WITH if True in values else WITHOUT
    return {task: group(values) for task, values in seen.items()}


def lasted(time: list[dict]) -> Counter:
    """Seconds of each task. The report has one row for each attempt, and a delivery took all of them."""
    found: Counter = Counter()
    for row in time:
        if row["total"] and not row["in_progress"]:
            found[row["task"]] += row["total"]
    return found


def _values(done: list[str], rows: list[dict], time: list[dict]) -> dict[str, dict]:
    """Cost and time of each finished task, null when a session or an attempt of it lacks the measure."""
    costs: dict[str, list] = defaultdict(list)
    for row in rows:
        costs[row["task"]].append(row["cost"])
    seconds, untimed = lasted(time), {row["task"] for row in time if row["total"] is None}
    return {task: {"cost": sum(costs[task]) if costs[task] and None not in costs[task] else None,
                   "seconds": None if task in untimed else seconds.get(task)} for task in done}


def compared(groups: dict[str, str], done: list[str], rows: list[dict], time: list[dict]) -> dict:
    """Median of the finished deliveries of each group, and how much the ones with the package differ.

    With less than the minimum sample in a group, or a median of zero without the package, there is no difference.
    """
    values = _values(done, rows, time)
    found: dict = {}
    for group in GROUPS:
        own = [values[task] for task in done if groups.get(task) == group]
        found[group] = {name: {"median": middle(own, name), "of": sum(item[name] is not None for item in own)}
                        for name in MEASURES}

    def change(name: str) -> float | None:
        new, old = found[WITH][name], found[WITHOUT][name]
        return new["median"] / old["median"] - 1 if min(new["of"], old["of"]) >= MINIMUM and old["median"] else None
    return {**found, "change": {name: change(name) for name in MEASURES}, "minimum": MINIMUM}
