"""Record numbers of each session, keep raw output on request only and mask known secrets.

Records live in the shared Git directory, outside every working tree.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, fields
import datetime
import json
import os
from pathlib import Path
import re
import stat
from typing import IO, Sequence

from providers.contract import Metrics, Waiting
from runner import prices as price_table

DIRECTORY = "flexus-runs"
# Version of the session record. Records without one predate it.
VERSION = "0.5.0"
# Keys missing from each earlier version, so that a record of that version is read with them as None.
ADDED = {"0.4.0": ("responses", "estimated_cost")}
ADDED["0.3.0"] = ("tool_output", "reads", *ADDED["0.4.0"])
ADDED["0.2.0"] = ("calls", "initial_context_tokens", "max_context_tokens", "incremental_divergence", "partial",
                  *ADDED["0.3.0"])
EVENTS = "events.jsonl"
# Every value that `result` can have in a record.
ACCEPTED = "accepted"
CHANGES_REQUESTED = "changes_requested"
HUMAN_WAIT = "human_wait"
REJECTED = "rejected"
DENIED = "denied"
FAILED = "failed"

MASK = "[MASCARADO]"
MINIMUM_SECRET = 8
SENSITIVE_NAME = re.compile(r"TOKEN|SECRET|PASSWORD|PASSWD|PASSPHRASE|CREDENTIAL|API_?KEY|PRIVATE_?KEY|ACCESS_?KEY"
                            r"|(^|_)(AUTH|AUTHORIZATION)$", re.I)
CREDENTIALS = (
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S), MASK),
    (re.compile(r"\b(?:sk-|gh[pousr]_|github_pat_|glpat-|npm_|xox[abeprs]-)[\w-]{10,}"), MASK),
    (re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|\bAIza[\w-]{35}"), MASK),
    (re.compile(r"\beyJ[\w-]{8,}\.[\w-]{8,}(?:\.[\w-]+)?"), MASK),
    (re.compile(r"(\bauthorization[\"']?\s*[:=]\s*[\"']?(?:basic|bearer|token)\s+|\bbearer\s+)[\w.~+/=-]{8,}", re.I),
     rf"\1{MASK}"),
    (re.compile(r"(://)[^/\s:@]*:[^/\s@]+(?=@)"), rf"\1{MASK}"),
    (re.compile(r"((?:api[_-]?key|token|secret|password)[\"']?\s*[:=]\s*[\"']?)[^\s\"',;]{8,}", re.I), rf"\1{MASK}"),
)


def mask(text: str) -> str:
    """Replace values of sensitive environment variables and known credential formats."""
    values = {line.strip() for name, value in os.environ.items() if SENSITIVE_NAME.search(name)
              for line in (value, *value.splitlines())}
    # A longer value may contain a shorter one.
    for value in sorted(values, key=len, reverse=True):
        if len(value) >= MINIMUM_SECRET:
            text = text.replace(value, MASK)
    for pattern, replacement in CREDENTIALS:
        text = pattern.sub(replacement, text)
    return text


class MaskedStream:
    """A terminal stream of the cycle."""

    def __init__(self, stream: IO[str]):
        self.stream = stream

    def write(self, text: str) -> int:
        self.stream.write(mask(text))
        return len(text)

    def __getattr__(self, name: str):
        return getattr(self.stream, name)


@dataclass(frozen=True)
class Record:
    task: str
    role: str
    attempt: int
    harness: str
    model: str
    # None means that the default of the harness applied.
    effort: str | None
    metrics: Metrics
    result: str
    # Why the session was not accepted, from the closed list of causes.
    cause: str | None = None
    # Reported by the harness. None means that it was not.
    renews_at: str | None = None
    limit: str | None = None
    overage: bool | None = None
    # Identity of the session. Cycle is the name of the file, stage the position of the stage in the task and session
    # the number of the handoff. Times are in UTC.
    cycle: str | None = None
    stage: int | None = None
    session: int | None = None
    session_id: str | None = None
    started_at: str | None = None
    ended_at: str | None = None
    # Configured alias and what the harness confirmed. None means that it did not.
    alias: str | None = None
    observed_model: str | None = None
    applied_effort: str | None = None
    # API-equivalent cost from runner.prices, apart from cost_usd, which the harness reports.
    estimated_cost: dict | None = None


# Every key of a record, in the order written.
KEYS = ("version", "cycle", "task", "role", "stage", "session", "session_id", "attempt", "harness", "alias", "model",
        "observed_model", "effort", "applied_effort", "started_at", "ended_at",
        *(field.name for field in fields(Metrics)), "estimated_cost", "result", "cause", "renews_at", "limit",
        "overage")
# Keys of each earlier format, without version: from 5148094, effort from 4fd0d6c and the cause from 8c8ef0c.
EARLIER = ({"task", "role", "attempt", "harness", "model", "duration_seconds", "input_tokens", "cached_input_tokens",
            "output_tokens", "cost_usd", "denials", "result"},)
EARLIER += (EARLIER[0] | {"effort"},)
EARLIER += (EARLIER[1] | {"cause", "renews_at", "limit", "overage"},)


def normalize(record: dict) -> dict:
    """Read a record of any known format. What a format lacks is None, never derived from other fields."""
    if not isinstance(record, dict):
        raise ValueError("O registro de sessão não é um objeto JSON.")
    version = record.get("version")
    if version is None and set(record) in EARLIER:
        return {**dict.fromkeys(KEYS), **record}
    if version == VERSION and set(record) == set(KEYS):
        return {key: record[key] for key in KEYS}
    if version in ADDED and set(record) == set(KEYS) - set(ADDED[version]):
        return {**dict.fromkeys(KEYS), **record}
    raise ValueError(f"Formato de registro de sessão desconhecido: versão {version!r}.")


def load(path: Path) -> list[dict]:
    """Read every record of a metrics file. Of the lines of a session, identified by cycle, task and number, only the last one counts."""
    with open(path, encoding="utf-8") as file:
        records = [normalize(json.loads(line)) for line in file if line.strip()]
    def key(record: dict) -> tuple:
        return record["cycle"], record["task"], record["session"]
    last = {key(record): index for index, record in enumerate(records)
            if record["cycle"] is not None and record["session"] is not None}
    return [record for index, record in enumerate(records) if last.get(key(record), index) == index]


def repeated_reads(records: Sequence[dict]) -> list[dict]:
    """Count, for each record, reads of a path already read with the same or another blob.

    Session counts compare with earlier reads of the same session, and task counts with sessions before it in the same
    task. Records are ordered by task and session. A record without reads has the four counts as None.
    """
    ordered = sorted(records, key=lambda record: (record["task"] or "", record["session"] or 0))
    last_of_task: dict[str, dict[str, str]] = {}
    result = []
    for record in ordered:
        counts = dict.fromkeys(("session_same", "session_changed", "task_same", "task_changed"))
        reads = record.get("reads")
        if isinstance(reads, dict):
            counts = dict.fromkeys(counts, 0)
            earlier = last_of_task.setdefault(record["task"], {})
            for path, blobs in reads.items():
                for index, blob in enumerate(blobs):
                    if index:
                        counts["session_same" if blob == blobs[index - 1] else "session_changed"] += 1
                    elif path in earlier:
                        counts["task_same" if blob == earlier[path] else "task_changed"] += 1
            for path, blobs in reads.items():
                if blobs:
                    earlier[path] = blobs[-1]
        result.append({"task": record["task"], "role": record["role"], "session": record["session"], **counts})
    return result


def describe(sessions: Sequence[Metrics]) -> str:
    """Sum what was reported. A value that no session reported is left out, and a partial sum says so."""
    parts = []
    for name, form in (("duration_seconds", "{:.1f}s"), ("input_tokens", "tokens de entrada {}"),
                       ("cached_input_tokens", "em cache {}"), ("output_tokens", "de saída {}"),
                       ("denials", "recusas {}"), ("cost_usd", "custo estimado US$ {:.4f}")):
        values = [value for value in (getattr(metrics, name) for metrics in sessions) if value is not None]
        if values:
            partial = f" ({len(values)} de {len(sessions)} sessões)" if len(values) < len(sessions) else ""
            parts.append(form.format(sum(values)) + partial)
    return " · ".join(parts) or "métricas não informadas"


class Telemetry:
    """Sessions of one cycle. Without a directory, nothing is written to disk."""

    def __init__(self, directory: Path | None = None, logs: bool = False, prices: dict | None = None):
        self.directory = directory
        self.prices = prices if prices is not None else price_table.load_table()
        self.name = f"{datetime.datetime.now():%Y%m%dT%H%M%S}-{os.getpid()}"
        self.records: list[Record] = []
        self._metrics: IO[str] | None = None
        self._log: IO[str] | None = None
        if logs and directory:
            self._log = self._open("log")
            print(f"Logs: {self._log.name}", flush=True)

    def _open(self, suffix: str) -> IO[str]:
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.directory.chmod(0o700)
        # A new file each time, so neither an existing file nor a link is followed.
        return open(self.directory / f"{self.name}.{suffix}", "x", encoding="utf-8", errors="replace",
                    opener=lambda path, flags: os.open(path, flags, 0o600))

    def log(self, title: str, text: str) -> None:
        if self._log:
            self._log.write(mask(f"### {title}\n{text.rstrip()}\n\n"))
            self._log.flush()

    def record(self, record: Record) -> None:
        self.records.append(record)
        self.progress(record)

    def progress(self, record: Record) -> None:
        """Write the consumption known so far, only to the file. A later line of the same session replaces it."""
        if self.directory:
            self._metrics = self._metrics or self._open("jsonl")
            values = asdict(record)
            values.update(values.pop("metrics"), version=VERSION, cycle=self.name)
            values["estimated_cost"] = price_table.estimate(values, self.prices)
            # One write per line, so that a stop leaves at most the last line cut.
            self._metrics.write(json.dumps({key: values[key] for key in KEYS}) + "\n")
            self._metrics.flush()

    def __enter__(self) -> Telemetry:
        return self

    def __exit__(self, kind, *_) -> None:
        if self.records:
            self._summarize(stopped=kind is not None and not issubclass(kind, Waiting))
        for file in (self._metrics, self._log):
            if file:
                file.close()

    def _summarize(self, stopped: bool) -> None:
        print("Métricas por tarefa e papel:")
        groups: dict[str, dict[str, list[Record]]] = {}
        for record in self.records:
            groups.setdefault(record.task, {}).setdefault(record.role, []).append(record)
        for task, roles in groups.items():
            for role, records in (*roles.items(), ("total", [item for items in roles.values() for item in items])):
                print(f"{task} · {role} · sessões {len(records)} · recuperações {recoveries(records)} · "
                      f"{describe([record.metrics for record in records])}")
        waits = sum(record.result == HUMAN_WAIT for record in self.records) + stopped
        print(f"Recuperações: {recoveries(self.records)} · Paradas que exigem uma pessoa: {waits}")
        for file in (self._metrics, self._log):
            if file:
                print(f"Registro: {file.name}")


class Events:
    """Transitions of the scheduled resumption of one project. The caller holds the lock of the cycle."""

    def __init__(self, directory: Path):
        self.path = directory / EVENTS

    def append(self, event: dict, at: str) -> None:
        """Write the event unless it repeats the last one. The time alone does not make a new event."""
        try:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            if self.path.parent.is_symlink():
                raise OSError(0, "o diretório é um link simbólico")
            self.path.parent.chmod(0o700)
            descriptor = os.open(self.path, os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
            with open(descriptor, "r+b", buffering=0) as file:
                if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                    raise OSError(0, "não é um arquivo regular")
                os.fchmod(descriptor, 0o600)
                content = file.readall()
                if self._last(content) == event:
                    return
                # A write cut by a crash must not swallow this event too.
                start = b"\n" if content and not content.endswith(b"\n") else b""
                file.write(start + json.dumps({"at": at, **event}).encode() + b"\n")
                os.fsync(descriptor)
        except OSError as exc:
            raise RuntimeError(f"Falha ao registrar o evento em {self.path}: {exc.strerror}.") from exc

    @staticmethod
    def _last(content: bytes) -> dict | None:
        try:
            last = json.loads(content.splitlines()[-1])
            del last["at"]
            return last
        except (IndexError, KeyError, TypeError, ValueError):
            return None


def recoveries(records: Sequence[Record]) -> int:
    return sum(record.attempt > 1 for record in records)
