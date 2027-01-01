"""What each cycle does now, how long it usually takes and what asks for a person."""
from __future__ import annotations

from collections import defaultdict
import datetime
import os
from pathlib import Path
import sys
from typing import Callable

from panel import rounds
from panel.records import EXPERIMENT, total, usual
from runner import executions
from runner.cycle import cycle as cycling
from runner.machine import state
from runner.records import moments, opening
from runner.records.moments import parse_moment
from runner.records.status import IDLE_MINUTES
from runner.records.telemetry import FAILED, FINISHED, ROUND

RECENT = 12
# A step is slow only well beyond the longest one in the records, and never before the idle time of the status.
SLOW = 1.5
RUNNING, LOST, UNKNOWN = "running", "lost", "unknown"
SESSION, CHECKS, OPENING, WAITING = "session", "checks", "opening", "waiting"
# The events that begin a wait, which is open while one of them is the last event of its cycle.
WAITS = {"gates_waiting": "gates", "integration_waiting": "integration", "files_waiting": "files"}
# Two intervals of the scheduler. A resumption later than this did not come by itself.
LATE = 1800
# The end of a cycle only says that it stopped. These events, written before it, say that a person asked for it.
ASKED = {state.PAUSE: "paused", state.CANCEL: "cancelled"}
# Events that end the checks made after a session.
FOLLOWING = ("session", "task_end", "cycle_end")


def process_start(identity: str) -> float:
    """Moment when the process of a state.process_identity started: seconds on macOS, ticks since the boot on Linux."""
    first, second = identity.split(":")
    if sys.platform == "darwin":
        return float(first)
    boot = next(line for line in Path("/proc/stat").read_text().splitlines() if line.startswith("btime "))
    return int(boot.split()[1]) + int(second) / os.sysconf("SC_CLK_TCK")


def runner_active(cycle: str) -> bool | None:
    """Tell whether the process that named the cycle still runs. None when it cannot be verified."""
    stamp, _, pid = cycle.rpartition("-")
    try:
        identity = state.process_identity(int(pid))
        if identity is None:
            return False
        # A process that started after the cycle only reused its number. The boot time of Linux has whole seconds.
        # The name has the local time, and an hour repeats when the summer time ends: the later one counts.
        opened = datetime.datetime.strptime(stamp, "%Y%m%dT%H%M%S")
        return process_start(identity) <= max(opened.timestamp(), opened.replace(fold=1).timestamp()) + 2
    except (ValueError, OSError, StopIteration, state.StateError):
        return None


def standing(name: str, active: Callable[[str], bool | None] = runner_active) -> str:
    """State of a cycle whose end nobody wrote."""
    return {True: RUNNING, False: LOST, None: UNKNOWN}[active(name)]


def _seconds(start: str, end: str) -> float:
    return (parse_moment(end) - parse_moment(start)).total_seconds()


def _before(moment: str, seconds: float) -> str:
    return (parse_moment(moment) - datetime.timedelta(seconds=seconds)).strftime(moments.MOMENT)


def finish(row: dict) -> str | None:
    """End of a session. A partial record has none, and its duration says until when it worked."""
    if row["ended_at"] or not row["started_at"] or row["duration_seconds"] is None:
        return row["ended_at"]
    return _before(row["started_at"], -row["duration_seconds"])


def _ended(row: dict | None) -> bool:
    return bool(row and row["ended_at"] and not row["partial"])


def _continues(document: dict, at: str) -> bool:
    """Whether the recorded wait ends without a person."""
    if not (event := cycling.scheduled_event(document, at)):
        return False
    if event["event"] == cycling.RESUME:
        return _seconds(event["due"], at) <= LATE
    # Before its time, the scheduler says to wait also when no resumption is left for it.
    return event["event"] == cycling.WAIT and event["used"] < event["limit"]


def recorded(directory: Path, at: str | None = None) -> dict | None:
    """The execution as the Runner keeps it to continue later.

    Only this file says until when a wait lasts, what a person asked, which tasks the same cycle still opens and the
    agent of the roles that did not start.
    """
    execution = state.Execution(directory / state.DIRECTORY)
    if not (document := execution.load()):
        return None
    cycle, task, request = document["cycle"], document["task"], execution.requested()
    return {"task": task["id"], "attempt": task["attempt"], "state": document["state"], "cause": document["cause"],
            "alone": not request and _continues(document, at or moments.now()),
            "updated_at": document["updated_at"],
            "until": document.get("wait", {}).get("resumes_at"), "request": request["action"] if request else None,
            "queue": cycle["queue"] or [], "auto_resume": cycle.get("auto_resume"),
            "agents": {role: {key: agent[key] for key in ("model", "effort")}
                       for role, agent in task["agents"].items()}}


def opened_executions(common: Path, principal: dict | None, at: str) -> list[dict]:
    """Each recorded execution with its identity: the principal one and those in a worktree that did not end.

    One in a worktree that only holds its reservation has no state yet. An unreadable one does not hide the others.
    """
    found = [{**principal, "id": executions.PRINCIPAL}] if principal else []
    for record in executions.records(common):
        if record.closed:
            continue
        try:
            if not executions._open(record.directory):
                continue
            document = recorded(record.directory, at)
        except (state.StateError, OSError):
            continue
        reserved = {"task": record.task, "attempt": int(record.id.rsplit("-", 1)[1]), "state": None, "cause": None,
                    "updated_at": None, "until": None, "request": None, "alone": True, "queue": [],
                    "auto_resume": None, "agents": {}}
        found.append({**(document or reserved), "id": record.id})
    return found


def link(recent: list[dict], opened: list[dict]) -> None:
    """Say which cycle is the latest one of each recorded execution, by its task and attempt."""
    for cycle in recent:
        cycle["execution"] = None
    for item in opened:
        for cycle in recent:
            if (cycle["task"] == item["task"] and cycle["purpose"] != EXPERIMENT
                    and cycle["task_attempt"] in (item["attempt"], None)):
                cycle["execution"] = item["id"]
                # The wait for the provider ends the cycle, and only the record says that it goes on.
                if item["state"] in state.WAITING.values() and cycle["ended_at"]:
                    cycle["wait"] = {"kind": item["cause"], "since": item["updated_at"], "until": item["until"]}
                break


def _started_by(active: Callable[[str], bool | None]) -> Callable[[dict], bool | None]:
    return lambda start: active(start["cycle"])


def description(events: list[dict], members: list[dict], now: str, active: Callable[[str], bool | None],
                 known: dict | None = None) -> dict:
    """An opening as runner.records.opening describes it, with the moment from which its box counts the time.

    It also has the round that runs, gate by gate, and the gates already recorded.
    """
    found = opening.describe(members, events, now, _started_by(active))
    running = found["state"] in (RUNNING, UNKNOWN)
    return {**found, "since": _before(found["ended_at"] or now, found["seconds"]),
            "round": rounds.opened(members, (known or {}).get("gates")) if running else None,
            "results": rounds.finished([event for event in members if event["event"] == "gate"])}


def checks(events: list[dict], now: str, active: Callable[[str], bool | None] = runner_active,
           known: dict | None = None) -> list[dict]:
    """The openings that run now and those that stopped, while nothing came after them.

    What comes after one is a later cycle of the principal checkout, of its execution or of the task that it expected.
    """
    opened = opening.openings(events)
    cycles, owners, tasks = set(), {}, defaultdict(set)
    for event in events:
        if event["event"] not in ("cycle_start", "task_start") or event.get("purpose") == EXPERIMENT:
            continue
        cycles.add(event["cycle"])
        if event["event"] == "cycle_start":
            owners[event["cycle"]] = event["execution"]
        else:
            tasks[event["cycle"]].add(event["task"])

    def superseded(name: str, described: dict) -> bool:
        return any(other > name and (owners.get(other, executions.PRINCIPAL)
                                     in (executions.PRINCIPAL, described["execution"])
                                     or described["next"] in tasks[other]) for other in cycles)

    found = []
    for name in sorted(opened.keys() & opening.without_task(events), reverse=True):
        described = description(events, opened[name], now, active, known)
        stopped = described["state"] in (opening.STOPPED, opening.LOST)
        if described["state"] in (RUNNING, UNKNOWN) or (stopped and not superseded(name, described)):
            found.append(described)
    return found


def current_check(found: list[dict], execution: dict | None) -> bool:
    """Whether one of these openings is what the execution of the main checkout does now, and not its record."""
    return bool(execution) and any(item["execution"] == executions.PRINCIPAL and item["purpose"] != EXPERIMENT
                                   and item["started_at"] >= execution["updated_at"] for item in found)


def open_execution(execution: dict | None) -> dict | None:
    """The recorded execution, when the Runner can still continue it."""
    return execution if execution and execution["state"] not in state.ENDED else None


def worktrees(common: Path, tasks: set[str]) -> set[tuple[str, int]]:
    """Task and attempt of the executions of these tasks that run or ran in a worktree."""
    found = set()
    for record in executions.records(common):
        if record.task not in tasks:
            continue
        try:
            document = state.Execution(record.directory / state.DIRECTORY).load()
        except state.StateError:
            continue
        if document:
            found.add((record.task, document["task"]["attempt"]))
    return found


def usual_times(events: list[dict], rows: list[dict]) -> dict:
    """Usual time of a session by role, model and effort, and of the checks that follow the session of each role.

    The Runner writes the results of the gates only when the round ends, so the time from the end of a session to the
    next step is the only measure that the panel can compare with a round still open.
    """
    lasted, checked = defaultdict(list), defaultdict(list)
    for row in rows:
        if _ended(row) and row["duration_seconds"] is not None:
            lasted[(row["role"], row["model"], row["effort"])].append(row["duration_seconds"])
    by_number = {(row["cycle"], row["task"], row["number"]): row for row in rows}
    current: dict[str, dict | None] = {}
    for event in events:
        cycle, open_row = event["cycle"], current.get(event["cycle"])
        if event["event"] in FOLLOWING:
            # Nothing is checked after a session that failed.
            if _ended(open_row) and open_row["result"] != FAILED:
                checked[open_row["role"]].append(max(0.0, _seconds(open_row["ended_at"], event["at"])))
            current[cycle] = (by_number.get((cycle, event["task"], event["session"]))
                              if event["event"] == "session" else None)
    return {"session": {key: found for key, values in lasted.items() if (found := usual(values))},
            "checks": {role: found for role, values in checked.items() if (found := usual(values))}}


def _waiting(since: list[dict]) -> dict | None:
    """The wait that the last event of a task began."""
    last = since[-1]
    if not (kind := WAITS.get(last["event"])):
        return None
    return {"kind": kind, "since": last["at"],
            **{key: last[key] for key in ("reason", "holders", "files") if key in last}}


def _integrating(since: list[dict]) -> str | None:
    """Since when a task holds the turn of the integrations."""
    found = next((event for event in reversed(since) if event["event"] in ("integration_open", "integration")), None)
    return found["at"] if found and found["event"] == "integration_open" else None


def _phase(members: list[dict], sessions: list[dict], known: dict, checking: dict | None) -> dict:
    """What an open cycle does now, from the last task that it started.

    The record of a session only ends after its gates, so a round still open says that the model already answered.
    """
    if checking:
        role = next((event["role"] for event in reversed(members) if event["event"] == "session"), None)
        return {"kind": CHECKS, "role": role, "session": None, "since": checking["opened_at"],
                "usual": known["checks"].get(role)}
    last = next((event for event in reversed(members) if event["event"] in ("session", "task_end", "task_start")),
                members[-1])
    phase = {"kind": OPENING, "role": None, "session": None, "since": last["at"], "usual": None}
    if last["event"] != "session":
        return phase
    row = next((row for row in sessions if row["number"] == last["session"]), None)
    if _ended(row):
        return {**phase, "kind": CHECKS, "role": row["role"], "since": row["ended_at"],
                "usual": known["checks"].get(row["role"])}
    # The harness may report a result and go on, so only the end of the record closes the session.
    return {**phase, "kind": SESSION, "role": last["role"], "session": last["session"],
            "usual": known["session"].get((row["role"], row["model"], row["effort"])) if row else None}


def _delivery(by_cycle: dict[str, list[dict]], name: str, start: dict) -> dict[str, list[dict]]:
    """Events of the task in each cycle of its attempt, until this one and oldest first.

    The Runner opens another cycle each time that a task continues, after a wait or a stop, and keeps its attempt.
    """
    def same(event: dict) -> bool:
        return (event["event"] == "task_start" and event["task"] == start["task"]
                and event.get("purpose") != EXPERIMENT and event.get("task_attempt") == start["task_attempt"])

    found = {}
    if start.get("purpose") != EXPERIMENT and start.get("task_attempt") is not None:
        for cycle in sorted(cycle for cycle in by_cycle if cycle < name):
            if (first := next(filter(same, by_cycle[cycle]), None)) is not None:
                members = by_cycle[cycle]
                found[cycle] = [event for event in members[members.index(first):] if event["task"] == start["task"]]
    members = by_cycle[name]
    return {**found, name: members[members.index(start):]}


def _worked(stretches: dict[str, list[dict]], rows: list[dict]) -> float:
    """Seconds of work in the earlier cycles, until the last event or the end of the last session, as in the report."""
    last = {cycle: next(event["at"] for event in reversed(stretch) if event["event"] not in ROUND)
            for cycle, stretch in stretches.items()}
    return sum(_seconds(stretch[0]["at"], max([last[cycle], *filter(None, (
        finish(row) for row in rows if row["cycle"] == cycle))])) for cycle, stretch in stretches.items())


def by_cycles(events: list[dict]) -> dict[str, list[dict]]:
    found = defaultdict(list)
    for event in events:
        found[event["cycle"]].append(event)
    return found


def entry(by_cycle: dict, rows: list[dict], name: str, task: str | None, active: Callable[[str], bool | None],
           written: dict, known: dict) -> dict:
    """The delivery of a task as one cycle left it, since the first cycle that worked on it.

    Events has the ones of the delivery, for who draws its steps.
    """
    # The order of the file is the order of the facts: events of the same second stay as written.
    members = by_cycle[name]
    starts = [index for index, event in enumerate(members) if event["event"] == "task_start" and event["task"] == task]
    start = members[starts[-1]] if starts else None
    # A cycle may go on to other tasks: what follows is not of this one.
    following = next((index for index, event in enumerate(members)
                      if starts and index > starts[-1] and event["event"] == "task_start" and event["task"] != task),
                     None)
    stretch = members[:following]
    delivery = _delivery({**by_cycle, name: stretch}, name, start) if start else {name: stretch}
    since = delivery[name]
    history = [event for part in delivery.values() for event in part]
    end = next((event for event in reversed(stretch)
                if event["event"] == ("task_end" if following else "cycle_end")), None)
    if following:
        end = {"at": (end or stretch[-1])["at"], "result": FINISHED, "cause": None}
    whole = [row for row in rows if row["cycle"] == name]
    own = [row for row in whole if row["task"] == task]
    past = [cycle for cycle in delivery if cycle != name]
    earlier = [row for cycle in past for row in rows if (row["cycle"], row["task"]) == (cycle, task)]
    worked = _worked({cycle: delivery[cycle] for cycle in past}, earlier)
    asked = next((ASKED[event["event"]] for event in reversed(since) if event["event"] in ASKED), None)
    gates = {event["gate"]: event["status"] for event in history
             if event["event"] == "gate" and event["status"] != "NOT_APPLICABLE"}
    now_in = (asked or end["result"]) if end else standing(name, active)
    # Only a cycle that may still run has a round open.
    alive = now_in in (RUNNING, UNKNOWN)
    checking = rounds.opened(since, known.get("gates")) if alive else None
    wait = _waiting(since) if alive and not end else None
    phase = None if end else _phase(since, own, known, checking)
    if wait:
        # A wait has no usual time, so it is never a slow step.
        role = next((event["role"] for event in reversed(since) if event["event"] == "session"), None)
        phase = {"kind": WAITING, "role": role, "session": None, "since": wait["since"], "usual": None, "wait": wait}
    return {
        "cycle": name, "task": task, "purpose": start.get("purpose") if start else None,
        "workflow": start.get("workflow") if start else None,
        "state": now_in,
        "cause": end["cause"] if end else None, "started_at": members[0]["at"],
        "ended_at": end["at"] if end else None,
        # The time of the delivery leaves out what passed between its cycles.
        "cycles": list(delivery), "waited": _seconds(history[0]["at"], since[0]["at"]) - worked,
        "counted_from": _before(since[0]["at"], worked),
        # The consumption of an open session is written between events.
        "last_activity": max(members[-1]["at"], written.get(name, "")),
        "gates": [{"gate": gate, "status": gates[gate]} for gate in sorted(gates)],
        "round": checking, "wait": wait, "integrating": _integrating(since) if alive and not end else None,
        "task_attempt": start.get("task_attempt") if start else None,
        "corrections": sum(event["event"] == "correction" for event in history),
        "recoveries": sum(event["event"] == "recovery" for event in history),
        "sessions": [*earlier, *own], "phase": phase,
        # A cycle may hold more than one task.
        "whole": {"tasks": list(dict.fromkeys(event["task"] for event in members if event["event"] == "task_start"))
                  or [task], "sessions": len(whole), "cost": total(whole, "cost")},
        "events": history}


def opened_with(events: list[dict], entry: dict, now: str,
                active: Callable[[str], bool | None] = runner_active, known: dict | None = None) -> dict | None:
    """The opening of the delivery, when its task is the first one of a cycle that recorded it."""
    opened = opening.openings(events)
    for name in entry["cycles"]:
        first = next((event for event in events if event["cycle"] == name and event["event"] == "task_start"), None)
        if name in opened and first and first["task"] == entry["task"]:
            return description(events, opened[name], now, active, known)
    return None


def cycles(events: list[dict], rows: list[dict], active: Callable[[str], bool | None] = runner_active,
           written: dict[str, str] | None = None, known: dict | None = None,
           keep: set[tuple[str, int]] = frozenset()) -> list[dict]:
    """The latest cycles, newest first, each with the delivery of its last task since the first cycle that worked on it.

    Written has the last change of the consumption of each cycle. Keep has the task and attempt of the executions whose
    latest cycle stays, however old.
    """
    known = known or {"session": {}, "checks": {}}
    by_cycle = by_cycles(events)
    # A pause or a cancellation without a cycle has its own file and opens nothing.
    opened = sorted({event["cycle"] for event in events if event["event"] in ("task_start", "session")}, reverse=True)
    # The section of the experiment lists its executions. Here only the latest one may need attention.
    trials = {event["cycle"] for event in events if event.get("purpose") == EXPERIMENT} - set(opened[:1])
    found = []
    missing = set(keep)
    for index, name in enumerate(name for name in opened if name not in trials):
        start = next((event for event in reversed(by_cycle[name]) if event["event"] == "task_start"), None)
        task = start and start["task"]
        pair = (task, start and start.get("task_attempt"))
        if index >= RECENT and pair not in missing:
            continue
        missing.discard(pair)
        found.append(entry(by_cycle, rows, name, task, active, written or {}, known))
    return found


def deliveries(events: list[dict], rows: list[dict], skip: set[str],
               active: Callable[[str], bool | None] = runner_active) -> list[dict]:
    """The latest delivery of each task, newest first and in the form of cycles, without the experiment.

    A task in the middle of a cycle has its own. Skip has the tasks that the page already shows.
    """
    by_cycle = by_cycles(events)
    starts = [event for event in events if event["event"] == "task_start" and event.get("purpose") != EXPERIMENT]
    latest: dict[str, str] = {}
    for event in sorted(starts, key=lambda event: event["cycle"], reverse=True):
        if event["task"] not in skip:
            latest.setdefault(event["task"], event["cycle"])
    return [entry(by_cycle, rows, name, task, active, {}, {"session": {}, "checks": {}})
            for task, name in list(latest.items())[:RECENT]]


def _of_cycle(cycle: dict, at: str) -> dict | None:
    """The alert of an open cycle: no answer from the model, or well beyond any other time in the records."""
    phase = cycle["phase"]
    elapsed = _seconds(phase["since"], at)
    quiet = _seconds(max(phase["since"], cycle["last_activity"]), at)
    common = {"level": "warning", "task": cycle["task"], "cycle": cycle["cycle"], "phase": phase["kind"],
              "role": phase["role"]}
    if phase["kind"] == SESSION and quiet > IDLE_MINUTES * 60:
        return {**common, "kind": "idle", "seconds": quiet}
    if phase["usual"] and elapsed > max(IDLE_MINUTES * 60, SLOW * phase["usual"]["longest"]):
        return {**common, "kind": "slow", "seconds": elapsed, "longest": phase["usual"]["longest"]}
    return None


def _stop(found: dict, recent: list[dict], at: str, execution: dict | None) -> dict | None:
    """The alert of the recorded execution when no process continues it. Only a failure is urgent."""
    # A reservation without state has not started its task: the card of its initial check says what happens to it.
    if not execution or execution["state"] is None:
        return None
    task, name, until = execution["task"], execution["state"], execution["until"]
    identity = execution.get("id", executions.PRINCIPAL)
    latest = next((cycle for cycle in recent if cycle.get("execution") == identity), None)
    if not latest and identity == executions.PRINCIPAL:
        latest = next((cycle for cycle in recent if cycle["task"] == task and cycle["purpose"] != EXPERIMENT), None)
    alert = {"level": "warning", "task": task, "cycle": latest and latest["cycle"], "cause": execution["cause"],
             "execution": identity, "alone": False,
             "until": until, "auto_resume": execution["auto_resume"], "trial": False}
    if name == RUNNING:
        return {**alert, "kind": LOST, "level": "critical"} if latest and latest["state"] == LOST else None
    if name == ASKED[state.CANCEL]:
        # The Runner opens nothing until a person puts the task back.
        return {**alert, "kind": name} if task in found["blocking"] else None
    # A person may have concluded the task after the stop.
    if name in state.ENDED or any(item["id"] == task and item["state"] == "DONE" for item in found["tasks"]):
        return None
    if name in state.WAITING.values():
        return {**alert, "kind": "ready" if until and until <= at else "waiting",
                "alone": execution.get("alone", False)}
    if name == ASKED[state.PAUSE]:
        return {**alert, "kind": name}
    return {**alert, "kind": "stopped", "level": "critical" if name == "stopped" else "warning"}


def _trial(recent: list[dict]) -> dict | None:
    """The alert of an execution of the experiment, whose state is in its own clone."""
    if not recent or recent[0]["purpose"] != EXPERIMENT or recent[0]["state"] in (RUNNING, UNKNOWN, FINISHED):
        return None
    cycle, lost = recent[0], recent[0]["state"] == LOST
    return {"kind": LOST if lost else "stopped", "level": "critical" if lost else "warning", "task": cycle["task"],
            "cycle": cycle["cycle"], "cause": cycle["cause"], "until": None, "auto_resume": None, "trial": True}


def attention(found: dict, recent: list[dict], at: str, opened: list[dict] = (),
              pending: bool = True) -> list[dict]:
    """What a person should look at: the most urgent first and, then, what does not go on by itself.

    Opened has the recorded executions. Pending tells whether the experiment has executions left.
    """
    items = [*(_stop(found, recent, at, execution) for execution in opened), _trial(recent) if pending else None]
    items = [item for item in items if item]
    items += [{**alert, "execution": cycle.get("execution"), "alone": True}
              for cycle in recent if cycle["state"] == RUNNING and (alert := _of_cycle(cycle, at))]
    # The alert of the execution already says what to do with its task.
    known = {item["task"] for item in items}
    known |= {cycle["task"] for cycle in recent if cycle["state"] in (RUNNING, UNKNOWN)}
    if blocking := [task for task in found["blocking"] if task not in known]:
        items.append({"kind": "blocked", "level": "critical", "task": blocking[0], "tasks": blocking})
    for task in found["tasks"]:
        kind = "acceptance" if task["state"] == "DONE" else "human"
        if task["awaits"]:
            # The first sentence says what to do. The rest stays one click away.
            text, _, more = (task["action"] or "").partition(". ")
            items.append({"kind": kind, "level": "warning", "task": task["id"], "missing": task["missing"],
                          "text": text + "." if more else text, "more": more})
    return sorted(items, key=lambda item: (item["level"] != "critical", item.get("alone", False)))
