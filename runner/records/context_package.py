"""What the records say about the context package of an execution."""
from __future__ import annotations

# Version of the package format built by runner.context.context.
VERSION = "0.2.0"


def facts(document: dict | None) -> dict:
    """What task_start records from the recorded state of the execution, when there is one.

    A task is not comparable when a person authorized the package to offer earlier attempts. Without a state, nothing
    tells whether the package was used.
    """
    if not document:
        return {"comparable": True, "context_builder": None, "context_version": None}
    cycle = document["cycle"]
    used = bool(cycle.get("context_builder"))
    return {"comparable": not cycle.get("previous_attempts"), "context_builder": used,
            "context_version": VERSION if used else None}
