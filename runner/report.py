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

from runner import backlog, prices, telemetry

PATHS = Path(__file__).resolve().parents[1] / "defaults/paths-0.1.0.json"
PATH_CATEGORIES = ("product", "tests", "documentation")
UNCLASSIFIED = "unclassified"
# Smallest number of tasks behind a percentage, and of product and test lines behind a cost per thousand lines.
MINIMUM_TASKS = 5
MINIMUM_LINES = 20
INSUFFICIENT = "amostra insuficiente"
# Origin of each value: measured by the Runner, reported by the harness or estimated from the price table.
MEASURED, REPORTED, ESTIMATED, ABSENT = "measured", "harness", "estimated", "absent"
TOKENS = ("input_tokens", "cached_input_tokens", "output_tokens", "uncached_input_tokens", "cache_write_tokens",
          "cache_read_tokens")
ORIGINS = {**dict.fromkeys(TOKENS, REPORTED), "calls": REPORTED, "initial_context_tokens": REPORTED,
           "max_context_tokens": REPORTED, "cost_usd": REPORTED, "duration_seconds": MEASURED,
           "estimated_cost_usd": ESTIMATED, "recoveries": MEASURED, "tool_output_chars": MEASURED,
           "repeated_reads": MEASURED}
# Values summed in a group. The context fields keep the first and the largest instead.
SUMMED = (*TOKENS, "calls", "duration_seconds", "cost_usd", "estimated_cost_usd", "recoveries", "repeated_reads")
DIMENSIONS = ("task", "role", "task_attempt", "model", "effort", "purpose", "comparable")
FIELDS = ("cycle", "task", "role", "attempt", "task_attempt", "purpose", "model", "effort", "started_at", "ended_at",
          *TOKENS, "calls", "initial_context_tokens", "max_context_tokens", "duration_seconds", "cost_usd", "partial")
NOTICES = ("Tarefas diferentes não provam causa: compare configurações com cautela.",
           "Linhas medem o tamanho aproximado da entrega, não a dificuldade nem a qualidade.")
TITLE = re.compile(r"^\w+\((T\d{3})\)")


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
    common = Path(_git(project, "rev-parse", "--git-common-dir").strip())
    runs = (common if common.is_absolute() else project / common) / telemetry.DIRECTORY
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
            "prices": prices.load_table(), "paths": load_paths(), "commits": commits(project)}


def _value(value, origin: str) -> dict:
    return {"value": value, "origin": origin if value is not None else ABSENT}


def _ratio(part: int, total: int, count: int):
    return INSUFFICIENT if count < MINIMUM_TASKS or not total else round(100 * part / total, 1)


def _seconds(stamp: str) -> float:
    return datetime.datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()


def _sessions(records: list[dict], events: list[dict], table: dict) -> list[dict]:
    starts = {}
    for event in events:
        if event["event"] == "task_start":
            starts[(event["cycle"], event["task"])] = event
    recovered = defaultdict(int)
    for event in events:
        if event["event"] == "recovery":
            recovered[(event["cycle"], event["task"], event["session"])] += 1
    reads = {(row["task"], row["session"], row["role"]): row for row in telemetry.repeated_reads(records)}
    sessions = []
    for record in records:
        start = starts.get((record["cycle"], record["task"]))
        estimate = record["estimated_cost"] or prices.estimate(record, table)
        row = reads.get((record["task"], record["session"], record["role"]), {})
        repeated = None if row.get("session_same") is None else sum(
            row[key] for key in ("session_same", "session_changed", "task_same", "task_changed"))
        tool = record["tool_output"]
        session = {key: record.get(key) for key in FIELDS if key in record}
        session.update(task_attempt=start and start["task_attempt"], purpose=start and start["purpose"],
                       comparable=start.get("comparable") if start else None,
                       estimated_cost_usd=estimate["usd"], prices=estimate["prices"],
                       recoveries=recovered[(record["cycle"], record["task"], record["session"])] if start else None,
                       repeated_reads=repeated,
                       tool_output=None if tool is None else {name: tool[name].get("chars") for name in sorted(tool)})
        sessions.append(session)
    return sessions


def _shown(session: dict) -> dict:
    shown = {key: session[key] for key in ("cycle", "task", "role", "attempt", "task_attempt", "purpose", "comparable",
                                           "model", "effort", "started_at", "ended_at", "partial", "prices")}
    for key in (*SUMMED, "initial_context_tokens", "max_context_tokens"):
        shown[key] = _value(session[key], ORIGINS.get(key, MEASURED))
    shown["tool_output"] = _value(session["tool_output"], MEASURED)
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


def _time(events: list[dict], sessions: list[dict]) -> list[dict]:
    """Time of each task attempt by part, from the events and the times of the sessions of each cycle."""
    cycles = {event["cycle"] for event in events}
    result = defaultdict(lambda: {"total": 0.0, "sessions": 0.0, "gates": defaultdict(float), "red": 0.0,
                                  "intervals": []})
    for cycle in sorted(cycles):
        own = [event for event in events if event["cycle"] == cycle]
        for task in sorted({event["task"] for event in own if event["task"]}):
            of_task = [event for event in own if event["task"] == task]
            start = next((event for event in of_task if event["event"] == "task_start"), None)
            if start is None:
                continue
            end = next((event for event in of_task if event["event"] == "task_end"), of_task[-1])
            part = result[(task, start["task_attempt"])]
            part["total"] += _seconds(end["at"]) - _seconds(start["at"])
            part["sessions"] += sum(session["duration_seconds"] or 0 for session in sessions
                                    if session["cycle"] == cycle and session["task"] == task)
            for event in of_task:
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
                     "red": round(part["red"], 3), "runner": round(rest, 3)})
    timed = {(row["task"]) for row in rows}
    for task in sorted({session["task"] for session in sessions} - timed):
        rows.append({"task": task, "task_attempt": None, "origin": ABSENT, "total": None, "sessions": None,
                     "gates": None, "gates_elapsed": None, "red": None, "runner": None})
    return rows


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
        reviewers = sum(session["role"] == "reviewer" for session in sessions if session["task"] == task)
        for event in reviews:
            for name in findings:
                for value, count in (event.get(name) or {}).items():
                    findings[name][value] += count
        per_task[task] = {"first_review_approved": reviews[0]["verdict"] == "approved" if reviews else None,
                          "corrections": rounds, "unclassified_reviews": max(reviewers - len(reviews), 0)}
    return {"tasks": per_task, "restarts": dict(sorted(restarts.items())),
            "findings": {name: dict(sorted(counts.items())) for name, counts in findings.items()}}


def _approval(quality: dict, tasks: list[str]) -> dict:
    known = [quality["tasks"][task]["first_review_approved"] for task in tasks
             if quality["tasks"][task]["first_review_approved"] is not None]
    return {"tasks": len(known), "approved": sum(known), "percent": _ratio(sum(known), len(known), len(known))}


def _size(commits: list[dict], table: dict) -> dict:
    sizes = {}
    for commit in commits:
        task = TITLE.match(commit["subject"]).group(1)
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


def _rework(sessions: list[dict]) -> dict:
    """Sessions and cost beyond the first of each role in each task."""
    seen, count, cost = set(), 0, 0.0
    for session in sorted(sessions, key=lambda s: (s["task"], s["role"], s["started_at"] or "", s["attempt"] or 0)):
        key = (session["task"], session["role"])
        if key in seen:
            count += 1
            cost += session["estimated_cost_usd"] or 0
        seen.add(key)
    return {"sessions": count, "estimated_cost_usd": round(cost, 6)}


def _key(value) -> str:
    # Booleans and null are named as in JSON.
    return json.dumps(value) if value is None or isinstance(value, bool) else str(value)


def build(inputs: dict) -> dict:
    """Pure: the same inputs, in any order, give the same document."""
    records = sorted(inputs["records"], key=_canonical)
    events = sorted(inputs["events"], key=lambda event: (event["cycle"], event["at"], _canonical(event)))
    sessions = sorted(_sessions(records, events, inputs["prices"]), key=lambda s: (
        s["task"] or "", s["cycle"] or "", s["started_at"] or "", s["role"] or "", _canonical(s)))
    task_ids = sorted({session["task"] for session in sessions if session["task"]})
    quality = _quality(events, sessions, task_ids)
    sizes = _size(inputs["commits"], inputs["paths"])
    by_task = {task: [session for session in sessions if session["task"] == task] for task in task_ids}
    groups = {}
    for dimension in DIMENSIONS:
        values = sorted({_key(session[dimension]) for session in sessions})
        groups[dimension] = {}
        for value in values:
            members = [session for session in sessions if _key(session[dimension]) == value]
            group = _total(members)
            if dimension in ("model", "effort"):
                tasks = sorted({session["task"] for session in members})
                lines = {category: {"added": sum(sizes.get(task, {}).get(category, {}).get("added", 0)
                                                 for task in tasks)} for category in ("product", "tests")}
                group.update(per_thousand_lines=_per_kloc(group, lines), first_review=_approval(quality, tasks),
                             corrections=sum(quality["tasks"][task]["corrections"] for task in tasks),
                             rework=_rework([s for task in tasks for s in by_task[task]]))
            groups[dimension][value] = group
    baseline = {}
    for role in sorted({_key(session["role"]) for session in sessions}):
        members = [session for session in sessions if _key(session["role"]) == role]
        starts = [s["started_at"] for s in members if s["started_at"]]
        ends = [s["ended_at"] for s in members if s["ended_at"]]
        baseline[role] = {"sessions": len(members), "from": min(starts) if starts else None,
                          "to": max(ends) if ends else None,
                          "without_times": sum(not s["started_at"] and not s["ended_at"] for s in members)}
    states = {"DONE": [], "DONE + ACEITE_PENDENTE": [], "DONE + ACEITO": []}
    for task in task_ids:
        state, acceptance = inputs["tasks"].get(task, [None, None])
        if state == "DONE":
            states["DONE" if acceptance is None else f"DONE + {acceptance}"].append(task)
    indicator = {name: {"tasks": tasks, **_total([s for task in tasks for s in by_task[task]])}
                 for name, tasks in states.items()}
    tasks = {}
    for task in task_ids:
        total = _total(by_task[task])
        tasks[task] = {**total, "size": sizes.get(task), "per_thousand_lines": _per_kloc(total, sizes.get(task)),
                       "quality": quality["tasks"][task]}
    return {"notices": list(NOTICES), "minimum_tasks": MINIMUM_TASKS, "minimum_lines": MINIMUM_LINES,
            "paths": inputs["paths"]["version"], "prices": inputs["prices"]["version"], "origins": ORIGINS,
            "sessions": [_shown(session) for session in sessions], "groups": groups, "tasks": tasks,
            "time": _time(events, sessions), "baseline": baseline, "indicator": indicator,
            "quality": {"first_review": _approval(quality, task_ids), "restarts": quality["restarts"],
                        "findings": quality["findings"],
                        "corrections": sum(task["corrections"] for task in quality["tasks"].values()),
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


def markdown(document: dict) -> str:
    columns = ["registros", "entrada", "saída", "cache lido", "cache escrito", "chamadas", "contexto máx.",
               "duração s", "custo informado", "custo estimado"]
    keys = ["input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens", "calls",
            "max_context_tokens", "duration_seconds", "cost_usd", "estimated_cost_usd"]
    lines = ["# Relatório da linha de base", "", *(f"> {notice}" for notice in document["notices"]), "",
             f"Tabela de caminhos {document['paths']} · tabela de preços {document['prices']} · "
             f"amostra mínima {document['minimum_tasks']} tarefas e {document['minimum_lines']} linhas.", ""]
    lines += ["## Indicador principal", ""]
    lines += _table(["estado", "tarefas", *columns], [[name, ", ".join(row["tasks"]), row["records"],
                                                      *(row[key] for key in keys)]
                                                     for name, row in document["indicator"].items()])
    lines += ["", "## Linha de base por papel", ""]
    lines += _table(["papel", "sessões", "de", "até", "sem horário"],
                    [[role, row["sessions"], row["from"], row["to"], row["without_times"]]
                     for role, row in document["baseline"].items()])
    for dimension, groups in document["groups"].items():
        lines += ["", f"## Por {dimension}", ""]
        extra = dimension in ("model", "effort")
        lines += _table([dimension, *columns, "parciais", *(["por mil linhas", "1ª revisão", "correções",
                                                              "retrabalho"] if extra else [])],
                        [[value, group["records"], *(group[key] for key in keys), group["partial_tokens"],
                          *([group["per_thousand_lines"], group["first_review"]["percent"], group["corrections"],
                             group["rework"]] if extra else [])] for value, group in groups.items()])
    lines += ["", "## Tarefas", ""]
    lines += _table(["tarefa", *columns, "tamanho", "por mil linhas", "qualidade"],
                    [[task, row["records"], *(row[key] for key in keys), row["size"], row["per_thousand_lines"],
                      row["quality"]] for task, row in document["tasks"].items()])
    lines += ["", "## Tempo por tentativa", ""]
    lines += _table(["tarefa", "tentativa", "total", "sessões", "gates", "gates em paralelo", "RED", "Runner",
                     "origem"],
                    [[row["task"], row["task_attempt"], row["total"], row["sessions"], row["gates"],
                      row["gates_elapsed"], row["red"],
                      row["runner"], row["origin"]] for row in document["time"]])
    quality = document["quality"]
    lines += ["", "## Qualidade", "", f"- Aprovação na primeira revisão: {_cell(quality['first_review'])}",
              f"- Rodadas de correção: {quality['corrections']}",
              f"- Revisões não classificadas: {quality['unclassified_reviews']}",
              f"- Reinícios por motivo: {_cell(quality['restarts'])}",
              f"- Achados por origem: {_cell(quality['findings']['origin'])}",
              f"- Achados por categoria: {_cell(quality['findings']['category'])}", "", "## Sessões", ""]
    lines += _table(["ciclo", "tarefa", "papel", "tentativa", "modelo", "esforço", *columns[1:], "parcial"],
                    [[s["cycle"], s["task"], s["role"], s["task_attempt"], s["model"], s["effort"],
                      *(s[key] for key in keys), s["partial"]] for s in document["sessions"]])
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
