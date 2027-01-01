"""The initial checks of the recorded cycles, found once for all the deliveries of a reading."""
from __future__ import annotations

from typing import Callable

from panel.live import description, runner_active
from runner.records import opening


class Openings:
    def __init__(self, events: list[dict]):
        self._opened = opening.openings(events)
        self._first: dict[str, str] = {}
        for event in events:
            if event["event"] == "task_start":
                self._first.setdefault(event["cycle"], event["task"])
        # A check is compared with the gates of the earlier ones, and ends at the first task of its cycle.
        self._events = [event for event in events
                        if event["event"] == "task_start" or event["event"] == "gate" and event["task"] is None]

    def of(self, entry: dict, now: str, active: Callable[[str], bool | None] = runner_active,
           known: dict | None = None) -> dict | None:
        """The opening of the delivery, when its task is the first one of a cycle that recorded it."""
        for name in entry["cycles"]:
            if name in self._opened and self._first.get(name) == entry["task"]:
                return description(self._events, self._opened[name], now, active, known)
        return None
