"""Where the money goes: by task, model, type of token and repeated work. Every view has the same total."""
from __future__ import annotations

from collections import Counter
from statistics import median

from flexus_config.workflows import NAMES
from panel.records import FIRST, KINDS, MINIMUM, PASSES, STEPS, middle, total

# Finished deliveries compared with the same number before them.
RECENT = 10


def _by_role(rows: list[dict]) -> dict:
    found: dict[str, float] = {}
    for row in rows:
        if row["cost"] is not None:
            found[row["role"]] = found.get(row["role"], 0) + row["cost"]
    return found


def _groups(rows: list[dict], key) -> dict:
    found: dict = {}
    for row in rows:
        found.setdefault(key(row), []).append(row)
    return found


def _cache_share(rows: list[dict]) -> float | None:
    """Part of the input read from the cache, over the sessions that have both values."""
    known = [row for row in rows if row["cache_read_tokens"] is not None and row["input_tokens"]]
    return sum(row["cache_read_tokens"] for row in known) / sum(row["input_tokens"] for row in known) if known else None


def _again(rows: list[dict]) -> float | None:
    """Cost of the repeated work: zero without any, and null when none of its sessions has a cost."""
    repeated = [row for row in rows if row["pass"] != FIRST]
    return total(repeated, "cost") if repeated else 0


def measures(rows: list[dict], task_cost: float | None) -> dict:
    """What some sessions of a task took. Missing counts, for each value, the sessions that do not have it."""
    cost = total(rows, "cost")
    passes = _groups(rows, lambda row: row["pass"])
    absent = {name: sum(row[key] is None for row in rows) for name, key in
              (("cost", "cost"), ("seconds", "duration_seconds"), ("input_tokens", "input_tokens"),
               ("output_tokens", "output_tokens"), ("calls", "calls"), ("max_context_tokens", "max_context_tokens"))}
    absent["cache_share"] = sum(row["cache_read_tokens"] is None or not row["input_tokens"] for row in rows)
    return {"sessions": len(rows), "cost": cost, "share": cost / task_cost if cost is not None and task_cost else None,
            "seconds": total(rows, "duration_seconds"), "input_tokens": total(rows, "input_tokens"),
            "output_tokens": total(rows, "output_tokens"), "cache_share": _cache_share(rows),
            "calls": total(rows, "calls"),
            "max_context_tokens": max((row["max_context_tokens"] for row in rows
                                       if row["max_context_tokens"] is not None), default=None),
            "again": _again(rows),
            "passes": {name: {"sessions": len(passes[name]), "cost": total(passes[name], "cost")}
                       for name in PASSES if name != FIRST and name in passes},
            "missing": {name: count for name, count in absent.items() if count}}


def run(row: dict, review: dict) -> dict:
    """One session of a step. A review without its event says neither the verdict nor the findings."""
    return {**{key: row[key] for key in ("cycle", "number", "harness", "model", "effort", "pass", "result", "cause",
                                         "cost", "duration_seconds")},
            "verdict": review.get("verdict"), "findings": review.get("severity")}


def _comparable(tasks: dict, done: list[dict], workflows: dict) -> dict:
    """Cost of each step in the finished deliveries of each workflow, when all its sessions have a cost."""
    found: dict = {}
    for task in (item["id"] for item in done):
        for role, own in _groups(tasks.get(task, []), lambda row: row["role"]).items():
            if all(row["cost"] is not None for row in own):
                found.setdefault((workflows.get(task), role), {})[task] = total(own, "cost")
    return found


def usual_steps(rows: list[dict], done: list[dict], workflows: dict) -> dict:
    """Median cost and time of each role in the finished deliveries of each workflow, by (workflow, role)."""
    tasks = _groups(rows, lambda row: row["task"])
    found = {}
    for (workflow, role), spent in _comparable(tasks, done, workflows).items():
        if len(spent) < MINIMUM:
            continue
        lasted = [total([row for row in tasks[task] if row["role"] == role], "duration_seconds") for task in spent]
        known = [value for value in lasted if value is not None]
        found[(workflow, role)] = {"cost": median(spent.values()), "of": len(spent),
                                   "seconds": median(known) if known else None}
    return found


def _usual(step: dict, others: list[float], finished: bool) -> dict:
    """The step against the median of the same one in other deliveries. A step that may still grow has no change."""
    cost = median(others) if len(others) >= MINIMUM else None
    measured = finished and cost and "cost" not in step["missing"]
    return {"cost": cost, "of": len(others), "change": step["cost"] / cost - 1 if measured else None}


def _steps(task: str, own: list[dict], reviews: dict, comparable: dict | None, workflow: str | None,
           finished: bool) -> list[dict]:
    """Each role of the task, with its agents apart and its sessions."""
    spent = total(own, "cost")
    roles = _groups(own, lambda row: row["role"])
    found = []
    for role in (name for name in STEPS if name in roles):
        rows = roles[role]
        step = {"role": role, **measures(rows, spent)}
        agents = _groups(rows, lambda row: (row["harness"], row["model"], row["effort"]))
        step["agents"] = [{"harness": harness, "model": model, "effort": effort, **measures(used, spent)}
                          for (harness, model, effort), used in agents.items()]
        step["runs"] = [run(row, reviews.get((row["cycle"], task, row["number"]), {})) for row in rows]
        step["usual"] = None if comparable is None else _usual(
            step, [cost for name, cost in comparable.get((workflow, role), {}).items() if name != task], finished)
        found.append(step)
    return found


def _parts(rows: list[dict]) -> dict:
    """Cost by type of token, only of the sessions whose tokens and prices are known."""
    known = [row for row in rows if row["parts"]]
    return {"cost": total(known, "cost") or 0,
            "roles": {role: {kind: sum(row["parts"][kind] for row in own) for kind in KINDS}
                      for role, own in _groups(known, lambda row: row["role"]).items()}}


def usual_workflow(done: list[dict]) -> str | None:
    """The workflow of most deliveries with a cost. Of two with as many, the one of the latest delivery."""
    names = Counter(task["workflow"]["name"] for task in done if task["cost"] is not None)
    return names.most_common(1)[0][0] if names else None


def by_workflow(done: list[dict]) -> dict:
    """What a delivery of each workflow usually takes, for who chooses the one of a task."""
    found = {}
    for name in NAMES:
        own = [task for task in done if task["workflow"]["name"] == name and task["cost"] is not None]
        reviewed = [task for task in own if task["first_review_approved"] is not None]
        if own:
            found[name] = {"of": len(own), "cost": middle(own, "cost"), "seconds": middle(own, "seconds"),
                           "approved": sum(task["first_review_approved"] for task in reviewed),
                           "reviewed": len(reviewed), "corrections": sum(task["corrections"] or 0 for task in own)}
    return found


def typical(done: list[dict]) -> dict:
    """Median cost of the finished deliveries, given from the latest to the oldest.

    The cost of a period follows how many tasks ran in it. The median of a delivery does not, but it would follow
    which workflows ran: only the usual one counts.
    """
    name = usual_workflow(done)
    known = [task for task in done if task["cost"] is not None and task["workflow"]["name"] == name]
    of = lambda own: {"cost": middle(own, "cost"), "of": len(own)}
    before = known[RECENT:2 * RECENT]
    return {"workflow": name, "all": of(known), "recent": of(known[:RECENT]),
            "before": of(before) if len(before) == RECENT else None}


def costs(rows: list[dict], lines: dict, done: list[dict] = (), workflows: dict | None = None,
          events: list[dict] = ()) -> dict | None:
    """Rows are the sessions of one purpose. Lines has the cost per thousand lines that the report gives each task.

    Done has the finished deliveries, the latest first. Workflows has the one of each task, without which no step is
    compared with other deliveries. Events give the verdict and the findings of each review.
    """
    if not rows:
        return None
    tasks = _groups(rows, lambda row: row["task"])
    # The latest task to run comes first. The number of a task does not tell when it ran.
    order = sorted(tasks, key=lambda task: max(row["started_at"] or row["day"] for row in tasks[task]), reverse=True)
    reviews = {(event["cycle"], event["task"], event["session"]): event
               for event in events if event["event"] == "review"}
    comparable = None if workflows is None else _comparable(tasks, done, workflows)
    finished = {item["id"] for item in done} if comparable is not None else set()
    entries = [{"task": task, "roles": _by_role(tasks[task]), "sessions": len(tasks[task]),
                "cost": total(tasks[task], "cost"), "without_cost": sum(row["cost"] is None for row in tasks[task]),
                "again": _again(tasks[task]), "per_thousand_lines": lines.get(task),
                "steps": _steps(task, tasks[task], reviews, comparable, (workflows or {}).get(task), task in finished)}
               for task in order]
    models = _groups(rows, lambda row: (row["harness"], row["model"]))
    passes = _groups(rows, lambda row: row["pass"])
    return {"total": total(rows, "cost"), "sessions": len(rows),
            "without_cost": sum(row["cost"] is None for row in rows),
            "median_session": middle(rows, "cost"), "typical": typical(done), "workflows": by_workflow(done),
            "cache_share": _cache_share(rows),
            "tasks": entries, "parts": _parts(rows),
            "models": sorted(({"harness": harness, "model": model, "sessions": len(own), "cost": total(own, "cost"),
                               "median": middle(own, "cost")} for (harness, model), own in models.items()),
                             key=lambda item: -(item["cost"] or 0)),
            "passes": {name: {"sessions": len(passes[name]), "cost": total(passes[name], "cost") or 0}
                       for name in PASSES if name in passes}}
