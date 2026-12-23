"""Backlog as the panel shows it: title, missing dependencies, next task and what asks for a person."""
from __future__ import annotations

import datetime
import re

from runner.backlog import ACCEPTED, PENDING, TASK_ROW, Task, parse_tasks
from runner.state import parse_moment
from runner.status import IDLE_MINUTES

LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
ACTION = re.compile(r"\[AGUARDA_HUMANO\]\s*(.+?)(?:\s*\[(?:Especificação|Evidências)\]|$)")


def _text(markdown: str) -> str:
    return LINK.sub(r"\1", markdown).replace("`", "").strip()


def _missing(task: Task, by_id: dict[str, Task]) -> list[str]:
    """Dependencies that still hold the task, by the rules of docs/WORKFLOW.md."""
    held = []
    for name in task.dependencies:
        found = by_id.get(name)
        done = found is not None and found.state == "DONE"
        if name in task.manual:
            done = done and found.acceptance == ACCEPTED
        elif name not in task.technical:
            done = done and found.acceptance != PENDING
        if not done:
            held.append(name)
    return held


def board(markdown: str) -> dict:
    tasks = parse_tasks(markdown)
    by_id = {task.id: task for task in tasks}
    cells = {match[1]: match[5].split("|") for match in TASK_ROW.finditer(markdown)}
    rows = []
    for task in tasks:
        text = cells[task.id]
        action = ACTION.search(text[1] if len(text) > 1 else text[0])
        rows.append({"id": task.id, "state": task.state, "acceptance": task.acceptance,
                     "title": _text(text[0]), "dependencies": list(task.dependencies),
                     "missing": _missing(task, by_id) if task.state != "DONE" else [], "human_wait": task.human_wait,
                     "trivial": task.trivial, "action": _text(action[1]) if action else None})
    # A TODO with a human wait is skipped by the automatic selection.
    ready = next((row["id"] for row in rows if row["state"] == "TODO" and not row["missing"] and not row["human_wait"]),
                 None)
    return {"tasks": rows, "next": ready}


def attention(found: dict, cycles: list[dict], at: str) -> list[dict]:
    """What a person should look at, most urgent first."""
    items = []
    for cycle in cycles:
        if cycle["state"] == "lost" and cycle is cycles[0]:
            items.append({"kind": "lost", "level": "critical", "task": cycle["task"], "cycle": cycle["cycle"]})
        elif cycle["state"] == "running":
            quiet = (parse_moment(at) - parse_moment(cycle["last_activity"])) / datetime.timedelta(minutes=1)
            if quiet > IDLE_MINUTES:
                items.append({"kind": "idle", "level": "warning", "task": cycle["task"], "cycle": cycle["cycle"],
                              "minutes": int(quiet)})
    if cycles and cycles[0]["state"] not in ("running", "unknown", "lost", "finished"):
        items.append({"kind": "stopped", "level": "critical", "task": cycles[0]["task"], "cycle": cycles[0]["cycle"],
                      "cause": cycles[0]["cause"]})
    for row in found["tasks"]:
        if row["state"] == "DONE" and row["acceptance"] == PENDING:
            items.append({"kind": "acceptance", "level": "warning", "task": row["id"], "action": row["action"]})
        elif row["state"] != "DONE" and row["human_wait"]:
            items.append({"kind": "human", "level": "warning", "task": row["id"], "action": row["action"]})
    return items
