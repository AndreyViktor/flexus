"""Decision of the context experiment, A against B, from the records of its executions, by the criterion of ADR 0020.

The collector only reads: the record of the executions, the protocol, the session records and events of each cycle,
the backlog and the dates of the protocol commits. With --transcripts, it also reads the first prompt of the B
sessions, and of it only the lines of the package manifest. It writes nothing.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import re
import statistics
import subprocess
import sys

from providers.claude_code import first_prompt
from runner import report
from runner.context.context import RULE
from runner.cycle import backlog
from runner.records import experiment, telemetry

# The parts of the protocol whose last commit must come before the first execution B.
PROTOCOL_FILES = ("docs/adr/0020-protocolo-do-experimento-de-contexto.md",
                  "docs/adr/0026-tarefas-do-experimento-de-contexto.md", str(experiment.PROTOCOL))
DECISIONS = "decisions.json"
# An execution in these states, or cancelled for these reasons (T030), leaves the sample and the next one takes its place.
EXCLUDED_STATES = ("waiting_quota", "interrupted")
EXCLUDED_REASONS = tuple(reason for reason in ("infrastructure", "configuration") if reason in telemetry.REASONS)
METRICS = (*report.TOKENS, "initial_context_tokens", "max_context_tokens", "calls", "repeated_reads",
           "duration_seconds")
# ADR 0020: smallest reduction, and quality limits of B against A.
MINIMUM_REDUCTION = 0.15
LIMITS = (("first_review_approved", "aprovação na primeira revisão", -1),
          ("corrections", "rodadas de correção", 1),
          ("quality_cancellations", "cancelamentos e reinícios por qualidade", 0),
          ("additional_review_approved", "revisão adicional aprovada", -1),
          ("additional_findings", "achados acima de note na revisão adicional", 2))
# Plan of T037: reuse between tasks is proposed only from this share of repeated bytes.
REUSE_SHARE = 0.20
MANIFEST, WARNINGS = "### Manifesto", "### Avisos"
REFERENCE = "referência"
SHA = re.compile(r" · sha256 ([0-9a-f]{64}) · ")
SIZE = re.compile(r" · (\d+) bytes · ")
PHASE = re.compile(r"^\| (T\d{3}) \|[^|]*\|[^|]*\| *([A-Z]\d*) · ", re.MULTILINE)


def _common(project: Path) -> Path:
    return telemetry.runs_directory(project).parent


def _protocol_dates(project: Path) -> dict:
    dates = {}
    for path in PROTOCOL_FILES:
        output = subprocess.run(["git", "-C", str(project), "log", "-1", "--format=%cI", "--", path], check=True,
                                capture_output=True, text=True).stdout.strip()
        dates[path] = output or None
    return dates


def _decisions(common: Path) -> list[dict]:
    path = common / experiment.DIRECTORY / DECISIONS
    if not path.is_file():
        return []
    document = json.loads(path.read_text(encoding="utf-8"))
    return [{key: item.get(key) for key in ("task", "started_at", "reason")}
            for item in document.get("not_accepted", [])]


def manifest(prompt: str | None) -> list[dict] | None:
    """Items of the package manifest of a prompt: hash, bytes and whether the item is included. None without one."""
    if not prompt or MANIFEST not in prompt:
        return None
    body = prompt.split(MANIFEST, 1)[1].split(WARNINGS, 1)[0]
    items = []
    for line in body.splitlines():
        digest, size = SHA.search(line), SIZE.search(line)
        if not line.startswith("- ") or not digest or not size:
            continue
        rule, reference = line.endswith(f" · {RULE}"), line.endswith(f" · {REFERENCE}")
        items.append({"sha256": digest.group(1), "bytes": int(size.group(1)),
                      "included": not rule and not reference})
    return items


def _transcripts(directory: Path, records: list[dict], cycles: set) -> dict:
    """Manifest of each session of the given cycles, by (cycle, session), or None when not found."""
    found = {}
    wanted = {record["session_id"]: (record["cycle"], record["session"]) for record in records
              if record["cycle"] in cycles and record.get("session_id")}
    paths = {path.stem: path for path in Path(directory).rglob("*.jsonl") if path.stem in wanted}
    for identity, key in sorted(wanted.items(), key=lambda item: item[1]):
        path = paths.get(identity)
        found[f"{key[0]}#{key[1]}"] = None if path is None else manifest(
            first_prompt(telemetry.read_lines(path, shown="uma transcrição")))
    return found


def collect(project: Path, transcripts: Path | None = None) -> dict:
    """Read every input of the decision. Nothing is written."""
    project = Path(project).resolve()
    common = _common(project)
    protocol = experiment.load_protocol(project)
    base = report.collect(project)
    tasks_file = project / "docs/TASKS.md"
    text = tasks_file.read_text(encoding="utf-8") if tasks_file.is_file() else ""
    phases = dict(PHASE.findall(text))
    related = {task.id: {"phase": phases.get(task.id), "dependencies": list(task.dependencies)}
               for task in backlog.parse_tasks(text) if task.id in protocol.tasks} if text else {}
    executions = experiment.executions(common)
    inputs = {**base, "commits": [], "executions": executions,
              "protocol": {"tasks": list(protocol.tasks), "order": list(protocol.order)},
              "decisions": _decisions(common), "protocol_dates": _protocol_dates(project), "related": related,
              "manifests": None}
    if transcripts is not None:
        cycles = {item["cycle"] for item in executions if item.get("condition") == "B"}
        inputs["manifests"] = _transcripts(transcripts, base["records"], cycles)
    return inputs


def _value(node):
    return node.get("value") if isinstance(node, dict) else node


def _excluded(execution: dict) -> bool:
    return execution.get("state") in EXCLUDED_STATES or execution.get("reason") in EXCLUDED_REASONS


def _accepted(execution: dict) -> bool:
    return execution.get("state") == "finished" and execution.get("task_state") == "DONE"


def metrics(execution: dict, inputs: dict) -> dict:
    """Metrics of one execution: the sessions and events of its own cycle, summed by runner.report."""
    cycle, task = execution["cycle"], execution["task"]
    records = [record for record in inputs["records"] if record["cycle"] == cycle]
    events = [event for event in inputs["events"] if event["cycle"] == cycle]
    document = report.build({**inputs, "records": records, "events": events, "commits": []})
    total = document["tasks"].get(task)
    row = {"cycle": cycle, "task": task, "condition": execution["condition"],
           "repetition": execution["repetition"], "started_at": execution["started_at"],
           "state": execution["state"], "task_state": execution.get("task_state"),
           "accepted": _accepted(execution), "sessions": len(records)}
    if total is None:
        row.update(cost_usd=0.0, cost_origin=report.ABSENT, **dict.fromkeys(METRICS), first_review_approved=False,
                   corrections=0, restarts=0, context_findings=0)
    else:
        reported = total["cost_usd"]
        if reported["value"] is not None and reported["sessions"] == reported["of"]:
            row.update(cost_usd=reported["value"], cost_origin=report.REPORTED)
        else:
            row.update(cost_usd=total["estimated_cost_usd"]["value"] or 0.0, cost_origin=report.ESTIMATED)
        row.update({key: _value(total[key]) for key in METRICS})
        quality = document["quality"]
        row.update(first_review_approved=bool(total["quality"]["first_review_approved"]),
                   corrections=total["quality"]["corrections"], restarts=sum(quality["restarts"].values()),
                   context_findings=quality["findings"]["origin"].get("context", 0))
    review = execution.get("review") or {}
    findings = review.get("findings") or {}
    row.update(quality_cancellation=execution.get("reason") == "quality",
               additional_review_approved=bool(review.get("approved")),
               additional_findings={name: findings.get(name, 0) for name in experiment.SEVERITIES},
               differences=execution.get("differences") or [])
    return row


def positions(inputs: dict) -> tuple[list[dict], list[dict], list[dict]]:
    """Executions that take the positions of the order, exclusions and what is missing, by task and condition."""
    order = inputs["protocol"]["order"]
    reasons = {(item["task"], item["started_at"]): item["reason"] for item in inputs.get("decisions", [])}
    taken, exclusions, missing = [], [], []
    for task in inputs["protocol"]["tasks"]:
        for condition in sorted(set(order)):
            needed = order.count(condition)
            runs = sorted((item for item in inputs["executions"]
                           if item["task"] == task and item["condition"] == condition), key=lambda item: item["started_at"])
            valid = [item for item in runs if not _excluded(item)][:needed]
            for item in runs:
                if _excluded(item):
                    after = [other for other in valid if other["started_at"] > item["started_at"]]
                    exclusions.append({"cycle": item["cycle"], "task": task, "condition": condition,
                                       "repetition": item["repetition"], "state": item["state"],
                                       "reason": item.get("reason"),
                                       "replaced_by": after[0]["cycle"] if after else None})
            for item in valid:
                row = metrics(item, inputs)
                row["decision_note"] = reasons.get((task, item["started_at"]))
                taken.append(row)
            if len(valid) < needed:
                missing.append({"task": task, "condition": condition, "missing": needed - len(valid)})
    return taken, exclusions, missing


def _ratio(value: float) -> float | str:
    return value if math.isfinite(value) else ("+∞" if value > 0 else "−∞")


def decide(rows: list[dict], inputs: dict, missing: list[dict]) -> dict:
    """The criterion of ADR 0020, without adjustment."""
    first_b = min((row["started_at"] for row in inputs["executions"] if row["condition"] == "B"), default=None)
    late = sorted(path for path, date in inputs["protocol_dates"].items()
                  if first_b and date and report._seconds(date) >= report._seconds(first_b))
    tasks = inputs["protocol"]["tasks"]
    per_task, variations = {}, []
    for task in tasks:
        costs = {}
        for condition in ("A", "B"):
            mine = [row for row in rows if row["task"] == task and row["condition"] == condition]
            total, accepted = sum(row["cost_usd"] for row in mine), sum(row["accepted"] for row in mine)
            costs[condition] = total / accepted if accepted else math.inf
            if len(mine) == 2:
                c1, c2 = mine[0]["cost_usd"], mine[1]["cost_usd"]
                mean = (c1 + c2) / 2
                variations.append(abs(c1 - c2) / mean if mean else 0.0)
        a, b = costs["A"], costs["B"]
        reduction = None if math.isinf(a) and math.isinf(b) else (-math.inf if math.isinf(b) else
                                                                   1.0 if math.isinf(a) else 1 - b / a)
        per_task[task] = {"cost_per_accepted_a": _ratio(round(a, 6)), "cost_per_accepted_b": _ratio(round(b, 6)),
                          "reduction": None if reduction is None else _ratio(round(reduction, 6))}
    quality = {}
    for condition in ("A", "B"):
        mine = [row for row in rows if row["condition"] == condition]
        quality[condition] = {
            "first_review_approved": sum(row["first_review_approved"] for row in mine),
            "corrections": sum(row["corrections"] for row in mine),
            "quality_cancellations": sum(row["quality_cancellation"] + row["restarts"] for row in mine),
            "additional_review_approved": sum(row["additional_review_approved"] for row in mine),
            "additional_findings": sum(sum(row["additional_findings"].values()) for row in mine)}
    violations = []
    for key, name, limit in LIMITS:
        a, b = quality["A"][key], quality["B"][key]
        if (limit < 0 and b < a + limit) or (limit >= 0 and b > a + limit):
            violations.append(f"{name}: A {a}, B {b}, limite {'no máximo ' + str(abs(limit)) if limit else 'nenhuma'}"
                              f" {'a menos' if limit < 0 else 'a mais'}")
    reductions = [value for task in tasks if (value := _reduction(per_task[task])) is not None]
    without = [task for task in tasks if per_task[task]["reduction"] is None]
    variation = statistics.median(variations) if variations else None
    observed = statistics.median(reductions) if reductions else None
    result = {"tasks": per_task, "variation": variation and round(variation, 6), "reduction": None if observed is None
              else _ratio(round(observed, 6)), "minimum_reduction": MINIMUM_REDUCTION, "quality": quality,
              "violations": violations, "without_accepted": without, "first_b_started_at": first_b,
              "protocol_dates": inputs["protocol_dates"], "late_protocol": late, "reasons": []}
    if late:
        result["decision"] = "recusada"
        result["reasons"].append(f"protocolo alterado depois da primeira execução B: {', '.join(late)}")
    elif missing:
        result["decision"] = "insuficiente"
        result["reasons"].append("posições sem execução válida: " + ", ".join(
            f"{item['task']} {item['condition']} {item['missing']}" for item in missing))
    else:
        if len(without) > 1:
            result["reasons"].append(f"tarefas sem execução aceita nas duas condições: {', '.join(without)}")
        if observed is None or observed < MINIMUM_REDUCTION:
            result["reasons"].append("redução abaixo de 15 %")
        elif variation is not None and observed <= variation:
            result["reasons"].append("redução não supera a variação entre repetições")
        result["reasons"] += violations
        result["decision"] = "reprovada" if result["reasons"] else "aprovada"
    return result


def _reduction(row: dict) -> float | None:
    value = row["reduction"]
    return {"+∞": math.inf, "−∞": -math.inf}.get(value, value) if isinstance(value, str) else value


def _related(first: str, second: str, related: dict) -> bool:
    one, other = related.get(first, {}), related.get(second, {})
    return bool((one.get("phase") and one.get("phase") == other.get("phase"))
                or first in other.get("dependencies", []) or second in one.get("dependencies", []))


def repetition(rows: list[dict], inputs: dict, approved: bool) -> tuple[dict, dict]:
    """Items and bytes of the B packages repeated between pairs of tasks, by sha256, and the reuse proposal."""
    manifests = inputs.get("manifests")
    if manifests is None:
        reason = "repetição indisponível: sem --transcripts"
        return {"available": False, "reason": reason}, {"proposed": False, "reason": reason}
    included, absent = {}, []
    for row in rows:
        if row["condition"] != "B":
            continue
        keys = [key for key in manifests if key.split("#", 1)[0] == row["cycle"]]
        if not keys:
            absent.append(row["cycle"])
        for key in sorted(keys):
            if manifests[key] is None:
                absent.append(key)
                continue
            for item in manifests[key]:
                if item["included"]:
                    included.setdefault(row["task"], {})[item["sha256"]] = item["bytes"]
    tasks, pairs = inputs["protocol"]["tasks"], []
    related_bytes, related_tasks = 0, set()
    for index, first in enumerate(tasks):
        for second in tasks[index + 1:]:
            one, other = included.get(first, {}), included.get(second, {})
            common = sorted(set(one) & set(other))
            repeated = sum(one[digest] for digest in common)
            total = sum({**one, **other}.values())
            close = _related(first, second, inputs.get("related", {}))
            pairs.append({"tasks": [first, second], "related": close, "items": len(common), "bytes": repeated,
                          "share": round(repeated / total, 6) if total else None})
            if close:
                related_bytes += repeated
                related_tasks |= {first, second}
    base = sum(sum(included.get(task, {}).values()) for task in related_tasks)
    share = related_bytes / base if base else None
    proposed = bool(approved and share is not None and share >= REUSE_SHARE)
    reason = ("B aprovada e repetição acima do limite" if proposed else "B não aprovada" if not approved
              else "repetição abaixo do limite")
    return ({"available": True, "pairs": pairs, "absent_manifests": sorted(absent),
             "related_share": None if share is None else round(share, 6)},
            {"proposed": proposed, "reason": reason, "minimum_share": REUSE_SHARE})


def _condition(mine: list[dict]) -> dict:
    """The positions of one task in one condition, summed."""
    total = {"executions": len(mine), "accepted": sum(row["accepted"] for row in mine),
             "cost_usd": round(sum(row["cost_usd"] for row in mine), 6),
             **{key: sum(row[key] or 0 for row in mine) for key in METRICS if key not in (
                 "initial_context_tokens", "max_context_tokens")},
             "max_context_tokens": max((row["max_context_tokens"] or 0 for row in mine), default=0)}
    # A position without the measure would count as zero.
    if any(row["repeated_reads"] is None for row in mine):
        total["repeated_reads"] = None
    return total


def build(inputs: dict) -> dict:
    """Pure: the same inputs, in any order, give the same document."""
    inputs = {**inputs, "executions": sorted(inputs["executions"], key=report._canonical)}
    rows, exclusions, missing = positions(inputs)
    decision = decide(rows, inputs, missing)
    protocol_tasks = set(inputs["protocol"]["tasks"])
    starts = report._starts(inputs["records"], sorted(inputs["events"], key=lambda event: (
        event["cycle"], event["at"], report._canonical(event))))
    baseline = [record for record in inputs["records"] if record["task"] in protocol_tasks and (
        starts.get((record["cycle"], record["task"], record["session"])) or {}).get("purpose") != "experiment"]
    reference = report.build({**inputs, "records": baseline, "commits": []})
    by_condition = {}
    for task in inputs["protocol"]["tasks"]:
        for condition in ("A", "B"):
            mine = [row for row in rows if row["task"] == task and row["condition"] == condition]
            by_condition[f"{task}/{condition}"] = _condition(mine)
    repeated, reuse = repetition(rows, inputs, decision["decision"] == "aprovada")
    return {"decision": decision["decision"], "criterion": decision, "positions": rows, "exclusions": exclusions,
            "missing": missing, "by_task_and_condition": by_condition,
            "differences": [{"cycle": row["cycle"], "items": row["differences"]} for row in rows
                            if row["differences"]],
            "reference": {"note": "linha de base só descritiva, fora da decisão",
                          "tasks": {task: {key: _value(value) for key, value in row.items()
                                           if key in ("records", "cost_usd", "estimated_cost_usd", "calls")}
                                    for task, row in reference["tasks"].items()}},
            "repetition": repeated, "reuse": reuse}


def markdown(document: dict) -> str:
    criterion = document["criterion"]
    lines = ["# Decisão do experimento de contexto", "", f"- Decisão: **{document['decision']}**",
             f"- Redução observada: {criterion['reduction']} · variação: {criterion['variation']}",
             *(f"- Motivo: {reason}" for reason in criterion["reasons"]), "", "## Posições", "",
             *report._table(["ciclo", "tarefa", "condição", "repetição", "aceita", "custo USD", "origem"],
                            [[row["cycle"], row["task"], row["condition"], row["repetition"], row["accepted"],
                              row["cost_usd"], row["cost_origin"]] for row in document["positions"]]),
             "", "## Exclusões", "",
             *report._table(["ciclo", "tarefa", "condição", "estado", "substituída por"],
                            [[row["cycle"], row["task"], row["condition"], row["state"], row["replaced_by"]]
                             for row in document["exclusions"]]),
             "", "## Faltantes", "",
             *report._table(["tarefa", "condição", "faltam"],
                            [[row["task"], row["condition"], row["missing"]] for row in document["missing"]]),
             "", "## Qualidade", "", *(f"- {condition}: {report._cell(values)}"
                                       for condition, values in criterion["quality"].items()),
             "", "## Reuso", "", f"- {report._cell(document['reuse'])}"]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m runner.experiment_report", description=__doc__.splitlines()[0])
    parser.add_argument("--project-dir", type=Path, required=True)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--transcripts", type=Path)
    options = parser.parse_args(argv)
    try:
        document = build(collect(options.project_dir, options.transcripts))
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 1
    sys.stdout.write(json.dumps(document, sort_keys=True, indent=2, ensure_ascii=False) + "\n" if options.json
                     else markdown(document))
    return 0


if __name__ == "__main__":
    sys.exit(main())
