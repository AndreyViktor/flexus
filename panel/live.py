"""What each cycle does now, how long it usually takes and what asks for a person."""
from __future__ import annotations

from collections import defaultdict
import datetime
import os
from pathlib import Path
import sys
from typing import Callable

from panel.records import EXPERIMENT, usual
from runner import state
from runner.state import parse_moment
from runner.status import IDLE_MINUTES
from runner.telemetry import FAILED, FINISHED

RECENT = 12
# A step is slow only well beyond the longest one in the records, and never before the idle time of the status.
SLOW = 1.5
RUNNING, LOST, UNKNOWN = "running", "lost", "unknown"
SESSION, CHECKS, OPENING = "session", "checks", "opening"
# The end of a cycle only says that it stopped. These events, written before it, say that a person asked for it.
ASKED = {state.PAUSE: "paused", state.CANCEL: "cancelled"}
# Events that end the checks made after a session.
FOLLOWING = ("session", "task_end", "cycle_end")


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
        # The name has the local time, and an hour repeats when the summer time ends: the later one counts.
        opened = datetime.datetime.strptime(stamp, "%Y%m%dT%H%M%S")
        return process_start(identity) <= max(opened.timestamp(), opened.replace(fold=1).timestamp()) + 2
    except (ValueError, OSError, StopIteration, state.StateError):
        return None


def _seconds(start: str, end: str) -> float:
    return (parse_moment(end) - parse_moment(start)).total_seconds()


def _ended(row: dict | None) -> bool:
    return bool(row and row["ended_at"] and not row["partial"])


def recorded(common: Path) -> dict | None:
    """The execution as the Runner keeps it to continue later.

    Only this file says until when a wait lasts, what a person asked, which tasks the same cycle still opens and the
    agent of the roles that did not start.
    """
    execution = state.Execution(common / state.DIRECTORY)
    if not (document := execution.load()):
        return None
    cycle, task, request = document["cycle"], document["task"], execution.requested()
    return {"task": task["id"], "state": document["state"], "cause": document["cause"],
            "until": document.get("wait", {}).get("resumes_at"), "request": request["action"] if request else None,
            "queue": cycle["queue"] or [], "auto_resume": cycle.get("auto_resume"),
            "agents": {role: {key: agent[key] for key in ("model", "effort")}
                       for role, agent in task["agents"].items()}}


def open_execution(execution: dict | None) -> dict | None:
    """The recorded execution, when the Runner can still continue it."""
    return execution if execution and execution["state"] not in state.ENDED else None


def usual_times(events: list[dict], rows: list[dict]) -> dict:
    """Usual time of a session by role, model and effort, and of the checks that follow the session of each role.

    The Runner writes the results of the gates only when the round ends, so the time from the end of a session to the
    next step is the only measure that the panel can compare with a round still open.
    """
    lasted, checked = defaultdict(list), defaultdict(list)
    for row in rows:
        if _ended(row) and row["duration_seconds"] is not None:
            lasted[(row["role"], row["model"], row["effort"])].append(row["duration_seconds"])
    by_number = {(row["cycle"], row["task"], row["number"]): row for row in rows}
    current: dict[str, dict | None] = {}
    for event in events:
        cycle, open_row = event["cycle"], current.get(event["cycle"])
        if event["event"] in FOLLOWING:
            # Nothing is checked after a session that failed.
            if _ended(open_row) and open_row["result"] != FAILED:
                checked[open_row["role"]].append(max(0.0, _seconds(open_row["ended_at"], event["at"])))
            current[cycle] = (by_number.get((cycle, event["task"], event["session"]))
                              if event["event"] == "session" else None)
    return {"session": {key: found for key, values in lasted.items() if (found := usual(values))},
            "checks": {role: found for role, values in checked.items() if (found := usual(values))}}


def _phase(members: list[dict], sessions: list[dict], known: dict) -> dict:
    """What an open cycle does now, from the last task that it started."""
    last = next((event for event in reversed(members) if event["event"] in ("session", "task_end", "task_start")),
                members[-1])
    phase = {"kind": OPENING, "role": None, "session": None, "since": last["at"], "usual": None}
    if last["event"] != "session":
        return phase
    row = next((row for row in sessions if row["number"] == last["session"]), None)
    if _ended(row):
        return {**phase, "kind": CHECKS, "role": row["role"], "since": row["ended_at"],
                "usual": known["checks"].get(row["role"])}
    # The harness may report a result and go on, so only the end of the record closes the session.
    return {**phase, "kind": SESSION, "role": last["role"], "session": last["session"],
            "usual": known["session"].get((row["role"], row["model"], row["effort"])) if row else None}


def cycles(events: list[dict], rows: list[dict], active: Callable[[str], bool | None] = runner_active,
           written: dict[str, str] | None = None, known: dict | None = None) -> list[dict]:
    """The latest cycles, newest first. Written has the last change of the consumption of each cycle."""
    known = known or {"session": {}, "checks": {}}
    by_cycle = defaultdict(list)
    for event in events:
        by_cycle[event["cycle"]].append(event)
    found = []
    # A pause or a cancellation without a cycle has its own file and opens nothing.
    opened = sorted({event["cycle"] for event in events if event["event"] in ("task_start", "session")}, reverse=True)
    # The section of the experiment lists its executions. Here only the latest one may need attention.
    trials = {event["cycle"] for event in events if event.get("purpose") == EXPERIMENT} - set(opened[:1])
    for name in [name for name in opened if name not in trials][:RECENT]:
        # The order of the file is the order of the facts: events of the same second stay as written.
        members = by_cycle[name]
        end = next((event for event in reversed(members) if event["event"] == "cycle_end"), None)
        start = next((event for event in reversed(members) if event["event"] == "task_start"), None)
        since = members[members.index(start):] if start else members
        task = start["task"] if start else None
        own = [row for row in rows if row["cycle"] == name and row["task"] == task]
        alive = None if end else active(name)
        asked = next((ASKED[event["event"]] for event in reversed(since) if event["event"] in ASKED), None)
        gates = {event["gate"]: event["status"] for event in since if event["event"] == "gate"}
        found.append({
            "cycle": name, "task": task, "purpose": start.get("purpose") if start else None,
            "workflow": start.get("workflow") if start else None,
            "state": (asked or end["result"]) if end else {True: RUNNING, False: LOST, None: UNKNOWN}[alive],
            "cause": end["cause"] if end else None, "started_at": members[0]["at"],
            "ended_at": end["at"] if end else None,
            # The consumption of an open session is written between events.
            "last_activity": max(members[-1]["at"], (written or {}).get(name, "")),
            "gates": [{"gate": gate, "status": gates[gate]} for gate in sorted(gates)],
            "corrections": sum(event["event"] == "correction" for event in since),
            "recoveries": sum(event["event"] == "recovery" for event in since),
            "sessions": own, "phase": None if end else _phase(since, own, known)})
    return found


def _of_cycle(cycle: dict, at: str) -> dict | None:
    """The alert of an open cycle: no answer from the model, or well beyond any other time in the records."""
    phase = cycle["phase"]
    elapsed = _seconds(phase["since"], at)
    quiet = _seconds(max(phase["since"], cycle["last_activity"]), at)
    common = {"level": "warning", "task": cycle["task"], "cycle": cycle["cycle"], "phase": phase["kind"],
              "role": phase["role"]}
    if phase["kind"] == SESSION and quiet > IDLE_MINUTES * 60:
        return {**common, "kind": "idle", "seconds": quiet}
    if phase["usual"] and elapsed > max(IDLE_MINUTES * 60, SLOW * phase["usual"]["longest"]):
        return {**common, "kind": "slow", "seconds": elapsed, "longest": phase["usual"]["longest"]}
    return None


def _stop(found: dict, recent: list[dict], at: str, execution: dict | None) -> dict | None:
    """The alert of the recorded execution when no process continues it. Only a failure is urgent."""
    if not execution:
        return None
    task, name, until = execution["task"], execution["state"], execution["until"]
    latest = next((cycle for cycle in recent if cycle["task"] == task and cycle["purpose"] != EXPERIMENT), None)
    alert = {"level": "warning", "task": task, "cycle": latest and latest["cycle"], "cause": execution["cause"],
             "until": until, "auto_resume": execution["auto_resume"], "trial": False}
    if name == RUNNING:
        return {**alert, "kind": LOST, "level": "critical"} if latest and latest["state"] == LOST else None
    if name == ASKED[state.CANCEL]:
        # The Runner opens nothing until a person puts the task back.
        return {**alert, "kind": name} if task in found["blocking"] else None
    # A person may have concluded the task after the stop.
    if name in state.ENDED or any(item["id"] == task and item["state"] == "DONE" for item in found["tasks"]):
        return None
    if name in state.WAITING.values():
        return {**alert, "kind": "ready" if until and until <= at else "waiting"}
    if name == ASKED[state.PAUSE]:
        return {**alert, "kind": name}
    return {**alert, "kind": "stopped", "level": "critical" if name == "stopped" else "warning"}


def _trial(recent: list[dict]) -> dict | None:
    """The alert of an execution of the experiment, whose state is in its own clone."""
    if not recent or recent[0]["purpose"] != EXPERIMENT or recent[0]["state"] in (RUNNING, UNKNOWN, FINISHED):
        return None
    cycle, lost = recent[0], recent[0]["state"] == LOST
    return {"kind": LOST if lost else "stopped", "level": "critical" if lost else "warning", "task": cycle["task"],
            "cycle": cycle["cycle"], "cause": cycle["cause"], "until": None, "auto_resume": None, "trial": True}


def attention(found: dict, recent: list[dict], at: str, execution: dict | None = None,
              pending: bool = True) -> list[dict]:
    """What a person should look at, the most urgent first. Pending tells whether the experiment has executions left."""
    items = [_stop(found, recent, at, execution), _trial(recent) if pending else None]
    items = [item for item in items if item]
    items += [alert for cycle in recent if cycle["state"] == RUNNING and (alert := _of_cycle(cycle, at))]
    # The alert of the execution already says what to do with its task.
    known = {item["task"] for item in items}
    known |= {cycle["task"] for cycle in recent if cycle["state"] in (RUNNING, UNKNOWN)}
    if blocking := [task for task in found["blocking"] if task not in known]:
        items.append({"kind": "blocked", "level": "critical", "task": blocking[0], "tasks": blocking})
    for task in found["tasks"]:
        kind = "acceptance" if task["state"] == "DONE" else "human"
        if task["awaits"]:
            # The first sentence says what to do. The rest stays one click away.
            text, _, more = (task["action"] or "").partition(". ")
            items.append({"kind": kind, "level": "warning", "task": task["id"], "missing": task["missing"],
                          "text": text + "." if more else text, "more": more})
    return sorted(items, key=lambda item: item["level"] != "critical")
