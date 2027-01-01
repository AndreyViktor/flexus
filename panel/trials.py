"""How far the context experiment of a project is. Its decision belongs to its own report."""
from __future__ import annotations

# The Runner did not finish the execution, so the protocol repeats it.
INTERRUPTED = "waiting_"


def trials(protocol: dict | None, executions: list[dict]) -> dict | None:
    """The executions already made and the ones that the protocol asks for."""
    if not protocol and not executions:
        return None
    names = {*(protocol or {}).get("tasks", ()), *(item["task"] for item in executions)}
    valid = sum(not str(item.get("state")).startswith(INTERRUPTED) for item in executions)
    return {"done": valid, "of": max(len((protocol or {}).get("order", ())) * len(names), valid)}
