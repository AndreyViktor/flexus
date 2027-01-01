"""One row for each session: the values of the report and what the panel derives from the raw record."""
from __future__ import annotations

from collections import defaultdict
import datetime
import math
from statistics import median

from providers.contract import INTERRUPTED, MODEL_ACCESS
from runner.delivery.roles import ROLES, SECOND_REVIEWER
from runner.records import prices
from runner.records.telemetry import ACCEPTED, CHANGES_REQUESTED, PROVIDER_WAITS

VALUES = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens", "uncached_input_tokens", "calls",
          "duration_seconds", "initial_context_tokens", "max_context_tokens")
PLAIN = ("cycle", "task", "role", "attempt", "task_attempt", "purpose", "model", "effort", "started_at", "ended_at",
         "partial")
RAW = ("harness", "alias", "result", "cause", "overage", "limit")
# Name of each type of token in the panel and its key in the record.
KINDS = {"write": "cache_write_tokens", "read": "cache_read_tokens", "output": "output_tokens",
         "input": "uncached_input_tokens"}
FIRST, CORRECTION, RECOVERY, RESUMED, RESTART = PASSES = ("first", "correction", "recovery", "resumed", "restart")
# A session that ends for one of these causes did nothing wrong, and the next one continues its work.
HARMLESS = (*PROVIDER_WAITS, INTERRUPTED, MODEL_ACCESS)
EXPERIMENT = "experiment"
# Every step that a workflow may have, in order. Only the most careful one asks for the second review.
STEPS = (*ROLES, SECOND_REVIEWER)
# Below this number of sessions, a usual time would describe one or two of them.
MINIMUM = 5


def usual(values: list[float]) -> dict | None:
    if len(values) < MINIMUM:
        return None
    ordered = sorted(values)
    return {"median": median(ordered), "p90": ordered[math.ceil(0.9 * len(ordered)) - 1], "longest": ordered[-1],
            "of": len(ordered)}


def day(row: dict) -> str:
    """Local day of the session. An old record without times has the day of its cycle, which is already local."""
    stamp = row["started_at"] or row["ended_at"]
    if not stamp:
        return f"{row['cycle'][:4]}-{row['cycle'][4:6]}-{row['cycle'][6:8]}"
    return datetime.datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone().date().isoformat()


def parts(record: dict, cost: float | None, table: dict) -> dict | None:
    """Split the cost of a session by type of token, in the proportion of the price table."""
    models = record.get("models")
    if cost is None or not isinstance(models, dict):
        return None
    found = {}
    for kind, key in KINDS.items():
        only = {model: {name: count if name == key else 0 for name, count in tokens.items()}
                for model, tokens in models.items()}
        found[kind] = prices.estimate({**record, "models": only, "responses": None}, table)["usd"]
    if None in found.values() or not sum(found.values()):
        return None
    return {kind: value * cost / sum(found.values()) for kind, value in found.items()}


def _identity(item: dict, value=lambda found: found) -> tuple:
    """What the report and the raw record both keep. Two equal ones have the same numbers."""
    return (*(item[key] for key in ("cycle", "task", "role", "attempt", "started_at", "ended_at")),
            *(value(item[key]) for key in ("duration_seconds", "input_tokens", "output_tokens", "cost_usd")))


def classify(rows: list[dict]) -> None:
    """Tell the first pass of each role from the repeated work, in the order in which the sessions were written.

    Executions of the experiment repeat a task on purpose, so each one starts again.
    """
    seen: dict[tuple, set] = defaultdict(set)
    previous: dict[tuple, dict] = {}
    for row in rows:
        scope = (row["task"], row["cycle"] if row["purpose"] == EXPERIMENT else None)
        before = previous.get(scope)
        if row["role"] not in {role for role, _ in seen[scope]}:
            row["pass"] = FIRST
        elif (row["role"], row["task_attempt"]) not in seen[scope]:
            row["pass"] = RESTART
        elif before["role"] == row["role"] and before["result"] not in (ACCEPTED, CHANGES_REQUESTED):
            row["pass"] = RESUMED if before["cause"] in HARMLESS else RECOVERY
        else:
            row["pass"] = CORRECTION
        seen[scope].add((row["role"], row["task_attempt"]))
        previous[scope] = row


def sessions(document: dict, records: list[dict], table: dict) -> list[dict]:
    """The sessions of the report, in the order of the records.

    The cost is the one of the harness or, without it, the estimated one. Without both it stays null.
    """
    raw = defaultdict(list)
    for index, record in enumerate(records):
        raw[_identity(record)].append((index, record))
    rows = []
    for session in document["sessions"]:
        index, record = raw[_identity(session, lambda found: found["value"])].pop(0)
        row = {**{key: session[key] for key in PLAIN}, **{key: session[key]["value"] for key in VALUES},
               **{key: record[key] for key in RAW}, "number": record["session"]}
        origin = next((key for key in ("cost_usd", "estimated_cost_usd") if session[key]["value"] is not None), None)
        row["cost"] = session[origin]["value"] if origin else None
        row["cost_origin"] = {"cost_usd": "harness", "estimated_cost_usd": "estimated"}.get(origin)
        row["parts"] = parts(record, row["cost"], table)
        row["day"] = day(row)
        row["files"] = session["files"]
        rows.append((index, row))
    ordered = [row for _, row in sorted(rows, key=lambda found: found[0])]
    classify(ordered)
    return ordered


def total(rows: list[dict], key: str) -> float | None:
    """Sum of what is known, or null when nothing is."""
    known = [row[key] for row in rows if row[key] is not None]
    return sum(known) if known else None


def middle(rows: list[dict], key: str) -> float | None:
    known = [row[key] for row in rows if row[key] is not None]
    return median(known) if known else None
