"""Keep what a person adds beside the Runner's records: supervision responses and annotations of old cycles.

`supervision` imports, from a Claude Code transcript given by the person, the responses inside a window. Only time,
model, tokens and message.id are read. `annotate` classifies the attempt of a task in a cycle without task_start.
The command `seen` of the runtime marks the effects without return of a task that the person has checked.
The original records and events are never changed.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

from providers.claude_code import supervisor_responses
from providers.contract import TOKEN_CATEGORIES
from runner.records import refusal_report, telemetry

SUPERVISION = "supervision.ndjson"
ANNOTATIONS = "annotations.ndjson"
SEEN = "seen.ndjson"
VERSION = "0.1.0"
SUPERVISION_KEYS = ("version", "task", "from", "to", "response", "at", "model", *TOKEN_CATEGORIES,
                    "cache_write_5m_tokens", "cache_write_1h_tokens")
ANNOTATION_KEYS = ("version", "cycle", "task", "purpose", "task_attempt", "previous_attempt", "reason",
                   "quality_failure")
SEEN_KEYS = ("version", "at", "cycle", "task", "refusal")
TASK = re.compile(r"T\d{3}")
CYCLE = re.compile(r"\d{8}T\d{6}-\d+")


def _utc(moment: datetime.datetime) -> str:
    return moment.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _moment(value: str) -> datetime.datetime:
    try:
        moment = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(f"Horário inválido: {value!r}.") from None
    if moment.tzinfo is None:
        raise ValueError(f"O horário {value!r} não tem fuso.")
    return moment


def _task(value: str) -> str:
    if not TASK.fullmatch(value):
        raise ValueError(f"Tarefa fora do formato Txxx: {value!r}.")
    return value


def _load(path: Path, keys: tuple) -> list[dict]:
    if not path.is_file():
        return []
    lines = telemetry.read_lines(path)
    for line in lines:
        if not isinstance(line, dict) or line.get("version") != VERSION or set(line) != set(keys):
            raise ValueError(f"Linha de formato desconhecido em {path.name}.")
    return lines


def load_supervision(path: Path) -> list[dict]:
    """Read the imported responses, refusing an unknown version or set of keys."""
    return _load(Path(path), SUPERVISION_KEYS)


def load_annotations(path: Path) -> list[dict]:
    """Read the annotations, keeping only the last one of each cycle and task."""
    last = {(line["cycle"], line["task"]): line for line in _load(Path(path), ANNOTATION_KEYS)}
    return list(last.values())


def load_seen(path: Path) -> list[dict]:
    """Read what the person marked as seen: the refusal of a task in a cycle."""
    return _load(Path(path), SEEN_KEYS)


def _append(path: Path, lines: list[dict]) -> None:
    """Append every line in one write, with the care of telemetry.Events.append."""
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if path.parent.is_symlink():
            raise OSError(0, "o diretório é um link simbólico")
        path.parent.chmod(0o700)
        descriptor = os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        with open(descriptor, "r+b", buffering=0) as file:
            if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                raise OSError(0, "não é um arquivo regular")
            os.fchmod(descriptor, 0o600)
            content = file.readall()
            start = b"\n" if content and not content.endswith(b"\n") else b""
            file.write(start + b"".join(json.dumps(line).encode() + b"\n" for line in lines))
            os.fsync(descriptor)
    except OSError as exc:
        raise RuntimeError(f"Falha ao gravar {path.name}: {exc.strerror}.") from exc


def import_supervision(project: Path, transcript: Path, task: str, start: str, end: str) -> dict[str, int]:
    """Append the responses of the window not yet imported. Return the counts shown to the person."""
    task, first, last = _task(task), _moment(start), _moment(end)
    if first >= last:
        raise ValueError("O intervalo está vazio ou invertido.")
    transcript = Path(transcript)
    if not transcript.is_file():
        raise ValueError("A transcrição indicada não existe ou não é um arquivo.")
    runs = telemetry.runs_directory(project)
    lines = telemetry.read_lines(transcript, shown="a transcrição")
    responses = supervisor_responses(lines)
    assistant = [line for line in lines if isinstance(line, dict) and line.get("type") == "assistant"]
    discarded = sum(1 for line in assistant
                    if not isinstance(line.get("message"), dict) or not isinstance(line["message"].get("id"), str)
                    or line["message"]["id"] not in responses)
    path = runs / SUPERVISION
    known = {line["response"] for line in load_supervision(path)}
    inside = {identity: response for identity, response in responses.items() if first <= response["at"] < last}
    new = [{"version": VERSION, "task": task, "from": _utc(first), "to": _utc(last), "response": identity,
            **response, "at": _utc(response["at"])}
           for identity, response in sorted(inside.items(), key=lambda item: item[1]["at"]) if identity not in known]
    if new:
        _append(path, [{key: line[key] for key in SUPERVISION_KEYS} for line in new])
    return {"importadas": len(new), "já importadas": len(inside) - len(new),
            "fora do intervalo": len(responses) - len(inside), "linhas descartadas": discarded}


def annotate(project: Path, cycle: str, task: str, attempt: int, previous: int | None, reason: str | None,
             purpose: str = telemetry.PURPOSE) -> bool:
    """Append the annotation unless it repeats the last one of the same cycle and task. Return whether it was written."""
    task = _task(task)
    if not CYCLE.fullmatch(cycle):
        raise ValueError(f"Ciclo fora do formato: {cycle!r}.")
    if purpose not in telemetry.PURPOSES:
        raise ValueError(f"Finalidade desconhecida: {purpose!r}.")
    if (previous is None) != (reason is None):
        raise ValueError("--previous-attempt e --reason vão juntos.")
    if reason is not None and reason not in telemetry.REASONS:
        raise ValueError(f"Motivo fora da lista: {reason!r}.")
    if attempt < 1 or (previous is not None and not 1 <= previous < attempt):
        raise ValueError("A tentativa deve ser positiva e maior que a anterior.")
    runs = telemetry.runs_directory(project)
    records = runs / f"{cycle}.jsonl"
    if not records.is_file() or not any(record["task"] == task for record in telemetry.load(records)):
        raise ValueError(f"O ciclo {cycle} não tem registro da tarefa {task}.")
    events = runs / f"{cycle}.{telemetry.CYCLE_EVENTS}"
    if events.is_file() and any(event["event"] == "task_start" and event["task"] == task
                                for event in telemetry.load_events(events)):
        raise ValueError(f"O ciclo {cycle} já tem task_start da tarefa {task}.")
    line = {"version": VERSION, "cycle": cycle, "task": task, "purpose": purpose, "task_attempt": attempt,
            "previous_attempt": previous, "reason": reason,
            "quality_failure": telemetry.REASONS[reason] if reason is not None else None}
    path = runs / ANNOTATIONS
    if line in load_annotations(path):
        return False
    _append(path, [line])
    return True


def see(project: Path, task: str) -> list[dict]:
    """Mark the effects without return of the task as seen and return them. Without any, nothing is written."""
    task, runs = _task(task), telemetry.runs_directory(project)
    events = [event for path in sorted(runs.glob("*." + telemetry.CYCLE_EVENTS)) for event in telemetry.load_events(path)]
    found = [row for row in refusal_report.unseen(events, load_seen(runs / SEEN)) if row["task"] == task]
    if found:
        at = _utc(datetime.datetime.now(datetime.timezone.utc))
        _append(runs / SEEN, [{"version": VERSION, "at": at, **{key: row[key] for key in SEEN_KEYS[2:]}}
                              for row in found])
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m runner.ledger", description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    supervision = commands.add_parser("supervision")
    supervision.add_argument("--project-dir", type=Path, required=True)
    supervision.add_argument("--transcript", type=Path, required=True)
    supervision.add_argument("--task", required=True)
    supervision.add_argument("--from", dest="start", required=True)
    supervision.add_argument("--to", dest="end", required=True)
    annotation = commands.add_parser("annotate")
    annotation.add_argument("--project-dir", type=Path, required=True)
    annotation.add_argument("--cycle", required=True)
    annotation.add_argument("--task", required=True)
    annotation.add_argument("--attempt", type=int, required=True)
    annotation.add_argument("--previous-attempt", type=int)
    annotation.add_argument("--reason")
    annotation.add_argument("--purpose", default=telemetry.PURPOSE)
    options = parser.parse_args(argv)
    try:
        if options.command == "supervision":
            counts = import_supervision(options.project_dir, options.transcript, options.task, options.start,
                                        options.end)
            print(" · ".join(f"{name}: {count}" for name, count in counts.items()))
        else:
            written = annotate(options.project_dir, options.cycle, options.task, options.attempt,
                               options.previous_attempt, options.reason, options.purpose)
            print("Anotação gravada." if written else "Anotação igual à última; nada gravado.")
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
