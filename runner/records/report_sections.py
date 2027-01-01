"""Parts of the baseline report that stand apart from the sessions: imported supervision, waits per task, profiles and
the additional verification.

Neither part changes the sessions, groups, tasks, time nor indicator of the report.
"""
from __future__ import annotations

from collections import defaultdict
import json

from providers.contract import TOKEN_CATEGORIES
from runner.records import prices, telemetry
from runner.records.moments import parse_moment

# Origin of each value: measured by the Runner, reported by the harness or estimated from the price table.
MEASURED, REPORTED, ESTIMATED, ABSENT = "measured", "harness", "estimated", "absent"


def _value(value, origin: str) -> dict:
    return {"value": value, "origin": origin if value is not None else ABSENT}


def _price(line: dict, table: dict) -> dict:
    """Price of one imported response, as prices.estimate prices a session with a single response."""
    tokens = {key: line[key] for key in TOKEN_CATEGORIES}
    return prices.estimate({"started_at": line["at"], "models": {line["model"]: tokens},
                            "cache_write_5m_tokens": line["cache_write_5m_tokens"],
                            "cache_write_1h_tokens": line["cache_write_1h_tokens"],
                            "responses": [[line["model"], *(tokens[key] for key in TOKEN_CATEGORIES)]]}, table)


def _sum(lines: list[dict], estimates: list[dict]) -> dict:
    priced = [estimate["usd"] for estimate in estimates if estimate["usd"] is not None]
    total = {"responses": len(lines), "priced_responses": len(priced),
             "estimated_cost_usd": _value(round(sum(priced), 6) if priced else None, ESTIMATED),
             "approximate": sorted({kind for estimate in estimates for kind in estimate["approximate"]})}
    for key in TOKEN_CATEGORIES:
        total[key] = _value(sum(line[key] for line in lines), REPORTED)
    return total


def supervision(lines: list[dict], table: dict) -> dict:
    """Responses, tokens and estimated cost by task and window (from, to), and a total by task."""
    ordered = sorted(lines, key=lambda line: json.dumps(line, sort_keys=True))
    estimates = [_price(line, table) for line in ordered]
    windows, tasks = defaultdict(list), defaultdict(list)
    for line, estimate in zip(ordered, estimates):
        windows[(line["task"], line["from"], line["to"])].append((line, estimate))
        tasks[line["task"]].append((line, estimate))

    def summed(pairs):
        return _sum([line for line, _ in pairs], [estimate for _, estimate in pairs])

    return {"windows": [{"task": task, "from": start, "to": end, **summed(pairs)}
                        for (task, start, end), pairs in sorted(windows.items())],
            "tasks": {task: summed(pairs) for task, pairs in sorted(tasks.items())}}


def profiles(events: list[dict]) -> list[dict]:
    """The recorded profile of each task_start that carries one, ordered by task, cycle and attempt."""
    rows = [{"task": event["task"], "cycle": event["cycle"], "task_attempt": event.get("task_attempt"),
             **event["workflow"]} for event in events if event["event"] == "task_start" and event.get("workflow")]
    return sorted(rows, key=lambda row: (row["task"] or "", row["cycle"] or "", row["task_attempt"] or 0,
                                         json.dumps(row, sort_keys=True)))


def escalations(events: list[dict]) -> list[dict]:
    """Each session opened with an escalated agent: original and used agent and reason, by task, cycle and session."""
    rows = [{"task": event["task"], "cycle": event["cycle"], "session": event.get("session"), "role": event.get("role"),
             "original": event["original"], "used": event["used"], "reason": event["reason"], "count": event["count"]}
            for event in events if event["event"] == "escalation"]
    return sorted(rows, key=lambda row: (row["task"] or "", row["cycle"] or "", row["session"] or 0))


def refusals(records: list[dict]) -> list[dict]:
    """Refusals resolved inside their session, by task, cycle and session. A denied session stopped the cycle."""
    rows = [{"task": record["task"], "cycle": record["cycle"], "session": record["session"], "role": record["role"],
             **{key: item[key] for key in ("tool", "by", "action", "paths")}}
            for record in records if record.get("result") not in (None, telemetry.DENIED)
            for item in record.get("refusals") or ()]
    return sorted(rows, key=lambda row: (row["task"] or "", row["cycle"] or "", row["session"] or 0))


def lifecycle(events: list[dict], sessions: list[dict]) -> dict:
    """Lifecycle events, interventions, wait time and session time of each task with sessions or events.

    The wait time sums wait_end.duration_seconds. A task without events has its counts and wait time absent.
    """
    by_task = defaultdict(list)
    for event in events:
        if event["task"]:
            by_task[event["task"]].append(event)
    result = {}
    for task in sorted(set(by_task) | {session["task"] for session in sessions if session["task"]}):
        own = by_task.get(task, [])
        durations = [session["duration_seconds"] for session in sessions
                     if session["task"] == task and session["duration_seconds"] is not None]
        session_seconds = _value(round(sum(durations), 3) if durations else None, MEASURED)
        if not own:
            result[task] = {"events": None, "interventions": None, "wait_seconds": _value(None, MEASURED),
                            "session_seconds": session_seconds}
            continue
        waits = [event["duration_seconds"] for event in own
                 if event["event"] == "wait_end" and event.get("duration_seconds") is not None]
        result[task] = {"events": {name: sum(event["event"] == name for event in own) for name in telemetry.LIFECYCLE},
                        "interventions": telemetry.interventions(own),
                        "wait_seconds": _value(round(sum(waits), 3), MEASURED),
                        "session_seconds": session_seconds}
    return result


# Waits that a serial run would not have, so they do not count as time of work.
CONTENTION = ("gate_wait", "files_wait")


def parallelism(events: list[dict], sessions: list[dict]) -> dict:
    """Groups of cycles that overlapped in time, the waits for files and the refused integrations.

    The time gained is an estimate: the intervals of the cycles without their waits, less the time the group took.
    """
    cycles = defaultdict(list)
    for event in events:
        cycles[event["cycle"]].append(event)
    spans = []
    for name, own in cycles.items():
        moments = [parse_moment(event["at"]) for event in own]
        waited = sum(event["duration_seconds"] for event in own if event["event"] in CONTENTION)
        spans.append((min(moments), max(moments), name, waited, {event["task"] for event in own if event["task"]}))
    grouped: list[dict] = []
    for start, end, name, waited, tasks in sorted(spans, key=lambda span: span[:3]):
        if not grouped or start >= grouped[-1]["end"]:
            grouped.append({"start": start, "end": end, "cycles": [], "tasks": set(), "serial": 0.0})
        group = grouped[-1]
        group["end"] = max(group["end"], end)
        group["cycles"].append(name)
        group["tasks"] |= tasks
        group["serial"] += (end - start).total_seconds() - waited
    groups = []
    for group in grouped:
        if len(group["cycles"]) < 2:
            continue
        elapsed = (group["end"] - group["start"]).total_seconds()
        costs = [session["estimated_cost_usd"] for session in sessions
                 if session["cycle"] in group["cycles"] and session["estimated_cost_usd"] is not None]
        groups.append({"cycles": group["cycles"], "tasks": sorted(group["tasks"]),
                       "elapsed_seconds": _value(round(elapsed, 3), MEASURED),
                       "serial_seconds": _value(round(group["serial"], 3), ESTIMATED),
                       "gained_seconds": _value(round(group["serial"] - elapsed, 3), ESTIMATED),
                       "estimated_cost_usd": _value(round(sum(costs), 6) if costs else None, ESTIMATED)})

    def listed(name: str, keys: tuple[str, ...], keep) -> list[dict]:
        rows = [{"task": event["task"], "cycle": event["cycle"], **{key: event[key] for key in keys}}
                for event in events if event["event"] == name and keep(event)]
        return sorted(rows, key=lambda row: json.dumps(row, sort_keys=True))

    return {"groups": groups,
            "files_waits": listed("files_wait", ("holders", "files", "duration_seconds"), lambda event: True),
            "refused_integrations": listed("integration", ("result", "conflicts"),
                                           lambda event: event["result"] != "entered")}


# The role whose sessions are the additional verification of a profile with a second review.
SECOND_REVIEWER = "second_reviewer"


def additional_verification(sessions: list[dict]) -> dict:
    """Sessions, reported cost and estimated cost of the second review of each task that had one."""
    by_task = defaultdict(list)
    for session in sessions:
        if session["role"] == SECOND_REVIEWER:
            by_task[session["task"]].append(session)

    def summed(members: list[dict], key: str, origin: str) -> dict:
        known = [session[key] for session in members if session[key] is not None]
        return _value(round(sum(known), 6) if known else None, origin)

    return {task: {"sessions": len(members), "cost_usd": summed(members, "cost_usd", REPORTED),
                   "estimated_cost_usd": summed(members, "estimated_cost_usd", ESTIMATED)}
            for task, members in sorted(by_task.items(), key=lambda item: item[0] or "")}
