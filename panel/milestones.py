"""Progress by the phases of the roadmap: how many of their tasks are done. It counts tasks, not effort."""
from __future__ import annotations

import re
from typing import Callable

from panel.board import _text
from runner.cycle.backlog import PENDING

# Groups of the bar, in the order of the page. Their sum is the total of the percentage, which leaves deferred tasks out.
GROUPS = ("done", "active", "person", "blocked", "todo")
# An ID alone or a range, as in "T013 a T022" and "T002–T003".
TASKS = re.compile(r"T(\d{3})(?:(?:\s+a\s+|\s*[–-]\s*)T(\d{3}))?")
SEPARATOR = re.compile(r":?-+:?")
OUTSIDE = "fora-dos-milestones"


def _cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def phases(roadmap: str) -> list[dict]:
    """The rows of every table with the columns Fase and Tarefas, in the order of the file. The rest is ignored."""
    found, header, keys = [], None, {OUTSIDE}
    for line in roadmap.splitlines():
        if not line.lstrip().startswith("|"):
            header = None
            continue
        cells = _cells(line)
        if header is None:
            header = cells
            continue
        if not {"Fase", "Tarefas"} <= set(header) or len(cells) != len(header):
            continue
        row = dict(zip(header, map(_text, cells)))
        phase = row["Fase"]
        if not phase or SEPARATOR.fullmatch(phase):
            continue
        slug = re.sub(r"[\W_]+", "-", phase.lower()).strip("-") or "fase"
        key, count = slug, 1
        while key in keys:
            count += 1
            key = f"{slug}-{count}"
        keys.add(key)
        # The number in front of a milestone is its order, not part of its name.
        title = re.sub(r"^\d+\s*·\s*", "", row.get("Marco", ""))
        numbers = {number for first, last in TASKS.findall(row["Tarefas"])
                   for number in range(int(first), int(last or first) + 1)}
        found.append({"key": key, "name": f"{phase} · {title}" if title else f"Fase {phase}",
                      "goal": row.get("Saída", ""), "ids": {f"T{number:03d}" for number in numbers}})
    return found


def describer(roadmap: str) -> Callable[[dict | None], dict | None]:
    """What the page says of a task beside its title: its sentence, milestones and dependencies."""
    found = phases(roadmap)

    def about(task: dict | None) -> dict | None:
        # A task out of the backlog has nothing to say.
        if not task or "summary" not in task:
            return None
        return {"summary": _sentence(task["summary"]), "dependencies": task["dependencies"],
                "milestones": [phase["name"] for phase in found if task["id"] in phase["ids"]]}

    return about


def _group(task: dict) -> str:
    if task["state"] == "DONE":
        return "done"
    if task["state"] == "DEFERRED":
        return "deferred"
    if task["state"] == "IN_PROGRESS":
        return "active"
    if task["human_wait"]:
        return "person"
    return "blocked" if task["state"] == "BLOCKED" else "todo"


def _sentence(summary: str) -> str:
    """The first sentence: it ends in a dot followed by a space and a capital letter."""
    for found in re.finditer(r"\.\s+(?=(\S))", summary):
        if found[1].isupper():
            return summary[:found.start() + 1]
    return summary


def _figures(tasks: list[dict]) -> dict:
    ids = {name: [task["id"] for task in tasks if _group(task) == name] for name in (*GROUPS, "deferred")}
    groups = {name: len(ids[name]) for name in GROUPS}
    counted = sum(groups.values())
    return {
        "tasks": len(tasks), "counted": counted, "groups": groups,
        # Rounded down, so that 100 only means that everything is done. Without a task to count, there is none.
        "percent": 100 * groups["done"] // counted if counted else None,
        "active": ids["active"], "person": ids["person"], "deferred": ids["deferred"],
        "acceptance": [task["id"] for task in tasks if _group(task) == "done" and task["acceptance"] == PENDING],
    }


def _entry(key: str, name: str, goal: str, tasks: list[dict]) -> dict:
    figures = _figures(tasks)
    return {**figures, "key": key, "name": name, "goal": goal,
            # What is finished and needs nobody stays out of the way.
            "hidden": key != OUTSIDE and figures["percent"] == 100 and not figures["acceptance"],
            "list": [{"id": task["id"], "title": task["title"], "summary": _sentence(task["summary"]),
                      "group": _group(task), "acceptance": task["acceptance"]} for task in tasks]}


def progress(tasks: list[dict], roadmap: str) -> dict:
    """Tasks are the ones of panel.board. The project counts each one once, in any number of milestones."""
    known = {task["id"]: task for task in tasks}
    milestones = [_entry(found["key"], found["name"], found["goal"],
                         [task for name, task in known.items() if name in found["ids"]])
                  for found in phases(roadmap)]
    listed = {item["id"] for milestone in milestones for item in milestone["list"]}
    outside = [task for name, task in known.items() if name not in listed]
    return {
        "total": _figures(list(known.values())),
        "milestones": milestones,
        "concluded": sum(milestone["percent"] == 100 for milestone in milestones),
        "outside": _entry(OUTSIDE, "Fora dos milestones", "", outside) if milestones and outside else None,
    }
