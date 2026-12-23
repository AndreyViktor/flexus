"""Data of the panel, derived from the session records and events. Nothing is written and no model is called.

Consumption and cost come from runner.report, so that the panel and the report never disagree.
"""
from __future__ import annotations

import datetime
import os
from pathlib import Path
import sys
from typing import Callable

from panel import board, control
from panel.performance import performance
from panel.settings import settings
from panel.timeline import timeline
from runner import experiment, report, state, telemetry
from runner.roles import DEVELOPER, REVIEWER, ROLES

RECENT_CYCLES = 12
VALUES = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens", "calls", "duration_seconds",
          "max_context_tokens")
PLAIN = ("cycle", "task", "role", "attempt", "task_attempt", "purpose", "model", "effort", "started_at", "ended_at",
         "partial")
# Flows that the Runner executes today. The profiles of phase J enter here when T038 delivers them.
FLOWS = ({"id": "feature-delivery", "roles": list(ROLES)}, {"id": "[TRIVIAL]", "roles": [DEVELOPER, REVIEWER]})


def sessions(document: dict) -> list[dict]:
    """Flatten the sessions of the report. The cost is the reported one or, without it, the estimated one."""
    rows = []
    for session in document["sessions"]:
        row = {key: session[key] for key in PLAIN}
        row.update({key: session[key]["value"] for key in VALUES})
        origin = next((key for key in ("cost_usd", "estimated_cost_usd") if session[key]["value"] is not None), None)
        row["cost"] = session[origin]["value"] if origin else None
        row["cost_origin"] = {"cost_usd": "harness", "estimated_cost_usd": "estimated"}.get(origin)
        rows.append(row)
    return rows


def process_start(identity: str) -> float:
    """Moment when the process of a state.process_identity started: seconds on macOS, ticks since the boot on Linux."""
    first, second = identity.split(":")
    if sys.platform == "darwin":
        return float(first)
    boot = next(line for line in Path("/proc/stat").read_text().splitlines() if line.startswith("btime "))
    return int(boot.split()[1]) + int(second) / os.sysconf("SC_CLK_TCK")


def runner_active(cycle: str) -> bool | None:
    """Tell whether the process that named the cycle still runs. None when it cannot be verified."""
    stamp, _, pid = cycle.rpartition("-")
    try:
        identity = state.process_identity(int(pid))
        if identity is None:
            return False
        # A process that started after the cycle only reused its number. The boot time of Linux has whole seconds.
        opened = datetime.datetime.strptime(stamp, "%Y%m%dT%H%M%S").timestamp()
        return process_start(identity) <= opened + 2
    except (ValueError, OSError, StopIteration, state.StateError):
        return None


def _stamp(nanoseconds: int) -> str:
    return datetime.datetime.fromtimestamp(nanoseconds / 1e9, datetime.timezone.utc).strftime(state.MOMENT)


def cycles(events: list[dict], rows: list[dict], active: Callable[[str], bool | None] = runner_active,
           written: dict[str, str] | None = None) -> list[dict]:
    """The latest cycles, newest first, with the current stage of each one."""
    by_cycle: dict[str, list[dict]] = {}
    for event in events:
        by_cycle.setdefault(event["cycle"], []).append(event)
    found = []
    for name in sorted(by_cycle, reverse=True)[:RECENT_CYCLES]:
        # The order of the file is the order of the facts: events of the same second stay as written.
        members = by_cycle[name]
        end = next((event for event in reversed(members) if event["event"] == "cycle_end"), None)
        start = next((event for event in reversed(members) if event["event"] == "task_start"), None)
        opened = next((event for event in reversed(members) if event["event"] == "session"), None)
        task = start["task"] if start else None
        since = members.index(start) if start else 0
        gates = {event["gate"]: event["status"] for event in members[since:] if event["event"] == "gate"}
        alive = None if end else active(name)
        found.append({
            "cycle": name, "task": task, "purpose": start.get("purpose") if start else None,
            "state": end["result"] if end else {True: "running", False: "lost", None: "unknown"}[alive],
            "cause": end["cause"] if end else None,
            "role": opened["role"] if opened else None,
            "session_started_at": opened["at"] if opened else None,
            # The consumption of an open session is written between events.
            "last_activity": max(members[-1]["at"], (written or {}).get(name, "")),
            "gates": [{"gate": gate, "status": gates[gate]} for gate in sorted(gates)],
            "corrections": sum(event["event"] == "correction" for event in members[since:]),
            "recoveries": sum(event["event"] == "recovery" for event in members[since:]),
            "sessions": [row for row in rows if row["cycle"] == name and row["task"] == task]})
    return found


def deliveries(inputs: dict) -> tuple[dict, list[dict]]:
    """The report and the events without the experiment.

    The experiment repeats the same tasks, so the first review of a task would mix its executions.
    """
    trials = {event["cycle"] for event in inputs["events"]
              if event["event"] == "task_start" and event.get("purpose") == "experiment"}
    kept = {key: [item for item in inputs[key] if item["cycle"] not in trials] for key in ("records", "events")}
    return report.build({**inputs, **kept}), kept["events"]


def quality(document: dict) -> dict:
    """Quality of the deliveries by role, model and effort, as the report computes it."""
    groups = {name: {key: group[key] for key in ("first_review", "corrections", "rework")}
              for name, group in document["groups"]["configuration"].items()}
    tasks = {task: {**found["quality"], "wait_seconds": document["lifecycle"][task]["wait_seconds"]["value"]}
             for task, found in document["tasks"].items()}
    return {"groups": groups, "tasks": tasks, "minimum_tasks": document["minimum_tasks"]}


def trials(executions: list[dict], events: list[dict], rows: list[dict]) -> list[dict]:
    """Executions of the experiment in order, with their condition. No condition is ranked: T037 decides."""
    found = []
    for execution in executions:
        cycle = execution.get("cycle")
        own = [row for row in rows if cycle and row["cycle"] == cycle]
        members = [event for event in events if cycle and event["cycle"] == cycle]
        verdict = next((event["verdict"] for event in members if event["event"] == "review"), None)
        known = {key: [row[key] for row in own if row[key] is not None] for key in ("cost", "duration_seconds")}
        found.append({**{key: execution.get(key) for key in ("task", "condition", "started_at", "state", "cause",
                                                             "task_state")},
                      "first_review": verdict, "corrections": sum(e["event"] == "correction" for e in members),
                      **{key: sum(values) if values else None for key, values in known.items()}})
    return found


class Source:
    """Reads a project and rebuilds the report only when a record or the backlog changes."""

    def __init__(self, project: Path):
        self.project = Path(project).resolve()
        self.runs = telemetry.runs_directory(self.project)
        self.common = self.runs.parent
        self._signature: tuple | None = None
        self._found: dict = {}
        self._events: list[dict] = []

    def _current(self) -> tuple:
        paths = [*(self.runs.glob("*.jsonl") if self.runs.is_dir() else ()),
                 *(self.runs.glob("*.ndjson") if self.runs.is_dir() else ()), self.project / "docs/TASKS.md",
                 self.common / experiment.DIRECTORY / experiment.EXECUTIONS]
        return tuple(sorted((path.name, path.stat().st_mtime_ns, path.stat().st_size)
                            for path in paths if path.is_file()))

    def refresh(self) -> None:
        signature = self._current()
        if signature == self._signature:
            return
        inputs = report.collect(self.project)
        rows = sessions(report.build(inputs))
        document, events = deliveries(inputs)
        backlog = self.project / "docs/TASKS.md"
        self._events = inputs["events"]
        self._found = {"sessions": rows, "quality": quality(document), "performance": performance(document, events),
                       "trials": trials(experiment.executions(self.common), self._events, rows),
                       "backlog": board.board(backlog.read_text(encoding="utf-8") if backlog.is_file() else "")}
        self._signature = signature

    def task(self, task: str) -> list[dict]:
        self.refresh()
        return timeline(self._events, self._found["sessions"], task)

    def read(self) -> dict:
        self.refresh()
        at = state.now()
        written = {Path(name).stem: _stamp(changed) for name, changed, _ in self._signature if name.endswith(".jsonl")}
        recent = cycles(self._events, self._found["sessions"], written=written)
        return {**self._found, "at": at, "project": self.project.name, "roles": list(ROLES), "flows": list(FLOWS),
                "cycles": recent, "attention": board.attention(self._found["backlog"], recent, at),
                "settings": settings(self.project), "execution": control.available(self.common)}

    def summary(self) -> dict:
        """Short view of the project for the list of projects."""
        found = self.read()
        costs = [row["cost"] for row in found["sessions"] if row["cost"] is not None]
        states = [task["state"] for task in found["backlog"]["tasks"]]
        return {"tasks": len(states), "done": states.count("DONE"), "next": found["backlog"]["next"],
                "sessions": len(found["sessions"]), "cost": sum(costs) if costs else None,
                "attention": len(found["attention"]),
                "running": next((cycle["task"] for cycle in found["cycles"] if cycle["state"] == "running"), None)}
