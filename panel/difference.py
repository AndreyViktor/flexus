"""Why one task cost more than another: the values of each finished task, by step, and the difference of a pair.

A measure of a task or of one of its steps exists only when every session of it has it, because a partial sum would look
cheaper. A step that a task does not have is absent, and it is never zero.
"""
from __future__ import annotations

from statistics import quantiles

from panel.comparison import MEASURES, unfinished
from panel.records import STEPS

# Levels of color of the heat map.
LEVELS = 6
# A peak does not add up: the value of a task is the one of its largest step.
PEAKS = ("max_context_tokens",)
# Sums of costs that differ only by rounding did not change.
SAME = 1e-9


def _cells(steps: list[dict]) -> dict:
    """The measures of each step. A role without a key did not run, and a null measure was not measured."""
    return {step["role"]: {name: None if name in step["missing"] else step[name] for name in MEASURES}
            for step in steps}


def _value(cells: dict, name: str) -> float | None:
    found = [step[name] for step in cells.values()]
    if not found or None in found:
        return None
    return max(found) if name in PEAKS else sum(found)


def _limits(entries: list[dict], name: str) -> list[float]:
    """The cuts between the levels follow the position, so that one large step does not leave the others alike."""
    known = [step[name] for entry in entries for step in entry["cells"].values() if step[name] is not None]
    return quantiles(known, n=LEVELS, method="inclusive") if len(known) > 1 else []


def _leveled(cells: dict, limits: dict) -> dict:
    return {role: {name: None if value is None else
                   {"value": value, "level": 1 + sum(cut < value for cut in limits[name])}
                   for name, value in step.items()} for role, step in cells.items()}


def _heaviest(first: dict, second: dict, name: str, change: float) -> str | None:
    """The step that explains the difference.

    A peak comes from one step, so it is the step with the peak of the task with the larger one, and none when the peaks
    are equal. In a sum, it is the step that moved most in the direction of the total or, with the same total, in any.
    """
    if name in PEAKS:
        larger = second if change > 0 else first
        return max((role for role in STEPS if role in larger), key=lambda role: larger[role][name]) if change else None
    moved = {role: second.get(role, {}).get(name, 0) - first.get(role, {}).get(name, 0)
             for role in STEPS if role in first or role in second}
    weight = {role: abs(delta) if not change else delta * (1 if change > 0 else -1) for role, delta in moved.items()}
    found = max(weight, key=weight.get, default=None)
    return found if found and weight[found] > SAME else None


def _difference(first: dict, second: dict, name: str) -> dict | None:
    """The second task minus the first one."""
    values = first["values"][name], second["values"][name]
    if None in values:
        return None
    change = values[1] - values[0]
    if abs(change) <= SAME:
        change = 0
    return {"change": change, "step": _heaviest(first["cells"], second["cells"], name, change)}


def _pair(entries: list[dict], asked: list[str]) -> tuple[dict | None, list[str]]:
    """The two tasks asked or, when they do not serve, the two that ran last. Also the asked ones that do not serve."""
    known = {entry["id"]: entry for entry in entries}
    unknown = [name for name in dict.fromkeys(asked) if name not in known or asked.count(name) > 1]
    if len(entries) < 2:
        return None, unknown
    names = asked if asked and not unknown else [entries[1]["id"], entries[0]["id"]]
    first, second = (known[name] for name in names)
    return {"tasks": names, "difference": {name: _difference(first, second, name) for name in MEASURES}}, unknown


def difference(found: dict | None, tasks: list[dict], quality: dict, asked: list[str] = ()) -> dict:
    """Found is what costs gives for the deliveries, with the latest task to run first.

    Tasks are the ones of the board, quality has the values of the report and asked is the pair of the address.
    """
    delivered = found["tasks"] if found else []
    backlog = {task["id"]: task for task in tasks}
    open_tasks = unfinished(backlog, [entry["task"] for entry in delivered])
    entries = []
    for entry in delivered:
        name = entry["task"]
        if name in open_tasks:
            continue
        cells = _cells(entry["steps"])
        entries.append({**entry, "id": name, "workflow": (backlog.get(name, {}).get("workflow") or {}).get("name"),
                        "corrections": quality.get(name, {}).get("corrections"),
                        "values": {measure: _value(cells, measure) for measure in MEASURES}, "cells": cells})
    limits = {name: _limits(entries, name) for name in MEASURES}
    pair, unknown = _pair(entries, list(asked))
    for entry in entries:
        entry["cells"] = _leveled(entry["cells"], limits)
    return {"tasks": entries, "unfinished": open_tasks, "unknown": unknown, "limits": limits, "pair": pair}
