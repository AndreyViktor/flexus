"""Steps of one task in order, from its events and sessions."""
from __future__ import annotations

import datetime

from runner.state import MOMENT

# What each event adds to the line. Sessions and gates have their own rows.
DETAILS = {"red": ("gate", "status", "confirmed"), "correction": ("round", "findings"),
           "recovery": ("cause", "used", "limit"), "review": ("round", "verdict", "criteria", "severity"),
           "interruption": ("cause",), "wait": ("cause", "resumes_at"), "wait_end": ("cause",),
           "resume": ("previous_state", "cause"), "pause": ("previous_state",), "cancel": ("previous_state", "reason"),
           "configuration": ("roles",), "task_start": ("purpose", "task_attempt"), "task_end": ("result",),
           "cycle_end": ("result", "cause")}


def _seconds(stamp: str) -> float:
    return datetime.datetime.strptime(stamp, MOMENT).replace(tzinfo=datetime.timezone.utc).timestamp()


def _before(stamp: str, seconds: float | None) -> str:
    moment = datetime.datetime.fromtimestamp(_seconds(stamp) - (seconds or 0), datetime.timezone.utc)
    return moment.strftime(MOMENT)


def _gates(events: list[dict]) -> dict:
    """One round of gates. Gates that ran together count once in the duration."""
    starts = [event.get("started_at") or _before(event["at"], event["duration_seconds"]) for event in events]
    ends = [event.get("finished_at") or event["at"] for event in events]
    elapsed, reach = 0.0, None
    for start, end in sorted(zip(map(_seconds, starts), map(_seconds, ends))):
        elapsed += max(0.0, end - (start if reach is None else max(start, reach)))
        reach = end if reach is None else max(reach, end)
    return {"kind": "gates", "cycle": events[0]["cycle"], "at": min(starts), "duration_seconds": elapsed,
            "passed": sum(event["status"] == "PASS" for event in events), "of": len(events),
            "failed": sorted(event["gate"] for event in events if event["status"] != "PASS")}


def timeline(events: list[dict], rows: list[dict], task: str) -> list[dict]:
    """Sessions, rounds of gates and events of the task, by start. A session without a start is left out."""
    steps = [{"kind": "session", "at": row["started_at"], **{key: row[key] for key in (
        "cycle", "role", "model", "effort", "duration_seconds", "cost", "partial")}}
        for row in rows if row["task"] == task and row["started_at"]]
    together: list[dict] = []
    for event in [*(event for event in events if event["task"] == task), None]:
        if together and (event is None or event["event"] != "gate" or event["cycle"] != together[0]["cycle"]):
            steps.append(_gates(together))
            together = []
        if event is None or event["event"] == "session":
            continue
        if event["event"] == "gate":
            together.append(event)
        elif event["event"] in DETAILS:
            duration = event.get("duration_seconds")
            steps.append({"kind": event["event"], "cycle": event["cycle"], "duration_seconds": duration,
                          "at": event.get("started_at") or _before(event["at"], duration),
                          **{key: event.get(key) for key in DETAILS[event["event"]]}})
    # In the same second, a task opens before its first session and the cycle ends last.
    rank = {"task_start": 0, "task_end": 2, "cycle_end": 3}
    return sorted(steps, key=lambda step: (step["cycle"], step["at"], rank.get(step["kind"], 1)))
