"""The five tabs of Statistics, each one calculated over a cut of the deliveries: all of them or one group of them."""
from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Callable

from panel import catalog, costs as money, package, performance as times, quality as reviews, runtime
from panel.comparison import comparison as agents
from panel.difference import difference
from runner import report


@dataclass(frozen=True)
class Cut:
    """What a tab counts. Tasks are the ones of its group, or None for all of them."""
    rows: list[dict]
    events: list[dict]
    document: dict
    # Sessions of the experiment and every session with it. A group has none, because the experiment is in no group.
    trial: list[dict]
    every: list[dict]
    # Every event, where the reviews of the sessions of both are.
    all_events: list[dict]
    tasks: frozenset[str] | None = None

    def quality(self) -> dict:
        return {task: found["quality"] for task, found in self.document["tasks"].items()}


class Cuts:
    """The cuts of one reading. The report of a group is only built when a tab asks for it."""

    def __init__(self, common: Path, inputs: Callable[[], dict], whole: Cut):
        """Inputs gives the ones of the report, already without the experiment."""
        self.common, self.inputs, self.whole = common, inputs, whole
        self._found: dict[str, Cut] = {package.ALL: whole}

    @cached_property
    def conditions(self) -> dict[str, str]:
        return package.conditions(self.whole.rows, self.whole.events, package.recorded(self.common))

    def cut(self, condition: str = package.ALL) -> Cut:
        if condition not in self._found:
            tasks = frozenset(task for task, group in self.conditions.items() if group == condition)
            own = lambda items: [item for item in items if item["task"] in tasks]
            # An event without a task, as the start of a cycle, stays with the cycles that ran a task of the group.
            cycles = {row["cycle"] for row in own(self.whole.rows)}
            events = [event for event in self.whole.events
                      if event["task"] in tasks or event["task"] is None and event["cycle"] in cycles]
            document = report.build({**(inputs := self.inputs()), "records": own(inputs["records"]), "events": events})
            self._found[condition] = Cut(own(self.whole.rows), events, document, [], [], self.whole.all_events, tasks)
        return self._found[condition]

    def named(self, group: str) -> list[str]:
        return sorted(task for task, found in self.conditions.items() if found == group)


def order(rows: list[dict]) -> list[str]:
    """Tasks by their latest session, the oldest first."""
    found: dict[str, None] = {}
    for row in rows:
        found.pop(row["task"], None)
        found[row["task"]] = None
    return list(found)


def costs(cut: Cut, board: dict) -> dict:
    changed = {task: found["per_thousand_lines"] for task, found in cut.document["tasks"].items()}
    lines = {task: found["estimated_cost_usd"] if isinstance(found, dict) else None for task, found in changed.items()}
    names = {task["id"]: task["workflow"]["name"] for task in board["tasks"]}
    # Only the deliveries are compared with each other: the experiment repeats the same tasks.
    return {"delivery": money.costs(cut.rows, lines, board["done"], names, cut.all_events),
            "experiment": money.costs(cut.trial, {}, events=cut.all_events),
            "all": money.costs(cut.every, {}, events=cut.all_events) if cut.trial and cut.rows else None}


def performance(cut: Cut, project: Path, promoted: Path | None) -> dict:
    found = times.performance(cut.document, cut.events, cut.rows)
    own, imposed = {gate["id"] for gate in catalog.gates(project)}, runtime.gates(promoted)

    def owner(name: str) -> str | None:
        if name in imposed:
            return "flexus"
        # Without a catalog to compare, no gate of the project is an old one.
        return "project" if name in own or not own else None
    return {**found, "gates": [{**gate, "owner": owner(gate["gate"])} for gate in found["gates"]]}


def quality(cut: Cut, project: Path) -> dict:
    found = [item for item in reviews.findings(project) if cut.tasks is None or item["task"] in cut.tasks]
    return reviews.quality(cut.quality(), order(cut.rows), found)


def comparison(cut: Cut, board: dict) -> dict:
    """The deliveries only: the experiment repeats the same tasks."""
    return agents(cut.rows, board["tasks"], cut.quality(), order(cut.rows))


def compared_tasks(cut: Cut, board: dict, asked: list[str]) -> dict:
    """The finished deliveries by step, with the difference of the pair asked."""
    return difference(costs(cut, board)["delivery"], board["tasks"], cut.quality(), asked)
