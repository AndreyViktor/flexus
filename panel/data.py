"""Data of the panel, derived from the session records and events. Nothing is written and no model is called.

Consumption and cost come from runner.report, so that the panel and the report never disagree.
"""
from __future__ import annotations

import datetime
from pathlib import Path
import sys
from typing import Callable

from flexus_config.configuration import ConfigError, resolve_config
from runner import report, state, telemetry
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


def runner_active(cycle: str) -> bool | None:
    """Tell whether the process that named the cycle still runs. None when it cannot be verified."""
    stamp, _, pid = cycle.rpartition("-")
    try:
        identity = state.process_identity(int(pid))
        if identity is None:
            return False
        if sys.platform == "darwin":
            # A process that started after the cycle only reused its number.
            opened = datetime.datetime.strptime(stamp, "%Y%m%dT%H%M%S").timestamp()
            return int(identity.split(":")[0]) <= opened + 1
        return True
    except (ValueError, OSError, state.StateError):
        return None


def cycles(events: list[dict], rows: list[dict], active: Callable[[str], bool | None] = runner_active) -> list[dict]:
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
            "last_event": {"event": members[-1]["event"], "at": members[-1]["at"]},
            "gates": [{"gate": gate, "status": gates[gate]} for gate in sorted(gates)],
            "corrections": sum(event["event"] == "correction" for event in members[since:]),
            "recoveries": sum(event["event"] == "recovery" for event in members[since:]),
            "sessions": [row for row in rows if row["cycle"] == name and row["task"] == task]})
    return found


def workflow(project: Path) -> dict:
    """Configured agent of each role and the flows available today."""
    try:
        agents = resolve_config(project)["agents"]
    except (ConfigError, KeyError) as exc:
        return {"agents": {}, "flows": list(FLOWS), "error": str(exc)}
    return {"agents": {role: {"model": agents[role].get("model"), "effort": agents[role].get("effort")}
                       for role in ROLES if role in agents}, "flows": list(FLOWS), "error": None}


class Source:
    """Reads a project and rebuilds the report only when a record or the backlog changes."""

    def __init__(self, project: Path):
        self.project = Path(project).resolve()
        self.runs = telemetry.runs_directory(self.project)
        self._signature: tuple | None = None
        self._events: list[dict] = []
        self._sessions: list[dict] = []
        self._tasks: dict = {}

    def _current(self) -> tuple:
        paths = [*(self.runs.glob("*.jsonl") if self.runs.is_dir() else ()),
                 *(self.runs.glob("*.ndjson") if self.runs.is_dir() else ()), self.project / "docs/TASKS.md"]
        return tuple(sorted((path.name, path.stat().st_mtime_ns, path.stat().st_size)
                            for path in paths if path.is_file()))

    def read(self) -> dict:
        signature = self._current()
        if signature != self._signature:
            inputs = report.collect(self.project)
            self._events, self._tasks = inputs["events"], inputs["tasks"]
            self._sessions = sessions(report.build(inputs))
            self._signature = signature
        return {"at": state.now(), "project": self.project.name, "roles": list(ROLES), "sessions": self._sessions,
                "cycles": cycles(self._events, self._sessions),
                "tasks": {task: found[0] for task, found in self._tasks.items()}, "workflow": workflow(self.project)}
