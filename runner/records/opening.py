"""The opening of a cycle: the check of the project before its first task, read from the events.

Status and the panel describe it with the same functions. A cycle records it from 0.13.0, with cycle_start.
"""
from __future__ import annotations

import datetime
from statistics import median
from typing import Callable

from runner.machine import state
from runner.records import moments

RUNNING, LOST, UNKNOWN, PASSED, FINISHED, STOPPED = "running", "lost", "unknown", "passed", "finished", "stopped"
# A cycle that only checks the project of an experiment is not of this project.
EXPERIMENT = "experiment"
FAILURES = ("FAIL", "BLOCKED")


def open_round(events: list[dict]) -> dict | None:
    """The round of gates still running, from the events of a task or of an opening, oldest first.

    A round is open while its opening is followed only by starts and provisional results: any other event ends it. The caller
    knows whether the cycle still runs.
    """
    finished = []
    for event in reversed(events):
        if event["event"] == "gate_start":
            continue
        if event["event"] == "gate_provisional":
            finished.insert(0, {"gate": event["gate"], "status": event["status"]})
            continue
        if event["event"] != "gates_open":
            return None
        ran = {item["gate"] for item in finished}
        return {"stage": event["gate_stage"], "commit": event["commit"], "red": event["red"],
                "opened_at": event["at"], "pending": [name for name in event["gates"] if name not in ran],
                "provisional": finished}
    return None


def _moment(stamp: str) -> datetime.datetime:
    return datetime.datetime.strptime(stamp, moments.MOMENT)


def _seconds(start: str, end: str) -> float:
    return (_moment(end) - _moment(start)).total_seconds()


def openings(events: list[dict]) -> dict[str, list[dict]]:
    """The events of each cycle that recorded its start, until its first task, in the order written."""
    found: dict[str, list[dict]] = {}
    opened = set()
    for event in events:
        cycle = event["cycle"]
        if event["event"] == "cycle_start":
            found[cycle] = []
        elif event["event"] == "task_start":
            opened.add(cycle)
        if cycle in found and cycle not in opened:
            found[cycle].append(event)
    return found


def without_task(events: list[dict]) -> set[str]:
    """Cycles that recorded their start and opened no task, which are not executions of the backlog."""
    started = {event["cycle"] for event in events if event["event"] == "cycle_start"}
    return started - {event["cycle"] for event in events if event["event"] == "task_start"}


def runner_of(start: dict) -> bool | None:
    """Whether the Runner that recorded the start still runs. None when it cannot be verified."""
    try:
        return state.recorded_process_active(start["runner"])
    except (state.StateError, OSError, KeyError, TypeError):
        return None


def _ran(gates: list[dict]) -> list[dict]:
    """The gates that were really run: not the reused ones, the copies of a shared run or those out of the stage."""
    return [gate for gate in gates if gate.get("started_at") and gate.get("finished_at")
            and not gate.get("reused_from") and not gate.get("same_as")]


def usual(events: list[dict], cycle: str, names: set[str]) -> dict | None:
    """What the earlier approved checks with these same gates took, from the first start to the last end.

    Records without cycle_start count too: their checks are the gates without a task.
    """
    rounds: dict[str, list[dict]] = {}
    for event in events:
        if event["event"] == "gate" and event["task"] is None and event["cycle"] < cycle:
            rounds.setdefault(event["cycle"], []).append(event)
    lasted = []
    for gates in rounds.values():
        ran = _ran(gates)
        refused = any(gate["status"] in FAILURES and gate["required"] and not gate["excused"] for gate in gates)
        if names and not refused and {gate["gate"] for gate in ran} == names:
            lasted.append(_seconds(min(gate["started_at"] for gate in ran),
                                   max(gate["finished_at"] for gate in ran)))
    return {"median": median(lasted), "longest": max(lasted), "of": len(lasted)} if lasted else None


def describe(members: list[dict], events: list[dict], now: str,
             active: Callable[[dict], bool | None] = runner_of) -> dict:
    """One opening, from its events. Events are every one recorded, to compare its time with the earlier ones."""
    start, cycle = members[0], members[0]["cycle"]
    passed = next((event for event in events if event["cycle"] == cycle and event["event"] == "task_start"), None)
    end = next((event for event in members if event["event"] == "cycle_end"), None)
    if passed:
        standing, ended = PASSED, passed["at"]
    elif end:
        standing, ended = FINISHED if end["result"] == FINISHED else STOPPED, end["at"]
    else:
        standing, ended = {True: RUNNING, False: LOST, None: UNKNOWN}[active(start)], None
    # The last thing that the Runner said about the turn of the gates.
    turn = next((event for event in reversed(members)
                 if event["event"] in ("gates_waiting", "gate_wait", "gates_open", "gate")), None)
    waiting = turn["at"] if turn and turn["event"] == "gates_waiting" and not ended else None
    results = [event for event in members if event["event"] == "gate"]
    current = open_round(members) if standing in (RUNNING, UNKNOWN) else None
    opening = next((event for event in reversed(members) if event["event"] == "gates_open"), None)
    # A round still open tells neither what it reuses nor what it repeated, which only the gate events record.
    finished = [{**item, "reused_from": None, "repeated": False} for item in current["provisional"]] if current else [
        {"gate": event["gate"], "status": event["status"], "reused_from": event.get("reused_from"),
         "repeated": bool(event.get("repeated"))} for event in results if event["status"] != "NOT_APPLICABLE"]
    waited = sum(event["duration_seconds"] for event in members if event["event"] == "gate_wait")
    if waiting:
        waited += _seconds(waiting, now)
    # A lost Runner stopped at an unknown moment, so its time ends at its last record.
    until = ended or (members[-1]["at"] if standing == LOST else now)
    names = set(opening["gates"]) if opening else {event["gate"] for event in _ran(results)}
    return {"cycle": cycle, "purpose": start["purpose"], "execution": start["execution"], "state": standing,
            "cause": end["cause"] if end else None, "started_at": start["at"], "ended_at": ended,
            "queue": start["queue"], "next": start["next"], "limit": start["limit"], "waiting_since": waiting,
            "seconds": max(int(_seconds(start["at"], until) - waited), 0), "gates": finished,
            "pending": current["pending"] if current else [],
            "failed": sorted(event["gate"] for event in results
                             if event["status"] in FAILURES and event["required"] and not event["excused"]),
            "usual": usual(events, cycle, names)}


def current(events: list[dict], execution: str, updated_at: str | None, now: str,
            active: Callable[[dict], bool | None] = runner_of) -> dict | None:
    """The opening that says what an execution does now, or None when its recorded state says it.

    It is the latest one of the execution, while it opened no task, did not finish well and is not older than the last
    change of the state.
    """
    found = [members for members in openings(events).values()
             if members[0]["execution"] == execution and members[0]["purpose"] != EXPERIMENT]
    if not found:
        return None
    members = max(found, key=lambda members: (members[0]["at"], members[0]["cycle"]))
    if updated_at and members[0]["at"] < updated_at:
        return None
    described = describe(members, events, now, active)
    return None if described["state"] in (PASSED, FINISHED) else described
