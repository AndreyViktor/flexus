"""Progress of the context experiment by task and order, and its decision, which is the one of its own report."""
from __future__ import annotations

from panel.records import total

# The Runner did not finish the execution, so the protocol repeats it.
INTERRUPTED = "waiting_"


def _run(execution: dict, events: list[dict], rows: list[dict]) -> dict:
    cycle = execution.get("cycle")
    own = [event for event in events if cycle and event["cycle"] == cycle]
    review = execution.get("review") or None
    known = [value for value in (total([row for row in rows if cycle and row["cycle"] == cycle], "cost"),
                                 ((review or {}).get("metrics") or {}).get("cost_usd")) if value is not None]
    return {"condition": execution.get("condition"), "state": execution.get("state"), "cause": execution.get("cause"),
            "cycle": cycle, "started_at": execution.get("started_at"), "ended_at": execution.get("ended_at"),
            "first_review": next((event["verdict"] for event in own if event["event"] == "review"), None),
            "corrections": sum(event["event"] == "correction" for event in own),
            "review": {"approved": review.get("approved"), "findings": review.get("findings")} if review else None,
            "cost": sum(known) if known else None}


def trials(protocol: dict | None, executions: list[dict], events: list[dict], rows: list[dict],
           running: str | None = None) -> dict | None:
    """Running is the task of an execution still open. Its record is only written at the end."""
    if not protocol and not executions:
        return None
    order = list((protocol or {}).get("order", ()))
    names = list(dict.fromkeys([*(protocol or {}).get("tasks", ()), *(item["task"] for item in executions)]))
    found, valid = [], 0
    for task in names:
        own = [_run(item, events, rows) for item in executions if item["task"] == task]
        runs = [run for run in own if not str(run["state"]).startswith(INTERRUPTED)]
        valid += len(runs)
        for place, condition in enumerate(order[len(runs):]):
            runs.append({"condition": condition, "state": "running" if place == 0 and task == running else "planned"})
        found.append({"task": task, "runs": runs, "interrupted": [run for run in own if run not in runs]})
    recorded = [run for item in found for run in (*item["runs"], *item["interrupted"]) if "cost" in run]
    reviews = [((item.get("review") or {}).get("metrics") or {}).get("cost_usd") or 0 for item in executions]
    return {"done": valid, "of": max(len(order) * len(names), valid), "order": order, "tasks": found,
            "cost": total(recorded, "cost"), "reviews_cost": sum(reviews)}


def decision(document: dict) -> dict:
    """What runner.experiment_report decided by the criterion of the protocol, without a second calculation."""
    found = document["criterion"]
    return {"decision": document["decision"], "reasons": found["reasons"],
            **{key: found[key] for key in ("reduction", "variation", "minimum_reduction", "quality")},
            "tasks": [{"task": task, **values} for task, values in found["tasks"].items()]}
