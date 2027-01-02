"""Read the steps of a runbook from the command line and tell what keeps them from being authorized."""
from __future__ import annotations

from dataclasses import replace
import re

from runner.cycle.backlog import BASELINE, Task, effective
from runner.machine.runbook import CYCLE, PROMOTE, WAIT

TASK = re.compile(r"T[0-9]{3}")


def parse_steps(tokens: list[str]) -> list[dict]:
    """Each token is cycle:T001,T002, promote or wait."""
    steps = []
    for number, token in enumerate(tokens, 1):
        kind, separator, listed = token.partition(":")
        tasks = [task for task in listed.split(",") if task]
        if kind not in (CYCLE, PROMOTE, WAIT) or separator and kind != CYCLE or not all(map(TASK.fullmatch, tasks)):
            raise RuntimeError(f"Passo {number}: use cycle:T001,T002, promote ou wait.")
        steps.append({"kind": kind, "tasks": tasks})
    return steps


def problems(steps: list[dict], tasks: list[Task], *, consumer: bool = False,
             started: int = 0) -> list[tuple[int, str]]:
    """Return (step number, reason) of each problem. Tasks are those of the backlog at HEAD.

    The first `started` steps already ran and only count for what comes after them.
    """
    backlog = effective(list(tasks))
    listed: dict[str, int] = {}
    found: list[tuple[int, str]] = []
    delivered = False
    for number, step in enumerate(steps, 1):
        if number > started:
            reason = _problem(step, backlog, listed, delivered, consumer)
            if reason:
                found.append((number, reason))
        if step["kind"] == CYCLE:
            delivered = True
            listed.update(dict.fromkeys(step["tasks"], number))
            # The following steps see these tasks as the runbook leaves them.
            backlog = [replace(task, state="DONE") if task.id in step["tasks"] else task for task in backlog]
        elif step["kind"] == PROMOTE:
            delivered = False
    return found


def _problem(step: dict, backlog: list[Task], listed: dict[str, int], delivered: bool, consumer: bool) -> str | None:
    if step["kind"] == PROMOTE:
        if consumer:
            return "a promoção só existe no próprio Flexus, e não em um consumidor"
        return None if delivered else "promoção sem ciclo antes dela, desde o início ou a promoção anterior"
    if step["kind"] == WAIT:
        return None
    if not step["tasks"]:
        return "ciclo sem tarefa"
    if repeated := [task for task in step["tasks"] if task in listed]:
        return f"{repeated[0]} repetida: já está no passo {listed[repeated[0]]}"
    try:
        BASELINE["validate_selection"](backlog, step["tasks"])
    except RuntimeError as error:
        return str(error).rstrip(".")
    return None
