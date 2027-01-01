"""Backlog by the rules of the Runner: what comes next, what holds each task and what each delivery took."""
from __future__ import annotations

from dataclasses import replace
import posixpath
import re

from flexus_config import workflows
from panel.records import EXPERIMENT, total
from runner.cycle.backlog import BASELINE, MANUAL, PENDING, TASK_ROW, effective, parse_tasks

DIRECTORY = "docs"
LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
# Links of the row that lead to a document of the task.
DOCUMENTS = re.compile(r"\[(Especificação|Evidências|Aceite)\]\(([^)\s]+)\)")
# Marks for the Runner, which reach the panel as fields.
MARK = re.compile(r"\[[A-Z_]{4,}(?::\w+)?\]\s*")
ACTION = re.compile(r"\[AGUARDA_HUMANO\]\s*(.+?)(?:\s*\[(?:Especificação|Evidências|Aceite)\]|$)")


def _text(markdown: str) -> str:
    return LINK.sub(r"\1", markdown).replace("`", "").strip()


def _summary(markdown: str) -> str:
    """The row without the documents and the action, which have their own fields, and without the dots they leave."""
    return re.sub(r"\.(?:\s*\.)+", ".", _text(MARK.sub("", DOCUMENTS.sub("", ACTION.sub("", markdown)))))


def _stops(task) -> bool:
    """The Runner refuses to start another task while this one is open."""
    try:
        BASELINE["check_pending_tasks"]([task])
    except RuntimeError:
        return True
    return False


def _done(tasks: list[dict], rows: list[dict], quality: dict) -> list[dict]:
    """Finished tasks with what they took, the latest first. A task without sessions comes after the others."""
    own: dict[str, list[dict]] = {}
    for row in rows:
        if row["purpose"] != EXPERIMENT:
            own.setdefault(row["task"], []).append(row)
    found = []
    for task in reversed(tasks):
        if task["state"] != "DONE":
            continue
        mine = own.get(task["id"], [])
        result = quality.get(task["id"], {})
        found.append({"id": task["id"], "title": task["title"], "acceptance": task["acceptance"],
                      "workflow": task["workflow"], "cost": total(mine, "cost"),
                      "seconds": total(mine, "duration_seconds"), "sessions": len(mine),
                      "first_review_approved": result.get("first_review_approved"),
                      "corrections": result.get("corrections"),
                      "ended_at": max((row["ended_at"] for row in mine if row["ended_at"]), default=None)})
    return sorted(found, key=lambda task: task["ended_at"] or "", reverse=True)


def _workflow(task, ran: dict, marks: bool) -> dict:
    """The workflow that a cycle recorded or, before that, the one that the backlog asks for.

    Ignored tells that the runtime would run the task as an ordinary one.
    """
    asked = dict(zip(("name", "origin", "reason"), workflows.selected(task)))
    if task.state == "DONE" and task.id in ran:
        return {**ran[task.id], "ignored": False}
    return {**asked, "ignored": task.state != "DONE" and not marks and asked["origin"] == "declared"}


def board(markdown: str, rows: list[dict] = (), quality: dict | None = None, ran: dict | None = None,
          marks: bool = True, held: set[str] = frozenset()) -> dict:
    """Ran has the recorded workflow of the tasks. Marks tells whether the runtime reads the one of the backlog.

    Held has the tasks that an execution in a worktree keeps, which the backlog of this checkout may still show TODO.
    """
    tasks = parse_tasks(markdown)
    cells = {match[1]: match[5].split("|") for match in TASK_ROW.finditer(markdown)}
    states = {task.id: task.state for task in tasks}
    # The Runner renames a dependency that still needs a person, so it never counts as done.
    selectable = effective(tasks)
    found = []
    for task, seen in zip(tasks, selectable):
        text = cells[task.id]
        action = ACTION.search(text[1] if len(text) > 1 else text[0])
        missing = [name.removesuffix(f":{MANUAL}") for name in seen.dependencies if states.get(name) != "DONE"]
        found.append({"id": task.id, "state": task.state, "acceptance": task.acceptance,
                      "title": _text(MARK.sub("", text[0])), "corrects": list(task.corrects),
                      "summary": _summary(text[1]) if len(text) > 1 else "",
                      "dependencies": list(task.dependencies), "missing": [] if task.state == "DONE" else missing,
                      "human_wait": task.human_wait,
                      "workflow": _workflow(task, ran or {}, marks),
                      "awaits": task.human_wait if task.state != "DONE" else task.acceptance == PENDING,
                      "action": _text(action[1]) if action else None,
                      "links": {label: posixpath.normpath(posixpath.join(DIRECTORY, path))
                                for label, path in DOCUMENTS.findall("|".join(text))}})
    blocking = [task.id for task in tasks if _stops(task)]
    # With a task open, the next one is what can start as soon as it ends.
    ended = [replace(task, state="DONE") if task.id in blocking else task for task in selectable]
    ready = BASELINE["eligible_task"]([replace(task, state="DEFERRED") if task.id in held and task.state == "TODO"
                                       else task for task in ended])
    return {"tasks": found, "next": ready.id if ready else None, "blocking": blocking,
            "done": _done(found, rows, quality or {})}
