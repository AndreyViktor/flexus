"""The report of each task, built again only when a record or an event of the task changed, and the whole report.

Status needs the sessions, the quality, the time and the workflow of every task, and none of them compares two tasks.
What compares them, as the groups and the calibration, is in the whole report, built when a screen asks for it.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import threading
from typing import Callable

from panel.records import sessions
from runner import report
from runner.records import opening


@dataclass(frozen=True)
class Part:
    """What one task gives to Status. The sessions include the experiment, and the rest leaves it out."""
    rows: list[dict]
    quality: dict
    time: list[dict]
    workflows: list[dict]


def _part(inputs: dict, trials: set[str]) -> Part:
    document = whole = report.build(inputs)
    if trials:
        document = report.build({**inputs, **{key: [item for item in inputs[key] if item["cycle"] not in trials]
                                              for key in ("records", "events")}})
    return Part(sessions(whole, inputs["records"], inputs["prices"]),
                {task: found["quality"] for task, found in document["tasks"].items()}, document["time"],
                document["workflows"])


class Parts:
    """The part of each task, kept between the readings."""

    def __init__(self):
        self._kept: dict[str | None, tuple[tuple, Part]] = {}

    def update(self, inputs: dict, trials: set[str]) -> Part:
        """Every part together, as the whole report would give them, with the sessions in the order of the records."""
        idle = opening.without_task(inputs["events"])
        records, events = defaultdict(list), defaultdict(list)
        for record in inputs["records"]:
            records[record["task"]].append(record)
        for event in inputs["events"]:
            if event["cycle"] not in idle:
                events[event["task"]].append(event)
        kept = {}
        for task in sorted({*records, *events} - {None}) + [None] * (None in records):
            # An unchanged file gives the same objects again, so comparing them costs almost nothing.
            own = (records[task], events[task], trials & {event["cycle"] for event in events[task]}, inputs["prices"])
            found = self._kept.get(task)
            kept[task] = found if found and found[0] == own else (own, _part(
                {**inputs, "records": own[0], "events": own[1], "commits": []}, own[2]))
        self._kept = kept
        parts = {task: part for task, (_, part) in kept.items()}
        rows = {task: iter(part.rows) for task, part in parts.items()}
        time = [row for part in parts.values() for row in part.time]
        return Part([next(rows[record["task"]]) for record in inputs["records"]],
                    {task: found for part in parts.values() for task, found in part.quality.items()},
                    # The report leaves the tasks without a measured time at the end.
                    sorted(time, key=lambda row: row["total"] is None),
                    [row for part in parts.values() for row in part.workflows])


class Document(dict):
    """The whole report, built at the first key that the parts do not have."""

    def __init__(self, known: dict, build: Callable[[], dict]):
        super().__init__(known)
        self._build, self._building = build, threading.Lock()

    def __missing__(self, key: str) -> object:
        with self._building:
            if key not in self:
                for name, value in self._build().items():
                    self.setdefault(name, value)
        # A key that the report does not have either is an error, and not another build.
        return dict(self)[key]
