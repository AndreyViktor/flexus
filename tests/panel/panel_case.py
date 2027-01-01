"""Events, sessions and repositories shared by the panel suites."""
from __future__ import annotations

from pathlib import Path
import subprocess
import sys
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from flexus_config import workflows as declared  # noqa: E402
from panel.records import RAW, VALUES  # noqa: E402
from runner import executions, report  # noqa: E402
from runner.machine import state  # noqa: E402
from runner.records import moments, telemetry  # noqa: E402

CYCLE = "20261222T232930-14700"
PLANNER, TESTER, DEVELOPER, REVIEWER = ROLES = ["technical_planner", "tester", "developer", "reviewer"]
SECOND = "second_reviewer"


def at(minute, second=0):
    return f"2026-12-23T{2 + minute // 60:02d}:{minute % 60:02d}:{second:02d}Z"


def event(name, minute=0, second=0, **extra):
    return {"event": name, "at": at(minute, second), "cycle": CYCLE, "task": "T001", "role": None, "session": None,
            **extra}


def gate(name, start, end, status="PASS", **extra):
    """A gate that ran between two minutes. The Runner writes every result when the round ends."""
    return event("gate", extra.pop("written", end), gate=name, status=status, duration_seconds=60.0 * (end - start),
                 started_at=at(start), finished_at=at(end), tests=extra.pop("tests", []), **extra)


def row(role=DEVELOPER, minute=0, seconds=60.0, **extra):
    """One session as panel.records.sessions gives it."""
    return {**dict.fromkeys((*VALUES, *RAW)), "cycle": CYCLE, "task": "T001", "role": role, "attempt": 1,
            "task_attempt": 1, "purpose": "implementation", "model": "claude-opus-5-5", "effort": "low", "number": 1,
            "started_at": at(minute), "ended_at": at(minute + int(seconds // 60), int(seconds % 60)), "partial": False,
            "duration_seconds": seconds, "cost": 1.0, "cost_origin": "harness", "parts": None, "day": "2026-12-22",
            "result": "accepted", "pass": "first", "harness": "claude-code", **extra}


def record(number=1, role=DEVELOPER, **extra):
    """One raw record of the current version."""
    tokens = {"uncached_input_tokens": 10, "cache_write_tokens": 1000, "cache_read_tokens": 100000, "output_tokens": 2000}
    return {**dict.fromkeys(telemetry.KEYS), "cycle": CYCLE, "task": "T001", "session": number, "role": role,
            "harness": "claude-code", "model": "claude-opus-5-5", "effort": "high", "started_at": at(number),
            "ended_at": at(number + 1), "duration_seconds": 60.0, "cost_usd": 1.5, "result": "accepted",
            "models": {"claude-opus-5-5": tokens}, **tokens, "input_tokens": 101010, **extra}


def inputs(records=(), events=()):
    return {"records": list(records), "events": list(events), "tasks": {}, "corrections": {}, "supervision": [],
            "prices": report.prices.load_table(), "paths": report.load_paths(), "commits": []}


def recorded_events():
    """The versioned event fixtures of the Runner."""
    paths = sorted((ROOT / "tests/runner/fixtures/events").glob("*.ndjson"))
    return [item for path in paths for item in telemetry.load_events(path)]


def repository(directory, name="projeto"):
    project = Path(directory).resolve() / name
    project.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(project)], check=True)
    subprocess.run(["git", "-C", str(project), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                    "-c", "commit.gpgsign=false", "commit", "-q", "--allow-empty", "-m", "inicio"], check=True)
    return project


BASE = "0" * 40


def critical(reason="mexe em registros gravados"):
    """The most careful workflow, as the Runner records it in the state and in the events."""
    name = declared.CRITICAL
    return declared.record(name, declared.defaults()[name], "declared", reason)


def runner_cycle(project, error=None, request=None, name=CYCLE, minute=0, queue=("T002",), closed=True, workflow=None,
                 task="T001", record=None, then=None, automatic=(5, 2)):
    """A cycle of a task with a session of the developer, written by the classes of the Runner themselves.

    An open cycle never writes its end. Error is what ends the cycle and request is what a person asked before it.
    Record is the execution in a worktree that runs it, then writes more events and automatic has the limit and the
    used automatic resumptions.
    """
    common = project / ".git"
    agents = {role: {"harness": "claude-code", "model": "claude-opus-5-5", "effort": "high"}
              for role in (workflow["roles"] if workflow else ROLES)}
    facts = {"project": str(project), "branch": "main", "base": BASE, "runtime": BASE, "harness": "claude-code",
             "authorizations": {"recoveries": 1, "logs": False, "overage": False}}
    if automatic:
        facts["auto_resume"] = dict(zip(("limit", "used"), automatic))
    records = telemetry.Telemetry(common / telemetry.DIRECTORY)
    records.name = name
    execution = state.Execution((record.directory if record else common) / state.DIRECTORY, facts, agents,
                                settled=records.request,
                                claims=record and executions.Claims(common, record.id))
    with mock.patch.object(moments, "now", lambda: at(minute)):
        execution.begin(task, BASE, DEVELOPER, selection=[task, *queue], queue=list(queue), limit=1 + len(queue),
                        started=1, corrections=2, workflow=workflow)
        records.begin(task, execution.document)
        execution.open(DEVELOPER, BASE, 1, 1)
        records.session(DEVELOPER, 3, 1, 1)
        if request:
            execution.request(request, "scope" if request == state.CANCEL else None)
        if then:
            then(records)
        if not closed:
            records._events.close()
            return
        try:
            with records, execution:
                if error:
                    raise error
        except (Exception, KeyboardInterrupt) as found:
            if found is not error:
                raise


def runner_request(project, action, name, minute=0):
    """A pause or a cancellation applied by the command, when no cycle runs."""
    common = project / ".git"
    records = telemetry.Telemetry(common / telemetry.DIRECTORY)
    records.name = name
    with mock.patch.object(moments, "now", lambda: at(minute)), records:
        state.Execution(common / state.DIRECTORY, settled=records.request).apply(action, "scope")
