"""Time, gates, context and findings, from the report and the gate events."""
from __future__ import annotations

from collections import defaultdict
import math
from statistics import median


def gates(events: list[dict]) -> list[dict]:
    """Duration and result of each gate that really ran. A reused or repeated result has no time of its own."""
    ran = defaultdict(list)
    for event in events:
        if event["event"] == "gate" and not event.get("reused_from") and not event.get("same_as") \
                and event["duration_seconds"] is not None:
            ran[event["gate"]].append(event)
    rows = []
    for name, own in ran.items():
        times = sorted(event["duration_seconds"] for event in own)
        rows.append({"gate": name, "runs": len(own), "failed": sum(event["status"] != "PASS" for event in own),
                     "median": median(times), "p90": times[math.ceil(0.9 * len(times)) - 1]})
    return sorted(rows, key=lambda row: (-row["median"], row["gate"]))


def performance(document: dict, events: list[dict]) -> dict:
    """The document is the report of the deliveries, without the experiment."""
    times = [{key: row[key] for key in ("task", "task_attempt", "total", "sessions", "gates_elapsed", "red", "runner",
                                        "in_progress")} for row in document["time"] if row["total"] is not None]
    roles = {role: {"tool_output": group["tool_output"]["value"], "repeated_reads": group["repeated_reads"]["value"],
                    "sessions": group["records"]} for role, group in document["groups"]["role"].items()}
    lines = {task: found["per_thousand_lines"]["estimated_cost_usd"]
             if isinstance(found["per_thousand_lines"], dict) else None for task, found in document["tasks"].items()}
    return {"times": times, "gates": gates(events), "roles": roles, "findings": document["quality"]["findings"],
            "first_review": document["quality"]["first_review"], "cost_per_thousand_lines": lines}
