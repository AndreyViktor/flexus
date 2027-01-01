"""Where the time goes: parts of each attempt, the gate that holds each round, and the context of each role."""
from __future__ import annotations

from collections import defaultdict
import math
from statistics import median

from panel.records import middle
from panel.timeline import interval, seconds
from runner.records.telemetry import ROUND

# A round of the project runs every gate. The confirmation of the RED runs one or a few.
FULL_ROUND = 4
# Older rounds ran another set of gates, so only the latest ones say what to improve.
RECENT_ROUNDS = 20
PARTS = ("sessions", "gates_elapsed", "red", "runner")


def ran(event: dict) -> bool:
    """A reused or repeated result has no time of its own."""
    return (event["event"] == "gate" and not event.get("reused_from") and not event.get("same_as")
            and event["duration_seconds"] is not None)


def _p90(ordered: list[float]) -> float:
    return ordered[math.ceil(0.9 * len(ordered)) - 1]


def gates(events: list[dict]) -> list[dict]:
    """Duration and result of each gate that really ran, the slowest first."""
    own_runs = defaultdict(list)
    for event in filter(ran, events):
        own_runs[event["gate"]].append(event)
    found = []
    for name, own in own_runs.items():
        times = sorted(event["duration_seconds"] for event in own)
        found.append({"gate": name, "runs": len(own), "failed": sum(event["status"] != "PASS" for event in own),
                      "median": median(times), "p90": _p90(times)})
    return sorted(found, key=lambda gate: (-gate["median"], gate["gate"]))


def _alone(ran: list[dict]) -> dict[str, float]:
    """Seconds in which each gate of a round ran without any other."""
    spans = [(*map(seconds, interval(gate)), gate["gate"]) for gate in ran]
    found = dict.fromkeys((name for *_, name in spans), 0.0)
    moments = sorted({moment for start, end, _ in spans for moment in (start, end)})
    for start, end in zip(moments, moments[1:]):
        running = {name for first, last, name in spans if first <= start and last >= end}
        if len(running) == 1:
            found[running.pop()] += end - start
    return found


def rounds(events: list[dict]) -> dict:
    """Time of the latest full rounds and the gate that holds each one.

    Gates run together, so a faster gate only shortens the round by the time in which it runs alone. The gate with
    most of that time holds the round.
    """
    together, found = [], []
    for event in [*(event for event in events if event["event"] not in ROUND), None]:
        gate = event is not None and event["event"] == "gate"
        if gate and (not together or event["cycle"] == together[0]["cycle"]):
            together.append(event)
            continue
        timed = [item for item in together if ran(item)]
        if len(timed) >= FULL_ROUND:
            spans = [interval(item) for item in timed]
            alone = _alone(timed)
            slowest = max(alone, key=alone.get)
            found.append({"elapsed": max(seconds(end) for _, end in spans) - min(seconds(start) for start, _ in spans),
                          "gate": slowest, "alone": alone[slowest]})
        together = [event] if gate else []
    found = found[-RECENT_ROUNDS:]
    elapsed = sorted(item["elapsed"] for item in found)
    held = defaultdict(list)
    for item in found:
        held[item["gate"]].append(item["alone"])
    return {"rounds": len(found),
            "elapsed": {"median": median(elapsed), "p90": _p90(elapsed), "longest": elapsed[-1]} if elapsed else None,
            "held": sorted(({"gate": gate, "rounds": len(alone), "alone": median(alone)}
                            for gate, alone in held.items()), key=lambda item: -item["rounds"])}


def _roles(document: dict, rows: list[dict]) -> dict:
    """Context of each role, and which tools fill it, from the sessions that recorded them."""
    found = {}
    for role, group in document["groups"]["role"].items():
        own = [row for row in rows if row["role"] == role]
        found[role] = {"sessions": group["records"], "tools": group["tool_output"]["value"],
                       "repeated_reads": group["repeated_reads"]["value"],
                       "measured_sessions": group["repeated_reads"]["sessions"],
                       "unmeasured_reads": group["unmeasured_reads"]["value"],
                       **{key: middle(own, key) for key in ("initial_context_tokens", "max_context_tokens", "calls")}}
    return found


def performance(document: dict, events: list[dict], rows: list[dict]) -> dict:
    """The document, the events and the rows are the ones of the deliveries, without the experiment."""
    started = {}
    for event in events:
        if event["event"] == "task_start":
            started.setdefault((event["task"], event["task_attempt"]), event["at"])
    attempts = [{key: row[key] for key in ("task", "task_attempt", "total", *PARTS, "in_progress")}
                for row in document["time"] if row["total"] is not None]
    attempts.sort(key=lambda row: started.get((row["task"], row["task_attempt"]), ""), reverse=True)
    return {"attempts": attempts, "rounds": rounds(events), "gates": gates(events), "roles": _roles(document, rows)}
