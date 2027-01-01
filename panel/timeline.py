"""Steps of one task, by cycle and in order, from its events and sessions."""
from __future__ import annotations

import datetime

from panel.records import total
from runner.records.moments import MOMENT
from runner.records.telemetry import ROUND

# What each event adds to the line. Sessions and gates have their own rows.
DETAILS = {"red": ("gate", "status", "confirmed"), "correction": ("round", "findings"),
           "recovery": ("cause", "used", "limit"), "review": ("role", "round", "verdict", "criteria", "severity"),
           "interruption": ("cause",), "wait": ("cause", "resumes_at"), "wait_end": ("cause",), "gate_wait": ("gate_stage",),
           "resume": ("previous_state", "cause"), "pause": ("previous_state",), "cancel": ("previous_state", "reason"),
           "configuration": ("roles",), "task_start": ("purpose", "task_attempt"), "task_end": ("result",),
           "escalation": ("role", "original", "used", "reason", "count"), "cycle_end": ("result", "cause"),
           "files_wait": ("holders", "files"), "integration": ("result", "conflicts", "shared")}
SESSION = ("number", "role", "model", "effort", "duration_seconds", "cost", "partial", "pass", "result", "cause")


def seconds(stamp: str) -> float:
    return datetime.datetime.strptime(stamp, MOMENT).replace(tzinfo=datetime.timezone.utc).timestamp()


def _before(stamp: str, duration: float | None) -> str:
    moment = datetime.datetime.fromtimestamp(seconds(stamp) - (duration or 0), datetime.timezone.utc)
    return moment.strftime(MOMENT)


def interval(gate: dict) -> tuple[str, str]:
    """Start and end of a gate. An event without them has only its duration."""
    end = gate.get("finished_at") or gate["at"]
    return gate.get("started_at") or _before(end, gate["duration_seconds"]), end


def gates_round(events: list[dict]) -> dict:
    """One round of gates. Gates that ran together count once in the duration, and those out of the stage in none of
    the counts."""
    spans = [interval(event) for event in events]
    elapsed, reach = 0.0, None
    for start, end in sorted((seconds(start), seconds(end)) for start, end in spans):
        elapsed += max(0.0, end - (start if reach is None else max(start, reach)))
        reach = end if reach is None else max(reach, end)
    latest = max(zip(spans, events), key=lambda found: found[0][1])[1]
    applied = [event for event in events if event["status"] != "NOT_APPLICABLE"]
    return {"kind": "gates", "at": min(start for start, _ in spans), "duration_seconds": elapsed,
            "passed": sum(event["status"] == "PASS" for event in applied), "of": len(applied), "last": latest["gate"],
            "reused": sum(bool(event.get("reused_from")) for event in applied),
            "failed": sorted(event["gate"] for event in applied if event["status"] != "PASS")}


def _session(row: dict) -> dict:
    return {"kind": "session", "at": row["started_at"], **{key: row[key] for key in SESSION}}


def _steps(events: list[dict], rows: list[dict]) -> list[dict]:
    """The order of the file is the order of the facts, also inside the same second."""
    opened = {event["session"] for event in events if event["event"] == "session"}
    timed = [row for row in rows if row["started_at"]]
    by_number = {row["number"]: row for row in timed}
    # A session older than the events has only its time.
    steps = [_session(row) for row in timed if row["number"] not in opened]
    together: list[dict] = []
    # The progress of a round has no step of its own and does not separate the results around it.
    for event in [*(event for event in events if event["event"] not in ROUND), None]:
        if together and (event is None or event["event"] != "gate"):
            steps.append(gates_round(together))
            together = []
        if event is None:
            continue
        if event["event"] == "session":
            if row := by_number.get(event["session"]):
                steps.append(_session(row))
        elif event["event"] == "gate":
            together.append(event)
        elif event["event"] in DETAILS:
            duration = event.get("duration_seconds")
            # A wait usually starts in the cycle before, and only its end is of this one.
            start = event["at"] if event["event"] == "wait_end" else (event.get("started_at")
                                                                      or _before(event["at"], duration))
            steps.append({"kind": event["event"], "duration_seconds": duration, "at": start,
                          **{key: event.get(key) for key in DETAILS[event["event"]]}})
    return sorted(steps, key=lambda step: step["at"])


def history(events: list[dict], rows: list[dict], task: str) -> list[dict]:
    """Cycles that worked on the task, the latest first. The cost includes a session without times."""
    members: dict[str, tuple[list, list]] = {}
    for item, place in [*((event, 0) for event in events), *((row, 1) for row in rows)]:
        if item["task"] == task:
            members.setdefault(item["cycle"], ([], []))[place].append(item)
    found = []
    for cycle in sorted(members, reverse=True):
        own, sessions = members[cycle]
        start = next((event for event in own if event["event"] == "task_start"), {})
        end = next((event for event in reversed(own) if event["event"] in ("cycle_end", "task_end")), {})
        steps = _steps(own, sessions)
        found.append({"cycle": cycle, "purpose": start.get("purpose"), "attempt": start.get("task_attempt"),
                      "workflow": (start.get("workflow") or {}).get("name"),
                      "result": end.get("result"), "cause": end.get("cause"), "cost": total(sessions, "cost"),
                      # Records of before the events do not say how the cycle ended.
                      "recorded": bool(own), "sessions": len(sessions), "at": steps[0]["at"] if steps else None,
                      "seconds": seconds(own[-1]["at"]) - seconds(own[0]["at"]) if end else None, "steps": steps})
    return found
