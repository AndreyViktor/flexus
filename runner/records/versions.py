"""History of the formats of the cycle events and of the session records, compared by numeric version order.

Each event declares, in order, the version in which it appeared with its keys and then the keys added by each later
version. The session records declare the keys of their formats without version, cumulative, and then the keys added
by each version. To add a key, an event or a version, add the entry here, raise EVENT_VERSION or VERSION in
runner.records.telemetry and add the fixture of the new version in tests/runner/fixtures.
"""
from __future__ import annotations

import re

FORMAT = re.compile(r"(\d+)\.(\d+)\.(\d+)")


def order(version) -> tuple[int, int, int] | None:
    """Numeric order of an 'X.Y.Z' version, or None when it is malformed or not a string."""
    match = FORMAT.fullmatch(version) if isinstance(version, str) else None
    return tuple(int(part) for part in match.groups()) if match else None


# Keys of each event besides the common ones, by the version that added them. No event carries the output of a
# gate or an error message.
EVENT_HISTORY = {
    # A task opened or a recorded attempt was adopted, with the attempt that it follows and why that one ended.
    # comparable is false when a person authorized the package to offer earlier attempts.
    "task_start": {"0.3.0": ("purpose", "task_attempt", "previous_attempt", "previous_state", "reason",
                             "quality_failure"),
                   "0.6.0": ("comparable",),
                   # The recorded profile of the task, as in task.workflow of the state, or null without state.
                   "0.8.0": ("workflow",),
                   # Whether the cycle ran with the context package and its version, both null without state.
                   "0.18.0": ("context_builder", "context_version")},
    # A session opened. Its role, stage, number and attempt are the common keys.
    "session": {"0.1.0": ()},
    "gate": {"0.1.0": ("commit", "gate", "gate_stage", "scope", "required", "status", "duration_seconds", "excused",
                       "waiver_expires", "same_as"),
             "0.4.0": ("definition", "reused_from"),
             "0.5.0": ("started_at", "finished_at"),
             # The identifiers of the unittest cases that failed, masked, never other lines of the output.
             "0.16.0": ("tests",),
             # The first run exceeded the time limit, and the result is the one of the second.
             "0.17.0": ("repeated",)},
    "red": {"0.1.0": ("commit", "gate", "gate_stage", "status", "confirmed", "duration_seconds")},
    "recovery": {"0.1.0": ("cause", "used", "limit")},
    "correction": {"0.1.0": ("round", "findings", "review")},
    # One accepted review. Each count maps every value of a list of the handoff schema, never a free text.
    "review": {"0.2.0": ("round", "verdict", "criteria", "severity", "category", "origin", "basis", "previous"),
               # The version of the review, which says whether it followed the rule of severity of 0.4.0.
               "0.10.0": ("handoff_version",),
               # Refused actions that happened by other means and cannot be undone, told once: refusal and action.
               "0.20.0": ("irreversible",)},
    "interruption": {"0.1.0": ("cause",)},
    # acceptance_pending is true for DONE + ACEITE_PENDENTE.
    "task_end": {"0.1.0": ("result", "commit"), "0.7.0": ("acceptance_pending",)},
    # A wait for the provider began when the cycle stopped, and ended when a resumption adopted it.
    "wait": {"0.7.0": ("cause", "provider", "resumes_at", "count")},
    "wait_end": {"0.7.0": ("cause", "provider", "started_at", "duration_seconds")},
    # A recorded execution was adopted: the state, the cause and the time of its stop.
    "resume": {"0.7.0": ("previous_state", "cause", "stopped_at")},
    # A request of a person applied to the execution.
    "pause": {"0.7.0": ("previous_state",)},
    "cancel": {"0.7.0": ("previous_state", "reason")},
    # Configuration commits accepted by the resumption and the roles whose harness, model or effort changed.
    "configuration": {"0.7.0": ("commits", "roles")},
    "cycle_end": {"0.1.0": ("result", "code", "cause")},
    # A session opened with the agent of an escalation step: the configured agent, the one used, why and how many.
    "escalation": {"0.9.0": ("original", "used", "reason", "count")},
    # A round of gates waited for the turn of the machine. Only a round that waited records it.
    "gate_wait": {"0.11.0": ("gate_stage", "commit", "started_at", "duration_seconds")},
    # A round of gates opened, with the gates that will run. The result of each one is provisional until the round is
    # found to have left the project unchanged: only the gate event counts.
    "gates_open": {"0.12.0": ("gate_stage", "commit", "red", "gates"),
                   # The gates of the round that are not run again, whose result is only recorded at its end.
                   "0.16.0": ("reused",),
                   # The commit of the PASS that each of them reuses.
                   "0.19.0": ("reused_from",)},
    "gate_provisional": {"0.12.0": ("gate_stage", "commit", "gate", "status", "duration_seconds"),
                         "0.16.0": ("tests",)},
    # A new cycle began, before the gates of its initial commit and its first task: the execution, the process that
    # runs it, the selected tasks or null in the order of the backlog, the task expected first and the limit.
    "cycle_start": {"0.13.0": ("purpose", "execution", "runner", "queue", "next", "limit")},
    # A round of gates began to wait for the turn of the machine. gate_wait closes it with its duration.
    "gates_waiting": {"0.13.0": ("gate_stage", "commit")},
    # An execution of run --parallel waited after its plan for the executions that use the same files.
    "files_wait": {"0.14.0": ("holders", "files", "started_at", "duration_seconds")},
    # One attempt of an execution in a worktree to enter the source branch: entered, conflict or gates.
    "integration": {"0.14.0": ("result", "conflicts", "shared")},
    # The beginning of a wait of an execution in a worktree, which files_wait and integration only tell at its end.
    "files_waiting": {"0.15.0": ("holders", "files")},
    "integration_waiting": {"0.15.0": ("reason",)},
    # The execution took the turn of the integrations of its repository.
    "integration_open": {"0.15.0": ()},
    # A gate of the open round started. With a limit of gates at the same time, each one starts at its own moment.
    "gate_start": {"0.16.0": ("gate_stage", "commit", "gate")},
}

# Formats of the session record without version, each with the keys it added: from 5148094, effort from 4fd0d6c
# and the cause from 8c8ef0c.
RECORD_UNVERSIONED = (
    ("task", "role", "attempt", "harness", "model", "duration_seconds", "input_tokens", "cached_input_tokens",
     "output_tokens", "cost_usd", "denials", "result"),
    ("effort",),
    ("cause", "renews_at", "limit", "overage"),
)
RECORD_HISTORY = {
    "0.2.0": ("version", "cycle", "stage", "session", "session_id", "alias", "observed_model", "applied_effort",
              "started_at", "ended_at", "uncached_input_tokens", "cache_write_tokens", "cache_read_tokens",
              "cache_write_5m_tokens", "cache_write_1h_tokens", "models"),
    "0.3.0": ("calls", "initial_context_tokens", "max_context_tokens", "incremental_divergence", "partial"),
    "0.4.0": ("tool_output", "reads"),
    "0.5.0": ("responses", "estimated_cost"),
    "0.6.0": ("cost_difference",),
    "0.7.0": ("refusals",),
    "0.8.0": ("read_lines",),
}


def _split(history: dict, version: str) -> tuple[list, list]:
    """Keys added up to the version and after it."""
    position = order(version)
    until, after = [], []
    for added, keys in history.items():
        (until if order(added) <= position else after).extend(keys)
    return until, after


def event_keys(name, version, current: str) -> tuple[tuple, tuple] | None:
    """Keys that the event requires in the version and those added after it, or None when the event did not exist."""
    history = EVENT_HISTORY.get(name) if isinstance(name, str) else None
    position = order(version)
    if history is None or position is None or position > order(current) or position < order(next(iter(history))):
        return None
    until, after = _split(history, version)
    return tuple(until), tuple(after)


def event_versions() -> list[str]:
    """Every version declared by the event history, in order."""
    return sorted({version for history in EVENT_HISTORY.values() for version in history}, key=order)


def record_versions() -> list[str]:
    """Every version declared by the session record history, in order."""
    return sorted(RECORD_HISTORY, key=order)


def record_unversioned() -> tuple[set, ...]:
    """Keys of each format without version, cumulative."""
    formats, keys = [], set()
    for added in RECORD_UNVERSIONED:
        keys = keys | set(added)
        formats.append(keys)
    return tuple(formats)


def record_keys(version, current: str) -> set | None:
    """Keys of a session record of the version, or None when the version is unknown."""
    position = order(version)
    if position is None or position < order(record_versions()[0]) or position > order(current):
        return None
    return record_unversioned()[-1] | set(_split(RECORD_HISTORY, version)[0])
