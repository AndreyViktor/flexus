"""The past cycles of a project as lines of boxes: resumption, check, tasks in the order they ran, stop and what did not
start.

Nothing is read here. The events are the ones of the Runner, oldest first, and the rows are the sessions. A value that
was not recorded is null, never zero.
"""
from __future__ import annotations

from typing import Callable

from panel import costs, diagram, live, rounds, timeline
from panel.records import EXPERIMENT, total
from runner.records import opening
from runner.records.moments import parse_moment

AHEAD = "ahead"
TASK, RESUMED, STOP = "task", "resumed", "stop"
HALTED = ("stopped", live.LOST, "paused", "cancelled")


def _seconds(start: str | None, end: str | None) -> float | None:
    return (parse_moment(end) - parse_moment(start)).total_seconds() if start and end else None


class Records:
    """Draw is given the delivery of a task as one cycle left it and returns its diagram."""

    def __init__(self, events: list[dict], rows: list[dict], trials: set[str], now: str,
                 draw: Callable[[dict], dict], titles: dict[str, str],
                 active: Callable[[str], bool | None] = live.runner_active):
        trials = trials | {row["cycle"] for row in rows if row["purpose"] == EXPERIMENT}
        self.events = [event for event in events if event["cycle"] not in trials]
        self.rows = [row for row in rows if row["cycle"] not in trials and row["task"]]
        self.now, self.draw, self.titles, self.active = now, draw, titles, active
        self.by_cycle = live.by_cycles(self.events)
        self.own: dict[str, list[dict]] = {}
        for row in self.rows:
            self.own.setdefault(row["cycle"], []).append(row)
        # A file with only a pause or a cancellation is not a cycle.
        self.names = sorted({*self.own, *(event["cycle"] for event in self.events
                                          if event["event"] in ("cycle_start", "task_start", "session"))})
        # Cycles of each attempt of a task, oldest first.
        self.attempts: dict[tuple, list[str]] = {}
        for name in self.names:
            for pair in self._pairs(name):
                self.attempts.setdefault(pair, []).append(name)

    def _members(self, name: str) -> list[dict]:
        return self.by_cycle.get(name, [])

    def _pairs(self, name: str) -> list[tuple]:
        return list(dict.fromkeys((event["task"], event["task_attempt"]) for event in self._members(name)
                                  if event["event"] == "task_start" and event.get("task_attempt") is not None))

    def _neighbor(self, name: str, step: int) -> str | None:
        """The cycle before or after this one that worked on the same attempt of one of its tasks."""
        found = []
        for pair in self._pairs(name):
            members = self.attempts[pair]
            index = members.index(name) + step
            if 0 <= index < len(members):
                found.append(members[index])
        return (max if step < 0 else min)(found) if found else None

    def _tasks(self, name: str) -> list[str]:
        started = [event["task"] for event in self._members(name) if event["event"] == "task_start"]
        return list(dict.fromkeys([*started, *(row["task"] for row in self.own.get(name, []))]))

    def _end(self, name: str) -> tuple[str | None, str | None, str | None]:
        """State, cause and moment of the end. Without a recorded end, only a Runner that says so is running or gone."""
        members = self._members(name)
        asked = next((live.ASKED[event["event"]] for event in reversed(members) if event["event"] in live.ASKED), None)
        if end := next((event for event in reversed(members) if event["event"] == "cycle_end"), None):
            return asked or end["result"], end["cause"], end["at"]
        if not any(event["event"] in ("cycle_start", "task_start") for event in members):
            return None, None, None
        standing = live.standing(name, self.active)
        # An older cycle may simply not have written its end. A new one records its start or its resumption.
        if standing != live.RUNNING and not any(event["event"] in ("cycle_start", "resume") for event in members):
            return None, None, None
        return asked or standing, None, None

    def _box(self, name: str, task: str) -> tuple[dict, dict]:
        """The box of a task in a cycle and the diagram behind it."""
        members = self._members(name)
        rows = [row for row in self.own.get(name, []) if row["task"] == task]
        started = any(event["event"] == "task_start" and event["task"] == task for event in members)
        if started:
            entry = live.entry(self.by_cycle, self.rows, name, task, self.active, {}, {"session": {}, "checks": {}})
        else:
            entry = {"cycle": name, "task": task, "workflow": None, "state": None, "cause": None, "sessions": rows,
                     "events": []}
        drawn = self.draw(entry)
        if started:
            current = next((step for step in drawn["steps"] if step["id"] == drawn["at"]), None)
            how = current["state"] if current else diagram.DONE
        else:
            # Old records: nothing says where the delivery was, only how it ended, when that was written.
            end = next((event for event in reversed(members)
                        if event["event"] == "task_end" and event["task"] == task), None)
            how = ({"done": diagram.DONE, "human_wait": diagram.HELD}.get(end["result"], diagram.STOPPED) if end
                   else diagram.UNRECORDED)
            for step in drawn["steps"]:
                if not step["passes"]:
                    step["state"] = diagram.UNRECORDED
            drawn["at"] = None
        box = {**diagram.box(task, TASK, how, rows), "task": task, "title": self.titles.get(task)}
        return box, drawn

    def _check(self, name: str, tasks: list[str]) -> dict | None:
        """The check of the project before the first task."""
        members = self._members(name)
        if opened := opening.openings(self.events).get(name):
            found = live.description(self.events, opened, self.now, self.active)
        else:
            # Before cycle_start, the check is the gates without a task, ahead of the first one.
            first = next((index for index, event in enumerate(members) if event["event"] == "task_start"), None)
            gates = [event for event in members[:first] if event["event"] == "gate" and event["task"] is None]
            if not gates:
                return None
            refused = sorted(event["gate"] for event in gates if event["status"] in opening.FAILURES
                             and event.get("required") and not event.get("excused"))
            found = {"usual": None, "state": opening.STOPPED if refused and not tasks else opening.PASSED,
                     "waiting_since": None, "seconds": timeline.gates_round(gates)["duration_seconds"],
                     "failed": refused, "results": rounds.finished(gates),
                     "gates": [{"status": event["status"]} for event in gates if event["status"] != "NOT_APPLICABLE"]}
        step = diagram.checked({"steps": [], "at": None, "since": None}, {"since": None, **found})["steps"][0]
        return {**step, "failed": found["failed"]}

    def _ahead(self, name: str) -> tuple[list[dict], bool]:
        """Tasks that the cycle had still to start, and whether the records say which ones."""
        chain = [name]
        while previous := self._neighbor(chain[-1], -1):
            chain.append(previous)
        start = next((event for cycle in chain for event in self._members(cycle) if event["event"] == "cycle_start"),
                     None)
        if not start:
            return [], False
        started = {task for cycle in chain for task in self._tasks(cycle)}
        # Without a queue, in the order of the backlog, only the expected task is known.
        queue = start["queue"] if start["queue"] is not None else [start["next"]] if not started else []
        return [{**diagram.box(task, TASK, AHEAD), "task": task, "title": self.titles.get(task)}
                for task in queue if task and task not in started], True

    def _cycle(self, name: str) -> dict:
        members, rows = self._members(name), self.own.get(name, [])
        state, cause, ended = self._end(name)
        names = self._tasks(name)
        drawn = [self._box(name, task) for task in names]
        tasks = [box for box, _ in drawn]
        ahead, queued = self._ahead(name)
        moments = ([members[0]["at"]] if members else []) + [row["started_at"] for row in rows if row["started_at"]]
        finished = [moment for row in rows if (moment := live.finish(row))]
        started_at = min(moments, default=None)
        # The duration ends at the last record when the Runner is gone, and leaves out the time until a resumption.
        until = ended or (self.now if state == live.RUNNING
                          else max([*(members[-1:] and [members[-1]["at"]]), *finished], default=None))
        check = self._check(name, names)
        continues, continued = self._neighbor(name, -1), self._neighbor(name, 1)
        resumed = None
        if continues:
            event = next((event for event in members if event["event"] == "resume"), None)
            _, before, at = self._end(continues)
            resumed = {**diagram.box("retomada", RESUMED, diagram.DONE), "from": continues,
                       "cause": event["cause"] if event else before,
                       "stopped_at": event.get("stopped_at") if event else at}
        stop = None
        # A stop in the initial check stays in its box.
        if state in HALTED and (names or not check):
            last = next(((box, found) for box, found in reversed(drawn) if box["state"] != diagram.DONE), None)
            later = self._members(continued)[0]["at"] if continued else None
            stop = {**diagram.box("parada", STOP, last[0]["state"] if last else diagram.stand(state, cause, None, False)),
                    "cause": cause, "lost": state == live.LOST, "task": last and last[0]["task"],
                    "step": last and last[1]["at"], "at": until, "resumed_at": later,
                    "waited": _seconds(until, later)}
        measured = costs.measures(rows, None)
        codes = {"events": not any(event["event"] == "task_start" for event in members) and bool(rows),
                 "end": state is None, "queue": not queued, "times": "seconds" in measured["missing"],
                 "cost": "cost" in measured["missing"]}
        return {"cycle": name, "state": state, "cause": cause, "started_at": started_at,
                "ended_at": ended, "seconds": _seconds(started_at, until), "cost": total(rows, "cost"),
                "sessions": len(rows), "waited": sum(event["duration_seconds"] for event in members
                                                     if event["event"] == "gate_wait") or None,
                "without": {key: count for key, count in measured["missing"].items() if key in ("cost", "seconds")},
                "missing": [code for code, absent in codes.items() if absent],
                "continues": continues, "continued_by": continued, "resumed": resumed, "check": check,
                "stop": stop, "tasks": [*tasks, *ahead]}

    def listed(self) -> list[dict]:
        return [self._cycle(name) for name in reversed(self.names)]

    def opened(self, cycle: str, task: str) -> dict | None:
        """The diagram of a task in a cycle, or None when the records do not have it."""
        if cycle not in self.names or task not in self._tasks(cycle):
            return None
        box, drawn = self._box(cycle, task)
        return {"cycle": cycle, "task": task, "title": box["title"], "diagram": drawn}
