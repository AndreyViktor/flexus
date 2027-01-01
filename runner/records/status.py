"""Progress of the recorded execution, read from the state and the session records without writing anything.

The reading takes no lock, opens no session and never reads the logs or transcripts: only numbers, times, names of
events and values of closed lists reach the snapshot.
"""
from __future__ import annotations

import datetime
from pathlib import Path
import sys
import time
from typing import Callable

from runner.executions import PRINCIPAL
from runner.machine import state
from runner.records import moments, opening, telemetry
from runner.records.opening import open_round
from runner.records.report_sections import ABSENT, MEASURED, REPORTED, _value
from runner.report import TOKENS

VERSION = "0.5.0"
# Minutes without activity of a running cycle after which the status warns.
IDLE_MINUTES = 10
ROLES = ("technical_planner", "tester", "developer", "reviewer")
NOT_INFORMED = "não informado"
DEFAULT_EFFORT = "padrão do harness"
# Exit code of an acompanhamento stopped with Ctrl-C.
INTERRUPTED = 130


def _moment(text: str) -> datetime.datetime:
    return datetime.datetime.strptime(text, moments.MOMENT).replace(tzinfo=datetime.timezone.utc)


def _stamp(moment: datetime.datetime) -> str:
    return moment.astimezone(datetime.timezone.utc).strftime(moments.MOMENT)


def _readable(load: Callable[[Path], list], path: Path) -> list:
    """An unreadable record leaves its values not informed instead of stopping the query."""
    try:
        return load(path)
    except (OSError, ValueError) as exc:
        print(f"Aviso: registro ilegível ignorado em {path.name}: {type(exc).__name__}.", file=sys.stderr, flush=True)
        return []


def collect(common: Path, home: Path | None = None, execution_id: str = PRINCIPAL) -> dict:
    """Read the state and the request of an execution and the records of the shared Git directory. Nothing is written.

    An unreadable state raises state.StateError, as the other commands refuse it.
    """
    common = Path(common)
    records, events, usage = [], [], {}
    runs = common / telemetry.DIRECTORY
    if runs.is_dir() and not runs.is_symlink():
        for path in sorted(runs.glob("*.jsonl")):
            if path.name == telemetry.EVENTS:
                continue
            loaded = _readable(telemetry.load, path)
            records += [{**record, "cycle": record["cycle"] or path.stem} for record in loaded]
            try:
                usage[path.stem] = path.stat().st_mtime
            except OSError:
                pass
        for path in sorted(runs.glob("*." + telemetry.CYCLE_EVENTS)):
            events += _readable(telemetry.load_events, path)
    execution = state.Execution(Path(home or common) / state.DIRECTORY)
    document, request = execution.load(), execution.requested()
    active = None
    if document and document["state"] == "running":
        try:
            active = state.recorded_process_active(document.get("runner"))
        except (state.StateError, OSError):
            active = None
    return {"execution": document, "request": request, "active": active, "records": records, "events": events,
            "usage": usage, "execution_id": execution_id}


def _activity(document: dict, events: list[dict], usage: dict, cycles: set[str]) -> dict:
    """The most recent of the last event, the change of the session records and the change of the state."""
    found = [(_moment(document["updated_at"]), "state")]
    found += [(_moment(event["at"]), event["event"]) for event in events]
    found += [(datetime.datetime.fromtimestamp(int(usage[cycle]), datetime.timezone.utc), "usage")
              for cycle in cycles if cycle in usage]
    moment, kind = max(found, key=lambda item: item[0])
    return {"kind": kind, "at": _stamp(moment)}


def _tokens(records: list[dict]) -> dict:
    values = {}
    for key in TOKENS:
        known = [record[key] for record in records if record.get(key) is not None]
        values[key] = _value(sum(known) if known else None, REPORTED)
    return values


CHECK = ("cycle", "state", "cause", "started_at", "queue", "next", "limit", "waiting_since", "gates", "pending",
         "failed", "usual")


def snapshot(inputs: dict, now: datetime.datetime) -> dict:
    """Describe the execution at the given moment. The same inputs and moment give the same document."""
    document = inputs["execution"]
    request = inputs["request"]
    result = {"version": VERSION, "at": _stamp(now), "runtime": None, "execution": None,
              "request": {"action": request["action"], "requested_at": request["requested_at"]} if request else None,
              "last_activity": None, "idle_minutes": None, "check": None}
    # While a new cycle checks the project, or stopped there, the recorded execution is the previous one.
    if found := opening.current(inputs["events"], inputs.get("execution_id", PRINCIPAL),
                                document and document["updated_at"], _stamp(now)):
        result["check"] = {**{key: found[key] for key in CHECK}, "elapsed_seconds": found["seconds"]}
        return result
    if not document:
        return result
    task = document["task"]
    cycles = {event["cycle"] for event in inputs["events"] if event["event"] == "task_start"
              and event["task"] == task["id"] and event["task_attempt"] == task["attempt"]}
    events = [event for event in inputs["events"] if event["cycle"] in cycles and event["task"] == task["id"]]
    records = [record for record in inputs["records"] if record["cycle"] in cycles and record["task"] == task["id"]]
    gates = {}
    resumed = {event["cycle"] for event in events if event["event"] == "resume"}
    started = {event["cycle"] for event in inputs["events"] if event["event"] == "task_start"}
    for event in inputs["events"]:
        if event["event"] != "gate":
            continue
        cycle, name = event["cycle"], event["task"]
        # Before its task opens, a cycle records gates without its name: those of its initial commit, those that a
        # resumption of a human wait repeats and, in older records, those of every resumption. A resumption refused by
        # a gate that exceeded twice names the task and opens none.
        opened = cycle in cycles and (name == task["id"] or name is None and (
            cycle in resumed or event["commit"] == task.get("base")))
        refused = cycle not in started and name == task["id"] and event["at"] >= task["started_at"]
        if opened or refused:
            gates[event["gate"]] = {"gate": event["gate"], "status": event["status"], "commit": event["commit"],
                                    "reused_from": event.get("reused_from"), "repeated": bool(event.get("repeated")),
                                    "at": event["at"]}
    stage = task["stage"]
    role = stage if stage in ROLES else None
    done = [item["role"] for item in task["roles"] if item["commit"] is not None]
    limit = document["cycle"]["authorizations"]["recoveries"]
    if "workflow" in task:
        # The recorded profile caps what --recoveries authorized.
        limit = min(limit, task["workflow"]["recoveries"])
    wait = document.get("wait")
    elapsed = int((now - _moment(task["started_at"])).total_seconds())
    activity = _activity(document, events, inputs["usage"], cycles)
    running = document["state"] == "running" and inputs["active"] is not False
    if current := open_round(events) if running else None:
        current["open_seconds"] = max(int((now - _moment(current["opened_at"])).total_seconds()), 0)
    result["execution"] = {
        "state": document["state"], "cause": document["cause"], "updated_at": document["updated_at"],
        "task": task["id"], "attempt": task["attempt"], "stage": stage, "role": role,
        "agent": dict(task["agents"][role]) if role else None,
        "started_at": task["started_at"], "elapsed_seconds": _value(max(elapsed, 0), MEASURED),
        "tokens": _tokens(records), "partial": any(record.get("partial") for record in records),
        "gates": [gates[name] for name in sorted(gates)],
        "round": current,
        "recoveries": {"used": limit - task["recoveries_left"], "left": task["recoveries_left"], "limit": limit},
        "stages": {"done": done, "remaining": list(ROLES[ROLES.index(role):]) if role else []},
        "wait": dict(wait) if wait else None,
        "runner_active": inputs["active"]}
    result["last_activity"] = activity
    if document["state"] == "running":
        quiet = (now - _moment(activity["at"])).total_seconds()
        if quiet > IDLE_MINUTES * 60:
            result["idle_minutes"] = int(quiet // 60)
    return result


def _shown(value: dict) -> str:
    return NOT_INFORMED if value["origin"] == ABSENT else str(value["value"])


def _gate(gate: dict) -> str:
    reused = f" reaproveitado de {gate['reused_from'][:12]}" if gate["reused_from"] else ""
    return f"{gate['gate']} {gate['status']}{reused}{' (repetido)' if gate['repeated'] else ''}"


def _checking(check: dict) -> list[str]:
    """Lines of the check of the project before the first task."""
    lines = [f"Conferência do projeto antes da primeira tarefa · ciclo {check['cycle']}"]
    if check["state"] == opening.STOPPED:
        lines.append(f"A conferência parou · causa: {check['cause']} · nenhuma tarefa começou.")
        if check["failed"]:
            lines.append(f"Gates reprovados: {', '.join(check['failed'])}")
    elif check["state"] == opening.LOST:
        lines.append("O Runner da conferência não está ativo e não registrou o fim. Nenhuma tarefa começou.")
    elif check["state"] == opening.UNKNOWN:
        lines.append("Atividade do Runner não verificada.")
    lines.append(f"Próxima tarefa: {check['next'] or 'nenhuma elegível'}")
    if check["waiting_since"]:
        lines.append(f"Esperando a vez dos gates desde {check['waiting_since']}")
    took = f"Tempo de conferência: {check['elapsed_seconds'] // 60} min"
    if usual := check["usual"]:
        took += f" · usual {int(usual['median'] // 60)} min, de {usual['of']} conferência(s)"
    lines.append(took)
    done = " · ".join(_gate(gate) for gate in check["gates"])
    lines.append(f"Gates terminados: {done or 'nenhum'}")
    if check["pending"]:
        lines.append(f"Faltam: {', '.join(check['pending'])}")
    return lines


def text(snapshot: dict) -> str:
    """Lines of the execution, starting with those of the earlier status."""
    lines = []
    execution = snapshot["execution"]
    if execution:
        lines.append(f"Execução: {execution['state']} · {execution['task']} · etapa {execution['stage']} · "
                     f"tentativa {execution['attempt']} · atualizada em {execution['updated_at']}")
        if execution["cause"]:
            lines.append(f"Causa: {execution['cause']}")
        if execution["wait"] and execution["state"] != "running":
            lines.append(f"Retomada a partir de: {execution['wait']['resumes_at'] or 'renovação não informada'}")
        if execution["state"] == "running":
            if execution["runner_active"] is None:
                lines.append("Atividade do Runner não verificada.")
            elif not execution["runner_active"]:
                lines.append("O Runner registrado não está ativo. Continue com run --resume ou encerre com cancel.")
        agent = execution["agent"]
        if agent:
            lines.append(f"Papel: {execution['role']} · {agent['harness']} · {agent['model']} · "
                         f"esforço {agent['effort'] or DEFAULT_EFFORT}")
        else:
            lines.append("Papel: nenhum nesta etapa")
        lines.append(f"Tempo desde o início da tentativa: {execution['elapsed_seconds']['value'] // 60} min")
        tokens = " · ".join(f"{key} {_shown(value)}" for key, value in execution["tokens"].items())
        lines.append(f"Tokens da tentativa: {tokens}{' (parcial)' if execution['partial'] else ''}")
        gates = " · ".join(_gate(gate) for gate in execution["gates"])
        lines.append(f"Gates: {gates or 'nenhum registrado'}")
        if current := execution["round"]:
            name = "Confirmação do RED" if current["red"] else f"Rodada de gates {current['stage']}"
            missing = ", ".join(current["pending"]) or "nenhum, falta conferir o projeto"
            done = " · ".join(f"{gate['gate']} {gate['status']}" for gate in current["provisional"])
            lines.append(f"{name} em {current['commit'][:12]}, aberta há {current['open_seconds'] // 60} min · "
                         f"faltam: {missing}{f' · provisórios: {done}' if done else ''}")
        recoveries = execution["recoveries"]
        lines.append(f"Recuperações: usadas {recoveries['used']} · restantes {recoveries['left']} · "
                     f"limite {recoveries['limit']}")
        stages = execution["stages"]
        lines.append(f"Etapas concluídas: {', '.join(stages['done']) or 'nenhuma'} · "
                     f"restantes: {', '.join(stages['remaining']) or 'nenhuma'}")
        activity = snapshot["last_activity"]
        idle = f" · sem atividade há {snapshot['idle_minutes']} min" if snapshot["idle_minutes"] is not None else ""
        lines.append(f"Última atividade: {activity['kind']} em {activity['at']}{idle}")
    if check := snapshot["check"]:
        lines += _checking(check)
    request = snapshot["request"]
    if request:
        lines.append(f"Pedido pendente: {request['action']}, de {request['requested_at']}")
    return "\n".join(lines)


def ended(snapshot: dict) -> bool:
    """Nothing more will change: no execution, a state other than running or a recorded Runner that is gone."""
    if check := snapshot["check"]:
        return check["state"] in (opening.STOPPED, opening.LOST)
    execution = snapshot["execution"]
    return not execution or execution["state"] != "running" or execution["runner_active"] is False


def follow(read: Callable[[], dict], render: Callable[[dict], str], interval: float, *,
           key: Callable[[dict], str] | None = None, write: Callable[[str], None] = print,
           sleep: Callable[[float], None] = time.sleep) -> int:
    """Write the rendering each time its key changes and return 0 at the end of the cycle, or 130 on Ctrl-C.

    The key defaults to the rendering. An empty rendering is not written.
    """
    shown = None
    try:
        while True:
            current = read()
            seen = (key or render)(current)
            if seen != shown:
                shown = seen
                if rendered := render(current):
                    write(rendered)
            if ended(current):
                return 0
            sleep(interval)
    except KeyboardInterrupt:
        return INTERRUPTED
