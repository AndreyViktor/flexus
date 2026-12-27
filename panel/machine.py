"""What the projects of the panel do at the same time, from the status of each one. Nothing is read here."""
from __future__ import annotations

from panel import live

# The stops that have a card of their own, with the diagram of their task.
CARDED = (live.LOST, "stopped", "waiting", "ready", "paused", "cancelled")
# What the page needs to draw the cards of another project.
SHOWN = ("cycles", "checks", "attention", "executions", "commands", "typical")


def cards(status: dict) -> int:
    """Open executions of a project: cycles that run, initial checks and stops."""
    cycles = sum(cycle["state"] in (live.RUNNING, live.UNKNOWN) for cycle in status["cycles"])
    known = {(cycle["cycle"], cycle["task"]) for cycle in status["cycles"]}
    stops = sum(item.get("trial") is False and item["kind"] in CARDED and (item["cycle"], item["task"]) in known
                for item in status["attention"])
    return cycles + len(status["checks"]) + stops


def machine(projects: list[tuple[str, str, dict]], current: str) -> dict:
    """Who uses and who waits for the turn of the gates and the integration, and the cards of the other projects.

    Projects has the id, the name and the status of each one. With at most one open execution there is nothing to sum up.
    """
    total = sum(cards(status) for *_, status in projects)
    gates, integration, others = {"using": [], "waiting": []}, [], []
    if total <= 1:
        return {"total": total, "gates": gates, "integration": integration, "others": others}
    for identifier, name, status in projects:
        def who(task: str | None, since: str) -> dict:
            return {"project": identifier, "name": name, "task": task, "since": since}

        turn = {"project": identifier, "name": name, "using": [], "waiting": []}
        for cycle in status["cycles"]:
            if cycle["state"] not in (live.RUNNING, live.UNKNOWN):
                continue
            wait = cycle["wait"] or {}
            if cycle["round"]:
                gates["using"].append(who(cycle["task"], cycle["round"]["opened_at"]))
            if wait.get("kind") == "gates":
                gates["waiting"].append(who(cycle["task"], wait["since"]))
            if wait.get("kind") == "integration" and wait["reason"] == "turn":
                turn["waiting"].append(who(cycle["task"], wait["since"]))
            elif cycle["integrating"]:
                turn["using"].append(who(cycle["task"], cycle["integrating"]))
        for check in status["checks"]:
            if check["state"] != live.RUNNING:
                continue
            if check["waiting_since"]:
                gates["waiting"].append(who(None, check["waiting_since"]))
            elif check["pending"]:
                gates["using"].append(who(None, check["started_at"]))
        if turn["using"] or turn["waiting"]:
            integration.append(turn)
        if identifier != current and cards(status):
            others.append({"project": identifier, "name": name, "status": {key: status[key] for key in SHOWN}})
    return {"total": total, "gates": gates, "integration": integration, "others": others}
