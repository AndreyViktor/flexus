"""Baseline report of consumption, context, cost, delivery size and quality, built only from local records.

The same input gives the same bytes. The report reads the session records and events of .git/flexus-runs, the backlog,
the price table, the path table and the local Git. It uses no network, model nor transcript, and writes nothing.
"""
from __future__ import annotations

import argparse
import datetime
from collections import defaultdict
import json
from pathlib import Path
import re
import subprocess
import sys

from flexus_config import workflows
from flexus_config.configuration import resolve_config
from runner import ledger
from runner.cycle import backlog
from runner.delivery.findings import BACKLOGGED
from runner.records import calibration, opening, prices, report_sections, rereads, telemetry, versions
from runner.records.report_sections import ABSENT, ESTIMATED, MEASURED, REPORTED, _value

PATHS = Path(__file__).resolve().parents[1] / "defaults/paths-0.1.0.json"
PATH_CATEGORIES = ("product", "tests", "documentation")
UNCLASSIFIED = "unclassified"
# Smallest number of tasks behind a percentage, and of product and test lines behind a cost per thousand lines.
MINIMUM_TASKS = 5
MINIMUM_LINES = 20
INSUFFICIENT = "amostra insuficiente"
TOKENS = ("input_tokens", "cached_input_tokens", "output_tokens", "uncached_input_tokens", "cache_write_tokens",
          "cache_read_tokens")
ORIGINS = {**dict.fromkeys(TOKENS, REPORTED), "calls": REPORTED, "initial_context_tokens": REPORTED,
           "max_context_tokens": REPORTED, "cost_usd": REPORTED, "duration_seconds": MEASURED,
           "estimated_cost_usd": ESTIMATED, "recoveries": MEASURED, "tool_output_chars": MEASURED,
           "repeated_reads": MEASURED, "unmeasured_reads": MEASURED}
# Values summed in a group. The context fields keep the first and the largest instead.
SUMMED = (*TOKENS, "calls", "duration_seconds", "cost_usd", "estimated_cost_usd", "recoveries", "repeated_reads",
          "unmeasured_reads")
DIMENSIONS = ("task", "role", "task_attempt", "model", "effort", "configuration", "purpose", "comparable", "review_rule")
# Dimensions that also compare quality, size and rework.
COMPARED = ("model", "effort", "configuration", "review_rule")
FIELDS = ("cycle", "task", "role", "attempt", "task_attempt", "purpose", "model", "effort", "started_at", "ended_at",
          *TOKENS, "calls", "initial_context_tokens", "max_context_tokens", "duration_seconds", "cost_usd", "partial")
NOTICES = ("Tarefas diferentes não provam causa: compare configurações com cautela.",
           "Linhas medem o tamanho aproximado da entrega, não a dificuldade nem a qualidade.",
           "Corte da regra de severidade: desde o handoff 0.4.0 só achado high devolve a tarefa. Não compare aprovação, "
           "correções nem custo entre as regras (review_rule).")
# Handoff version that began the rule of severity, and the findings that it sends to docs/FINDINGS.md.
SEVERITY_RULE = "0.4.0"
# Row of the indicator for the DONE tasks that correct a defect found after another task was DONE.
LATER_DEFECT = "defeito posterior"
# Current title tipo(Txxx): and old title "Txxx Descrição".
TITLE = re.compile(r"^(?:\w+\((T\d{3})\)|(T\d{3}) )")


def load_paths(path: Path = PATHS) -> dict:
    table = json.loads(Path(path).read_text(encoding="utf-8"))
    for rule in table["rules"]:
        if rule.get("category") not in PATH_CATEGORIES:
            raise ValueError(f"Categoria desconhecida na tabela de caminhos {path}: {rule.get('category')!r}.")
    return table


def classify(path: str, table: dict) -> str:
    for rule in table["rules"]:
        if (rule.get("root_markdown") and "/" not in path and path.endswith(".md")) or (
                "prefix" in rule and path.startswith(rule["prefix"])):
            return rule["category"]
    return UNCLASSIFIED


def _git(project: Path, *arguments: str) -> str:
    return subprocess.run(["git", "-C", str(project), *arguments], check=True, capture_output=True,
                          text=True).stdout


def _canonical(value) -> str:
    return json.dumps(value, sort_keys=True)


def commits(project: Path) -> list[dict]:
    """Commits whose title has a task ID in the scope, with the numstat of each path.

    Renames are detected, so a pure rename counts no line and a renamed path is classified by its new name.
    """
    try:
        log = _git(project, "log", "-M", "--format=%x01%H%x02%s", "--numstat", "-z")
    except subprocess.CalledProcessError:
        return []
    result = []
    for chunk in log.split("\x01")[1:]:
        tokens = chunk.split("\0")
        commit, _, subject = tokens[0].partition("\x02")
        files, rest = [], iter(tokens[1:])
        for token in rest:
            token = token.lstrip("\n")
            if not token:
                continue
            added, removed, path = token.split("\t", 2)
            if not path:
                next(rest)
                path = next(rest)
            files.append([added, removed, path])
        result.append({"hash": commit, "subject": subject, "files": files})
    return [commit for commit in result if TITLE.match(commit.get("subject", ""))]


def collect(project: Path) -> dict:
    """Read every input of the report. Nothing is written."""
    project = Path(project).resolve()
    runs = telemetry.runs_directory(project)
    records, events = [], []
    if runs.is_dir():
        for path in sorted(runs.glob("*.jsonl")):
            if path.name == telemetry.EVENTS:
                continue
            cycle = path.stem
            records += [{**record, "cycle": record["cycle"] or cycle} for record in telemetry.load(path)]
        for path in sorted(runs.glob("*." + telemetry.CYCLE_EVENTS)):
            events += telemetry.load_events(path)
    tasks_file = project / "docs/TASKS.md"
    tasks = backlog.parse_tasks(tasks_file.read_text(encoding="utf-8")) if tasks_file.is_file() else []
    return {"records": records, "events": events, "tasks": {task.id: [task.state, task.acceptance] for task in tasks},
            "corrections": {task.id: list(task.corrects) for task in tasks if task.corrects},
            "supervision": ledger.load_supervision(runs / ledger.SUPERVISION),
            "prices": prices.load_table(), "paths": load_paths(), "commits": commits(project),
            "profiles": {task.id: workflows.selected(task)[0] for task in tasks},
            "workflows": _workflows(resolve_config(project)["workflows"])}


def _workflows(profiles: dict) -> dict:
    """Only the roles and the alias and effort of each agent, the part of the profiles that calibration reads."""
    return {name: {"roles": list(profile["roles"]),
                   "agents": {role: {"model": agent["model"], "effort": agent.get("effort")}
                              for role, agent in profile["agents"].items()}}
            for name, profile in profiles.items()}


def _ratio(part: int, total: int, count: int):
    return INSUFFICIENT if count < MINIMUM_TASKS or not total else round(100 * part / total, 1)


def _seconds(stamp: str) -> float:
    return datetime.datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()


def _starts(records: list[dict], events: list[dict]) -> dict:
    """The task_start of the attempt of each session, by (cycle, task, session).

    The session event that follows a task_start decides. Without it, the last task_start of the cycle at or before the
    start of the session, or else the first one. Events are already ordered by cycle and time.
    """
    current, opened, found = {}, defaultdict(list), {}
    for event in events:
        key = (event["cycle"], event["task"])
        if event["event"] == "task_start":
            current[key] = event
            opened[key].append(event)
        elif event["event"] == "session" and key in current:
            found[(*key, event["session"])] = current[key]
    for record in records:
        key = (record["cycle"], record["task"], record["session"])
        candidates = opened.get(key[:2])
        if key in found or not candidates:
            continue
        stamp = record.get("started_at")
        before = [start for start in candidates if stamp and _seconds(start["at"]) <= _seconds(stamp)]
        found[key] = before[-1] if before else candidates[0]
    return found


def _end(session: dict) -> float | None:
    """End of a session line: ended_at or, in a partial line, started_at + duration_seconds."""
    if session.get("ended_at"):
        return _seconds(session["ended_at"])
    if session.get("started_at") and session.get("duration_seconds") is not None:
        return _seconds(session["started_at"]) + session["duration_seconds"]
    return None


def _sessions(records: list[dict], events: list[dict], table: dict, starts: dict) -> list[dict]:
    recovered = defaultdict(int)
    for event in events:
        if event["event"] == "recovery":
            recovered[(event["cycle"], event["task"], event["session"])] += 1
    found = [starts.get((record["cycle"], record["task"], record["session"])) for record in records]
    # The experiment repeats a task on purpose, so each of its cycles is compared only with itself.
    reads = rereads.count(records, [(record["task"], record["cycle"] if (start or {}).get("purpose") == "experiment"
                                     else None) for record, start in zip(records, found)])
    sessions = []
    for record, start, read in zip(records, found, reads):
        estimate = record["estimated_cost"] or prices.estimate(record, table)
        tool = record["tool_output"]
        session = {key: record.get(key) for key in FIELDS if key in record}
        session.update(session=record["session"],
                       configuration="/".join(_key(record.get(key)) for key in ("role", "model", "effort")),
                       task_attempt=start and start["task_attempt"], purpose=start and start["purpose"],
                       alias=record.get("alias"),
                       configured=_configured(record),
                       workflow=((start or {}).get("workflow") or {}).get("name"),
                       comparable=start.get("comparable") if start else None,
                       estimated_cost_usd=estimate["usd"], prices=estimate["prices"],
                       approximate=estimate["approximate"],
                       cost_difference=prices.difference(record.get("cost_usd"), estimate["usd"]),
                       recoveries=recovered[(record["cycle"], record["task"], record["session"])] if start else None,
                       **read,
                       tool_output=None if tool is None else {name: tool[name].get("chars") for name in sorted(tool)})
        sessions.append(session)
    return sessions


def _shown(session: dict) -> dict:
    shown = {key: session[key] for key in ("cycle", "task", "role", "attempt", "task_attempt", "purpose", "comparable",
                                           "review_rule", "model", "effort", "started_at", "ended_at", "partial", "prices",
                                           "approximate", "cost_difference")}
    for key in (*SUMMED, "initial_context_tokens", "max_context_tokens"):
        shown[key] = _value(session[key], ORIGINS.get(key, MEASURED))
    shown.update(tool_output=_value(session["tool_output"], MEASURED), files=session["files"])
    return shown


def _total(sessions: list[dict]) -> dict:
    total = {"records": len(sessions), "partial_tokens": sum(bool(session["partial"]) for session in sessions),
             "missing": {key: sum(session.get(key) is None for session in sessions) for key in FIELDS}}
    for key in SUMMED:
        values = [session[key] for session in sessions if session[key] is not None]
        total[key] = {**_value(round(sum(values), 6) if values else None, ORIGINS[key]),
                      "sessions": len(values), "of": len(sessions)}
    for key, pick in (("initial_context_tokens", lambda values: values[0]), ("max_context_tokens", max)):
        values = [session[key] for session in sessions if session[key] is not None]
        total[key] = _value(pick(values) if values else None, REPORTED)
    tools = defaultdict(int)
    for session in sessions:
        for name, chars in (session["tool_output"] or {}).items():
            tools[name] += chars or 0
    total["tool_output"] = _value(dict(sorted(tools.items())) if any(s["tool_output"] is not None for s in sessions)
                                  else None, MEASURED)
    return total


def _time(events: list[dict], sessions: list[dict], starts: dict) -> list[dict]:
    """Time of each task attempt by part, from the events and the times of the sessions of each cycle.

    The events of each cycle and task split at each task_start. A stretch without task_end runs to its last event or
    to the end of the last session line of its attempt, whichever comes later.
    """
    cycles = {event["cycle"] for event in events}
    result = defaultdict(lambda: {"total": 0.0, "sessions": 0.0, "gates": defaultdict(float), "red": 0.0,
                                  "intervals": [], "ended": False})
    for cycle in sorted(cycles):
        own = [event for event in events if event["cycle"] == cycle]
        for task in sorted({event["task"] for event in own if event["task"]}):
            stretches = []
            for event in (event for event in own if event["task"] == task):
                if event["event"] == "task_start":
                    stretches.append([event])
                elif stretches:
                    stretches[-1].append(event)
            for stretch in stretches:
                start = stretch[0]
                mine = [session for session in sessions if session["cycle"] == cycle and session["task"] == task
                        and starts.get((cycle, task, session["session"])) is start]
                part = result[(task, start["task_attempt"])]
                end = next((event for event in stretch if event["event"] == "task_end"), None)
                if end is not None:
                    finish = _seconds(end["at"])
                    part["ended"] = True
                else:
                    finish = max([_seconds(stretch[-1]["at"]),
                                  *(e for e in map(_end, mine) if e is not None)])
                part["total"] += finish - _seconds(start["at"])
                part["sessions"] += sum(session["duration_seconds"] or 0 for session in mine)
                for event in stretch:
                    if event["event"] == "gate":
                        part["gates"][event["gate"]] += event["duration_seconds"] or 0
                        if event["duration_seconds"]:
                            end_at = _seconds(event.get("finished_at") or event["at"])
                            begin = (_seconds(event["started_at"]) if event.get("started_at")
                                     else end_at - event["duration_seconds"])
                            part["intervals"].append((begin, end_at))
                    elif event["event"] == "red":
                        part["red"] += event["duration_seconds"] or 0
    rows = []
    for (task, attempt), part in sorted(result.items(), key=lambda item: (item[0][0], item[0][1] or 0)):
        gates = {gate: round(seconds, 3) for gate, seconds in sorted(part["gates"].items())}
        # Gates that run at the same time count once: the union of their intervals.
        elapsed, reach = 0.0, None
        for begin, end_at in sorted(part["intervals"]):
            if reach is None or begin > reach:
                elapsed, reach = elapsed + end_at - begin, end_at
            elif end_at > reach:
                elapsed, reach = elapsed + end_at - reach, end_at
        rest = part["total"] - part["sessions"] - elapsed - part["red"]
        rows.append({"task": task, "task_attempt": attempt, "origin": MEASURED, "total": round(part["total"], 3),
                     "sessions": round(part["sessions"], 3), "gates": gates, "gates_elapsed": round(elapsed, 3),
                     "red": round(part["red"], 3), "runner": round(rest, 3), "in_progress": not part["ended"]})
    timed = {(row["task"]) for row in rows}
    for task in sorted({session["task"] for session in sessions} - timed):
        rows.append({"task": task, "task_attempt": None, "origin": ABSENT, "total": None, "sessions": None,
                     "gates": None, "gates_elapsed": None, "red": None, "runner": None,
                     "in_progress": None})
    return rows


def _rule(review: dict) -> str | None:
    """The rule of a review event, or None for the rule before SEVERITY_RULE."""
    version = review.get("handoff_version")
    return SEVERITY_RULE if version and versions.order(version) >= versions.order(SEVERITY_RULE) else None


def _backlogged(reviews: list[dict]) -> int:
    """Medium and low findings of the last review of each role, when it approved under the rule of severity."""
    last = {review.get("role"): review for review in reviews}
    return sum((review.get("severity") or {}).get(value, 0) for review in last.values()
               if review["verdict"] == "approved" and _rule(review) for value in BACKLOGGED)


def _quality(events: list[dict], sessions: list[dict], tasks: list[str]) -> dict:
    per_task = {}
    restarts, seen = defaultdict(int), set()
    for event in events:
        if event["event"] == "task_start" and event["previous_attempt"] is not None:
            key = (event["task"], event["task_attempt"])
            if key not in seen:
                seen.add(key)
                restarts[event["reason"] or ABSENT] += 1
    findings = {"origin": defaultdict(int), "category": defaultdict(int)}
    for task in tasks:
        reviews = sorted((event for event in events if event["event"] == "review" and event["task"] == task),
                         key=lambda event: (event["at"], event["round"] or 0))
        rounds = len({(event["cycle"], event["round"]) for event in events
                      if event["event"] == "correction" and event["task"] == task})
        reviewers = sum(session["role"] in ("reviewer", report_sections.SECOND_REVIEWER) for session in sessions
                        if session["task"] == task)
        for event in reviews:
            for name in findings:
                for value, count in (event.get(name) or {}).items():
                    findings[name][value] += count
        per_task[task] = {"first_review_approved": reviews[0]["verdict"] == "approved" if reviews else None,
                          "corrections": rounds, "unclassified_reviews": max(reviewers - len(reviews), 0),
                          "backlog_findings": _backlogged(reviews),
                          # The first review is the one that the first_review_approved measures.
                          "review_rule": _rule(reviews[0]) if reviews else None}
    return {"tasks": per_task, "restarts": dict(sorted(restarts.items())),
            "findings": {name: dict(sorted(counts.items())) for name, counts in findings.items()}}


def _approval(quality: dict, tasks: list[str]) -> dict:
    known = [quality["tasks"][task]["first_review_approved"] for task in tasks
             if quality["tasks"][task]["first_review_approved"] is not None]
    return {"tasks": len(known), "approved": sum(known), "percent": _ratio(sum(known), len(known), len(known))}


def _size(commits: list[dict], table: dict) -> dict:
    sizes = {}
    for commit in commits:
        match = TITLE.match(commit["subject"])
        task = match.group(1) or match.group(2)
        size = sizes.setdefault(task, {"commits": [], "binary": 0, **{
            category: {"added": 0, "removed": 0} for category in (*PATH_CATEGORIES, UNCLASSIFIED)}})
        size["commits"].append(commit["hash"])
        for added, removed, path in commit["files"]:
            if added == "-":
                size["binary"] += 1
                continue
            category = size[classify(path, table)]
            category["added"] += int(added)
            category["removed"] += int(removed)
    for size in sizes.values():
        size["commits"].sort()
    return sizes


def _per_kloc(total: dict, size: dict | None):
    lines = sum(size[category]["added"] for category in ("product", "tests")) if size else 0
    if lines < MINIMUM_LINES:
        return INSUFFICIENT
    return {key: None if total[key]["value"] is None else round(total[key]["value"] * 1000 / lines, 6)
            for key in (*TOKENS, "estimated_cost_usd")}


def _rework(sessions: list[dict], members: list[dict]) -> dict:
    """Sessions of the group, with their cost, that are not the first of their role in their task.

    The first session of each role is decided among all the sessions of the task.
    """
    chosen = {id(session) for session in members}
    seen, count, cost = set(), 0, 0.0
    for session in sorted(sessions, key=lambda s: (s["task"], s["role"], s["started_at"] or "", s["attempt"] or 0)):
        key = (session["task"], session["role"])
        if key in seen and id(session) in chosen:
            count += 1
            cost += session["estimated_cost_usd"] or 0
        seen.add(key)
    return {"sessions": count, "estimated_cost_usd": round(cost, 6)}


def _configured(record: dict) -> str | None:
    """What agents.<role>.model held. A null alias is an exact version, but a record older than the field has none."""
    keys = versions.record_keys(record["version"], telemetry.VERSION) if record.get("version") else None
    return record["alias"] or record["model"] if keys and "alias" in keys else None


def _key(value) -> str:
    # Booleans and null are named as in JSON.
    return json.dumps(value) if value is None or isinstance(value, bool) else str(value)


def build(inputs: dict) -> dict:
    """Pure: the same inputs, in any order, give the same document."""
    records = sorted(inputs["records"], key=_canonical)
    # The progress of a round measures nothing, and would move the end of a cycle without task_end.
    # A cycle that only checked the project is not an execution of any task.
    idle = opening.without_task(inputs["events"])
    events = sorted((event for event in inputs["events"]
                     if event["event"] not in telemetry.ROUND and event["cycle"] not in idle),
                    key=lambda event: (event["cycle"], event["at"], _canonical(event)))
    opened_by = _starts(records, events)
    sessions = sorted(_sessions(records, events, inputs["prices"], opened_by), key=lambda s: (
        s["task"] or "", s["cycle"] or "", s["started_at"] or "", s["role"] or "", _canonical(s)))
    task_ids = sorted({session["task"] for session in sessions if session["task"]})
    quality = _quality(events, sessions, task_ids)
    for session in sessions:
        session["review_rule"] = quality["tasks"][session["task"]]["review_rule"] if session["task"] else None
    sizes = _size(inputs["commits"], inputs["paths"])
    by_task = {task: [session for session in sessions if session["task"] == task] for task in task_ids}
    groups = {}
    for dimension in DIMENSIONS:
        values = sorted({_key(session[dimension]) for session in sessions})
        groups[dimension] = {}
        for value in values:
            members = [session for session in sessions if _key(session[dimension]) == value]
            group = _total(members)
            if dimension in COMPARED:
                tasks = sorted({session["task"] for session in members})
                lines = {category: {"added": sum(sizes.get(task, {}).get(category, {}).get("added", 0)
                                                 for task in tasks)} for category in ("product", "tests")}
                group.update(per_thousand_lines=_per_kloc(group, lines), first_review=_approval(quality, tasks),
                             corrections=sum(quality["tasks"][task]["corrections"] for task in tasks),
                             backlog_findings=sum(quality["tasks"][task]["backlog_findings"] for task in tasks),
                             rework=_rework([s for task in tasks for s in by_task[task]], members))
            groups[dimension][value] = group
    baseline = {}
    for role in sorted({_key(session["role"]) for session in sessions}):
        members = [session for session in sessions if _key(session["role"]) == role]
        starts = [s["started_at"] for s in members if s["started_at"]]
        ends = [s["ended_at"] for s in members if s["ended_at"]]
        baseline[role] = {"sessions": len(members), "from": min(starts) if starts else None,
                          "to": max(ends) if ends else None,
                          "without_times": sum(not s["started_at"] and not s["ended_at"] for s in members)}
    corrections = inputs.get("corrections", {})
    states = {"DONE": [], "DONE + ACEITE_PENDENTE": [], "DONE + ACEITO": [], LATER_DEFECT: []}
    for task in task_ids:
        state, acceptance = inputs["tasks"].get(task, [None, None])
        if state == "DONE":
            states[LATER_DEFECT if corrections.get(task) else
                   "DONE" if acceptance is None else f"DONE + {acceptance}"].append(task)
    indicator = {name: {"tasks": tasks, **_total([s for task in tasks for s in by_task[task]])}
                 for name, tasks in states.items()}
    indicator[LATER_DEFECT]["corrects"] = {task: list(corrections[task]) for task in states[LATER_DEFECT]}
    tasks = {}
    for task in task_ids:
        total = _total(by_task[task])
        tasks[task] = {**total, "size": sizes.get(task), "per_thousand_lines": _per_kloc(total, sizes.get(task)),
                       "quality": quality["tasks"][task]}
    return {"notices": list(NOTICES), "minimum_tasks": MINIMUM_TASKS, "minimum_lines": MINIMUM_LINES,
            "paths": inputs["paths"]["version"], "prices": inputs["prices"]["version"], "origins": ORIGINS,
            "sessions": [_shown(session) for session in sessions], "groups": groups, "tasks": tasks,
            "time": _time([event for event in events if event["event"] not in telemetry.LIFECYCLE], sessions,
                          opened_by), "baseline": baseline, "indicator": indicator,
            "supervision": report_sections.supervision(inputs.get("supervision", []), inputs["prices"]),
            "lifecycle": report_sections.lifecycle(events, sessions),
            "workflows": report_sections.profiles(events),
            "additional_verification": report_sections.additional_verification(sessions),
            "escalations": report_sections.escalations(events),
            "refusals": report_sections.refusals(records),
            "parallel": report_sections.parallelism(events, sessions),
            "calibration": calibration.build(
                sessions, events, {task for task in task_ids if inputs["tasks"].get(task, [None])[0] == "DONE"},
                inputs.get("profiles", {}), inputs.get("workflows") or _workflows(workflows.defaults())),
            "quality": {"first_review": _approval(quality, task_ids), "restarts": quality["restarts"],
                        "findings": quality["findings"],
                        "corrections": sum(task["corrections"] for task in quality["tasks"].values()),
                        "backlog_findings": sum(task["backlog_findings"] for task in quality["tasks"].values()),
                        "unclassified_reviews": sum(task["unclassified_reviews"]
                                                    for task in quality["tasks"].values())}}


def _cell(value) -> str:
    if isinstance(value, dict) and "origin" in value:
        if value["value"] is None:
            return "—"
        share = f", {value['sessions']} de {value['of']}" if value.get("sessions", 0) < value.get("of", 0) else ""
        return f"{_cell(value['value'])} ({value['origin']}{share})"
    if value is None:
        return "—"
    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True, ensure_ascii=False)
    return str(value)


def _table(header: list[str], rows: list[list]) -> list[str]:
    return [f"| {' | '.join(header)} |", f"|{' --- |' * len(header)}",
            *(f"| {' | '.join(_cell(cell) for cell in row)} |" for row in rows)]


def _simultaneity(found: dict) -> list[str]:
    """Absent without overlapping cycles, waits for files or refused integrations."""
    if not any(found.values()):
        return []
    return ["", "## Execuções simultâneas", "", "Tempo em série e tempo ganho são estimativas pelos intervalos dos ciclos.",
            "", *_table(["ciclos", "tarefas", "decorrido s", "em série s", "ganho s", "custo estimado"],
                        [[", ".join(row["cycles"]), ", ".join(row["tasks"]), row["elapsed_seconds"],
                          row["serial_seconds"], row["gained_seconds"], row["estimated_cost_usd"]]
                         for row in found["groups"]]),
            "", "### Esperas por arquivos", "",
            *_table(["tarefa", "ciclo", "execuções", "arquivos", "espera s"],
                    [[row["task"], row["cycle"], ", ".join(row["holders"]), ", ".join(row["files"]),
                      row["duration_seconds"]] for row in found["files_waits"]]),
            "", "### Integrações recusadas", "",
            *_table(["tarefa", "ciclo", "motivo", "conflitos"],
                    [[row["task"], row["cycle"], row["result"], ", ".join(row["conflicts"])]
                     for row in found["refused_integrations"]])]


def markdown(document: dict) -> str:
    columns = ["registros", "entrada", "saída", "cache lido", "cache escrito", "chamadas", "contexto máx.",
               "duração s", "custo informado", "custo estimado"]
    keys = ["input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens", "calls",
            "max_context_tokens", "duration_seconds", "cost_usd", "estimated_cost_usd"]
    lines = ["# Relatório da linha de base", "", *(f"> {notice}" for notice in document["notices"]), "",
             f"Tabela de caminhos {document['paths']} · tabela de preços {document['prices']} · "
             f"amostra mínima {document['minimum_tasks']} tarefas e {document['minimum_lines']} linhas.", ""]
    lines += ["## Indicador principal", ""]
    corrects = document["indicator"][LATER_DEFECT]["corrects"]
    lines += _table(["estado", "tarefas", *columns], [[name, ", ".join(
        f"{task} (corrige {', '.join(corrects[task])})" if task in corrects and name == LATER_DEFECT else task
        for task in row["tasks"]), row["records"],
                                                      *(row[key] for key in keys)]
                                                     for name, row in document["indicator"].items()])
    lines += ["", "## Linha de base por papel", ""]
    lines += _table(["papel", "sessões", "de", "até", "sem horário"],
                    [[role, row["sessions"], row["from"], row["to"], row["without_times"]]
                     for role, row in document["baseline"].items()])
    for dimension, groups in document["groups"].items():
        lines += ["", f"## Por {dimension}", ""]
        extra = dimension in COMPARED
        lines += _table([dimension, *columns, "parciais", *(["por mil linhas", "1ª revisão", "correções",
                                                              "achados no backlog", "retrabalho"] if extra else [])],
                        [[value, group["records"], *(group[key] for key in keys), group["partial_tokens"],
                          *([group["per_thousand_lines"], group["first_review"]["percent"], group["corrections"],
                             group["backlog_findings"], group["rework"]] if extra else [])] for value, group in groups.items()])
    lines += ["", "## Tarefas", ""]
    lines += _table(["tarefa", *columns, "tamanho", "por mil linhas", "correções", "achados no backlog", "qualidade"],
                    [[task, row["records"], *(row[key] for key in keys), row["size"], row["per_thousand_lines"],
                      row["quality"]["corrections"], row["quality"]["backlog_findings"], row["quality"]] for task, row in document["tasks"].items()])
    lines += ["", "## Tempo por tentativa", ""]
    lines += _table(["tarefa", "tentativa", "total", "sessões", "gates", "gates em paralelo", "RED", "Runner",
                     "situação", "origem"],
                    [[row["task"], row["task_attempt"], row["total"], row["sessions"], row["gates"],
                      row["gates_elapsed"], row["red"],
                      row["runner"], {True: "em andamento", False: "encerrada"}.get(row["in_progress"]),
                      row["origin"]] for row in document["time"]])
    tokens = ["uncached_input_tokens", "cache_write_tokens", "cache_read_tokens", "output_tokens"]
    supervision = document["supervision"]
    lines += ["", "## Supervisão importada", "", "Custo estimado pela tabela de preços, fora das sessões e do indicador.",
              ""]
    lines += _table(["tarefa", "de", "até", "respostas", "com preço", "entrada sem cache", "cache escrito",
                     "cache lido", "saída", "custo estimado", "aproximação"],
                    [*([row["task"], row["from"], row["to"], row["responses"], row["priced_responses"],
                        *(row[key] for key in tokens), row["estimated_cost_usd"], ", ".join(row["approximate"])]
                       for row in supervision["windows"]),
                     *([task, "total", None, row["responses"], row["priced_responses"],
                        *(row[key] for key in tokens), row["estimated_cost_usd"], ", ".join(row["approximate"])]
                       for task, row in supervision["tasks"].items())])
    lines += ["", "## Esperas e intervenções", ""]
    lines += _table(["tarefa", "eventos", "intervenções", "espera s", "sessões s"],
                    [[task, row["events"], row["interventions"], row["wait_seconds"], row["session_seconds"]]
                     for task, row in document["lifecycle"].items()])
    lines += ["", "## Perfis", ""]
    if document["workflows"]:
        lines += _table(["tarefa", "ciclo", "tentativa", "perfil", "origem", "motivo", "papéis", "correções",
                         "recuperações"],
                        [[row["task"], row["cycle"], row["task_attempt"], row["name"], row.get("origin"),
                          row.get("reason"), " → ".join(row["roles"]), row["corrections"], row["recoveries"]]
                         for row in document["workflows"]])
    else:
        lines.append("Nenhum perfil registrado nos eventos.")
    lines += ["", "## Verificação adicional", ""]
    if document["additional_verification"]:
        lines += _table(["tarefa", "sessões", "custo informado", "custo estimado"],
                        [[task, row["sessions"], row["cost_usd"], row["estimated_cost_usd"]]
                         for task, row in document["additional_verification"].items()])
    else:
        lines.append("Nenhuma verificação adicional registrada.")
    if document["escalations"]:
        def agent(value: dict) -> str:
            return " · ".join(filter(None, (value["harness"], value["model"], value["effort"])))

        lines += ["", "## Escalonamentos", ""]
        lines += _table(["tarefa", "ciclo", "sessão", "papel", "original", "usado", "motivo", "contagem"],
                        [[row["task"], row["cycle"], row["session"], row["role"], agent(row["original"]),
                          agent(row["used"]), row["reason"], row["count"]] for row in document["escalations"]])
    if document["refusals"]:
        lines += ["", "## Recusas resolvidas", ""]
        lines += _table(["tarefa", "ciclo", "sessão", "papel", "ferramenta", "quem recusou", "ação", "caminhos"],
                        [[row["task"], row["cycle"], row["session"], row["role"], row["tool"], row["by"],
                          row["action"], ", ".join(row["paths"]) or None] for row in document["refusals"]])
    lines += _simultaneity(document["parallel"])
    lines += calibration.markdown(document["calibration"], _table)
    quality = document["quality"]
    lines += ["", "## Qualidade", "", f"- Aprovação na primeira revisão: {_cell(quality['first_review'])}",
              f"- Rodadas de correção: {quality['corrections']}",
              f"- Achados enviados ao backlog: {quality['backlog_findings']}",
              f"- Revisões não classificadas: {quality['unclassified_reviews']}",
              f"- Reinícios por motivo: {_cell(quality['restarts'])}",
              f"- Achados por origem: {_cell(quality['findings']['origin'])}",
              f"- Achados por categoria: {_cell(quality['findings']['category'])}", "", "## Sessões", ""]
    lines += _table(["ciclo", "tarefa", "papel", "tentativa", "modelo", "esforço", *columns[1:], "parcial",
                     "aproximação", "diferença de custo %"],
                    [[s["cycle"], s["task"], s["role"], s["task_attempt"], s["model"], s["effort"],
                      *(s[key] for key in keys), s["partial"], ", ".join(s["approximate"]), s["cost_difference"]] for s in document["sessions"]])
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m runner.report", description=__doc__.splitlines()[0])
    parser.add_argument("--project-dir", type=Path, required=True)
    parser.add_argument("--json", action="store_true")
    options = parser.parse_args(argv)
    try:
        document = build(collect(options.project_dir))
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 1
    sys.stdout.write(json.dumps(document, sort_keys=True, indent=2, ensure_ascii=False) + "\n" if options.json
                     else markdown(document))
    return 0


if __name__ == "__main__":
    sys.exit(main())
