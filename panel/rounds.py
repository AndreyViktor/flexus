"""A round of gates, gate by gate: the one still open and the ones already recorded, with what each gate usually takes.

Nothing is read here. The events are the ones of the Runner, oldest first.
"""
from __future__ import annotations

from collections import defaultdict
from statistics import median

from panel.performance import ran
from runner.records.opening import open_round

WAITING, RUNNING, PASSED, FAILED, BLOCKED, REUSED = "waiting", "running", "passed", "failed", "blocked", "reused"
# A record older than the starts of the gates does not say whether a gate is waiting or running.
UNKNOWN = "unknown"
STATES = {"PASS": PASSED, "FAIL": FAILED, "BLOCKED": BLOCKED}
# Older runs may be of another size of the suite.
RECENT = 10


def usual(events: list[dict]) -> dict[str, dict]:
    """Median of the latest approved runs of each gate. A failure may stop early, and a reused result did not run."""
    lasted = defaultdict(list)
    for event in filter(ran, events):
        if event["status"] == "PASS":
            lasted[event["gate"]].append(event["duration_seconds"])
    return {name: {"median": median(found[-RECENT:]), "of": len(found[-RECENT:])} for name, found in lasted.items()}


def opened(events: list[dict], known: dict[str, dict] | None = None) -> dict | None:
    """The round still running, as runner.records.opening tells it, with the situation of each of its gates."""
    found = open_round(events)
    if not found:
        return None
    start = max(index for index, event in enumerate(events) if event["event"] == "gates_open")
    reused = events[start].get("reused")
    commits = events[start].get("reused_from") or {}
    # A record older than the reused gates of the opening is also older than the start of each gate.
    recorded = reused is not None or any(event["event"] == "gate_start" for event in events[start:])

    def gate(name: str, state: str) -> dict:
        return {"gate": name, "state": state, "started_at": None, "seconds": None, "tests": None,
                "usual": (known or {}).get(name)}

    gates = [gate(name, WAITING if recorded else UNKNOWN) for name in events[start]["gates"]]

    def first(name: str, *states: str) -> dict | None:
        # The trusted and the proposed definition of a gate share its name: the oldest start ends first.
        return next((item for state in states for item in gates if (item["gate"], item["state"]) == (name, state)),
                    None)

    for event in events[start + 1:]:
        if event["event"] == "gate_start":
            if item := first(event["gate"], WAITING):
                item.update(state=RUNNING, started_at=event["at"])
        elif item := first(event["gate"], RUNNING, WAITING, UNKNOWN):
            item.update(state=STATES.get(event["status"], BLOCKED), seconds=event.get("duration_seconds"),
                        tests=event.get("tests"))
    gates += [{**gate(name, REUSED), "reused_from": commits.get(name)} for name in reused or ()]
    return {**found, "gates": gates}


def finished(events: list[dict]) -> list[dict]:
    """The gates of a recorded round, from its gate events, without those out of the stage.

    Only what was measured is kept, because every pass of every delivery goes to the page.
    """
    found = []
    for event in events:
        if event["status"] == "NOT_APPLICABLE":
            continue
        state = REUSED if event.get("reused_from") else STATES.get(event["status"], BLOCKED)
        item = {"gate": event["gate"], "state": state, "reused_from": event.get("reused_from")}
        if state != REUSED and not event.get("same_as"):
            item.update(started_at=event.get("started_at"), seconds=event.get("duration_seconds"))
        if state == FAILED:
            item["tests"] = event.get("tests")
        found.append({key: value for key, value in item.items() if value is not None})
    return found
