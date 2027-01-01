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
import subprocess
import sys
from typing import IO, Callable, Sequence

from providers.contract import PROVIDER, QUOTA, Metrics, Waiting, cause_of
from runner.records import context_package, moments, prices as price_table, versions
from runner.records.versions import order

DIRECTORY = "flexus-runs"
# Version of the session record. Records without one predate it.
VERSION = "0.7.0"
# Keys missing from each earlier version, so that a record of that version is read with them as None.
# Derived from runner.records.versions.RECORD_HISTORY.
ADDED = {version: tuple(key for later in versions.record_versions() if order(later) > order(version)
                        for key in versions.RECORD_HISTORY[later])
         for version in reversed(versions.record_versions()) if order(version) < order(VERSION)}
EVENTS = "events.jsonl"
# Events of the cycle, apart from the session records, so that the *.jsonl glob of those does not take them.
CYCLE_EVENTS = "events.ndjson"
EVENT_VERSION = "0.19.0"
# Events of a round of gates or of a wait while it goes on. They only tell its progress, so the measures leave them out.
ROUND = ("gates_waiting", "gates_open", "gate_start", "gate_provisional", "files_waiting", "integration_waiting", "integration_open")
# Events of the lifecycle of a cycle, from 0.7.0.
LIFECYCLE = tuple(name for name, history in versions.EVENT_HISTORY.items() if next(iter(history)) == "0.7.0")
# Earlier versions declared by the history, with the events that each one lacks, by the version they appeared in.
EVENT_EARLIER = {version: tuple(sorted((name for name, history in versions.EVENT_HISTORY.items()
                                        if order(next(iter(history))) > order(version)),
                                       key=lambda name: order(next(iter(versions.EVENT_HISTORY[name])))))
                 for version in reversed(versions.event_versions()) if order(version) < order(EVENT_VERSION)}
# Purpose of a cycle, recorded in its state and in each task_start.
PURPOSES = ("implementation", "preparation", "experiment")
PURPOSE = "implementation"
# Reason of a cancellation and whether the restart that follows counts as a quality failure.
REASONS = {"quality": True, "configuration": False, "experiment": False, "scope": False, "infrastructure": False}
EVENT_COMMON = ("version", "event", "at", "cycle", "task", "role", "stage", "session", "attempt")
# Keys of each event besides the common ones. No event carries the output of a gate or an error message.
EVENT_KEYS = {name: versions.event_keys(name, EVENT_VERSION, EVENT_VERSION)[0] for name in versions.EVENT_HISTORY}
# Kinds of intervention of a person, counted from the events by interventions().
INTERVENTIONS = ("human_wait", "acceptance", "pause", "cancel", "configuration", "stop")
# Causes of a stop that wait for the provider, not for a person.
PROVIDER_WAITS = (QUOTA, PROVIDER)
# Values of result in task_end and cycle_end.
DONE = "done"
FINISHED = "finished"
STOPPED = "stopped"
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
    # API-equivalent cost from runner.records.prices, apart from cost_usd, which the harness reports.
    estimated_cost: dict | None = None


# Every key of a record, in the order written.
KEYS = ("version", "cycle", "task", "role", "stage", "session", "session_id", "attempt", "harness", "alias", "model",
        "observed_model", "effort", "applied_effort", "started_at", "ended_at",
        *(field.name for field in fields(Metrics)), "estimated_cost", "cost_difference", "result", "cause", "renews_at", "limit",
        "overage")
# Keys of each earlier format, without version, from the history in runner.records.versions.
EARLIER = versions.record_unversioned()


def runs_directory(project: Path) -> Path:
    """Directory of the records of a project, in the shared Git directory."""
    project = Path(project).resolve()
    common = Path(subprocess.run(["git", "-C", str(project), "rev-parse", "--git-common-dir"], check=True,
                                 capture_output=True, text=True).stdout.strip())
    return (common if common.is_absolute() else project / common) / DIRECTORY


def masked_workflow(workflow: dict | None) -> dict | None:
    """The recorded profile, with its free-text reason masked like any other text of the events."""
    if workflow is None or workflow.get("reason") is None:
        return workflow
    return {**workflow, "reason": mask(workflow["reason"])}


def normalize(record: dict) -> dict:
    """Read a record of any known format. What a format lacks is None, never derived from other fields."""
    if not isinstance(record, dict):
        raise ValueError("O registro de sessão não é um objeto JSON.")
    version = record.get("version")
    if version is None and set(record) in EARLIER:
        return {**dict.fromkeys(KEYS), **record}
    if version is not None and set(record) == versions.record_keys(version, VERSION):
        return {**dict.fromkeys(KEYS), **{key: record[key] for key in KEYS if key in record}}
    raise ValueError(f"Formato de registro de sessão desconhecido: versão {version!r}.")


def read_lines(path: Path, shown: str | None = None) -> list:
    """Parse each line. A last line without its line break and not valid JSON was cut by a stop: it is skipped and reported.
    The warning names the file by `shown`, when given, instead of its path, which may be private."""
    *lines, last = path.read_text(encoding="utf-8").split("\n")
    values = [json.loads(line) for line in lines if line.strip()]
    if last.strip():
        try:
            values.append(json.loads(last))
        except ValueError:
            print(f"Aviso: linha final incompleta ignorada em {path if shown is None else shown}.", file=sys.stderr, flush=True)
    return values


def load(path: Path) -> list[dict]:
    """Read every record of a metrics file. Of the lines of a session, identified by cycle, task and number, only the last one counts."""
    records = [normalize(record) for record in read_lines(path)]
    def key(record: dict) -> tuple:
        return record["cycle"], record["task"], record["session"]
    last = {key(record): index for index, record in enumerate(records)
            if record["cycle"] is not None and record["session"] is not None}
    return [record for index, record in enumerate(records) if last.get(key(record), index) == index]


def load_events(path: Path) -> list[dict]:
    """Read the events of a cycle, refusing an unknown version, event or set of keys."""
    events = read_lines(path)
    for event in events:
        name = event.get("event") if isinstance(event, dict) else None
        version = event.get("version") if isinstance(event, dict) else None
        keys = versions.event_keys(name, version, EVENT_VERSION)
        # A key added after the version of the event may appear only empty, as built from the current keys.
        later = {key for key in keys[1] if event.get(key, False) is None} if keys else set()
        if keys is None or set(event) - later != {*EVENT_COMMON, *keys[0]}:
            raise ValueError(f"Evento desconhecido em {path}: {name!r}, versão {version!r}.")
    return events


def interventions(events: Sequence[dict]) -> dict[str, int]:
    """Count by kind what needed a person. A wait for quota or provider and a resumption are not counted.

    A stop counts in a cycle without a pause or a cancellation, which already count as themselves.
    """
    counts = dict.fromkeys(INTERVENTIONS, 0)
    requested = {event.get("cycle") for event in events if event["event"] in ("pause", "cancel")}
    for event in events:
        name = event["event"]
        if name == "task_end" and event["result"] == HUMAN_WAIT:
            counts["human_wait"] += 1
        elif name == "task_end" and event["result"] == DONE and event.get("acceptance_pending"):
            counts["acceptance"] += 1
        elif name in ("pause", "cancel", "configuration"):
            counts[name] += 1
        elif (name == "cycle_end" and event["result"] == STOPPED and event["cause"] not in PROVIDER_WAITS
              and event.get("cycle") not in requested):
            counts["stop"] += 1
    return counts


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


def _moment(seconds: float | None) -> str | None:
    """UTC time of a gate run in the format of at, or None when it did not run."""
    if seconds is None:
        return None
    return datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc).strftime(moments.MOMENT)


class Telemetry:
    """Sessions of one cycle. Without a directory, nothing is written to disk."""

    def __init__(self, directory: Path | None = None, logs: bool = False, prices: dict | None = None,
                 observer: Callable[[dict], None] | None = None):
        # Receives each event of the cycle after it was written.
        self.observer = observer
        self.directory = directory
        self.prices = prices if prices is not None else price_table.load_table()
        self.name = f"{datetime.datetime.now():%Y%m%dT%H%M%S}-{os.getpid()}"
        self.records: list[Record] = []
        self._metrics: IO[str] | None = None
        self._log: IO[str] | None = None
        self._events: IO[str] | None = None
        # Events stay in memory until the cycle starts or a task opens, so that a refused command writes nothing.
        self.events: list[dict] = []
        self._written = 0
        self._context = dict.fromkeys(EVENT_COMMON[3:])
        self._open_task = False
        # A new cycle records its opening before any task.
        self._started = False
        self._ended = True
        self._code: int | None = None
        # Configuration accepted before the task is adopted, written after its resumption.
        self._configuration: dict | None = None
        if logs:
            self.logging()

    def logging(self) -> None:
        """Keep the raw output of the sessions from now on."""
        if self.directory and not self._log:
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
            values["cost_difference"] = price_table.difference(values["cost_usd"], values["estimated_cost"]["usd"])
            # One write per line, so that a stop leaves at most the last line cut.
            self._metrics.write(json.dumps({key: values[key] for key in KEYS}) + "\n")
            self._metrics.flush()

    def start(self, purpose: str, execution: str, runner: dict, queue: list[str] | None, following: str | None,
              limit: int) -> None:
        """Record that a new cycle began, after every refusal. From now on each event is written at once, without a
        task until one opens."""
        self._context = {**dict.fromkeys(EVENT_COMMON[3:]), "cycle": self.name}
        self._started = True
        self._event("cycle_start", purpose=purpose, execution=execution, runner=runner, queue=queue, next=following,
                    limit=limit)

    def begin(self, task: str, document: dict | None = None, resumed: dict | None = None,
              workflow: dict | None = None) -> None:
        """Open or adopt a task. Events kept so far, such as the gates of the initial commit, are written now.

        `document` is the recorded state of the execution, when there is one, which tells the purpose and the attempt.
        `resumed` is the record that a resumption adopted, as it was before the adoption: its stop and its wait end now.
        `workflow` is the profile selected for a new task, used when there is no recorded state.
        """
        self._context = {**dict.fromkeys(EVENT_COMMON[3:]), "cycle": self.name, "task": task}
        self._open_task, self._ended = True, False
        attempt = document["task"] if document else {}
        previous = attempt.get("previous") or {}
        reason = previous.get("reason")
        self._event("task_start", purpose=document["cycle"].get("purpose", PURPOSE) if document else PURPOSE,
                    task_attempt=attempt.get("attempt"), previous_attempt=previous.get("attempt"),
                    previous_state=previous.get("state"), reason=reason,
                    quality_failure=None if reason is None else REASONS[reason],
                    **context_package.facts(document),
                    workflow=masked_workflow(attempt.get("workflow", workflow)))
        if resumed:
            stopped = resumed["updated_at"]
            self._event("resume", previous_state=resumed["state"], cause=resumed["cause"], stopped_at=stopped)
            if wait := resumed.get("wait"):
                self._event("wait_end", cause=wait["cause"], provider=wait["provider"], started_at=stopped,
                            duration_seconds=int((moments.parse_moment(moments.now())
                                                  - moments.parse_moment(stopped)).total_seconds()))
        if self._configuration:
            self._event("configuration", **self._configuration)
            self._configuration = None

    def configuration(self, commits: list[str], roles: list[str]) -> None:
        """Keep the configuration accepted by a resumption until it adopts the task, so a refusal writes nothing."""
        self._configuration = {"commits": list(commits), "roles": list(roles)}

    def request(self, action: str, previous_state: str, document: dict) -> None:
        """Record a pause or a cancellation applied to the execution. Without an open task, it is written at once."""
        values = {"previous_state": previous_state, **({"reason": document.get("reason")} if action == "cancel" else {})}
        if self._open_task:
            self._event(action, **values)
            return
        # The request names its task only in its own event: the cycle has not opened it.
        context = self._context
        self._context = {**dict.fromkeys(EVENT_COMMON[3:]), "cycle": self.name, "task": document["task"]["id"],
                         "attempt": document["task"]["attempt"]}
        self._event(action, **values)
        self._context = context
        self._flush()

    def session(self, role: str, stage: int, session: int, attempt: int) -> None:
        """Record that a session opened and attribute the events that follow to it."""
        self._context.update(role=role, stage=stage, session=session, attempt=attempt)
        self._event("session")

    def gate(self, stage: str, commit: str, result, waiver_expires: datetime.date | None = None,
             definition: str | None = None) -> None:
        self._event("gate", commit=commit, gate=result.gate.id, gate_stage=stage, scope=result.gate.scope,
                    required=result.gate.required, status=result.status, duration_seconds=result.duration,
                    excused=result.excused, waiver_expires=waiver_expires and waiver_expires.isoformat(),
                    same_as=result.same_as, definition=definition, reused_from=result.reused_from,
                    started_at=_moment(result.started), finished_at=_moment(result.finished),
                    tests=[mask(name) for name in result.tests], repeated=result.repeated)

    def gate_wait(self, stage: str, commit: str, started_at: str, seconds: float) -> None:
        """A round of gates waited for its turn. The wait is not part of the duration of any gate."""
        self._event("gate_wait", gate_stage=stage, commit=commit, started_at=started_at,
                    duration_seconds=round(seconds, 3))

    def files_wait(self, holders: list[str], files: list[str], started_at: str, seconds: float) -> None:
        """An execution waited, after its plan, for others that use the same files."""
        self._event("files_wait", holders=holders, files=files, started_at=started_at,
                    duration_seconds=round(seconds, 3))

    def integration(self, result: str, conflicts: list[str], shared: list[str]) -> None:
        """One attempt to enter the source branch, with the files used by other executions outside the plan."""
        self._event("integration", result=result, conflicts=conflicts, shared=shared)

    def files_waiting(self, holders: list[str], files: list[str]) -> None:
        """An execution began to wait, after its plan, for others that use the same files."""
        self._event("files_waiting", holders=holders, files=files)

    def integration_waiting(self, reason: str) -> None:
        """An integration began to wait: for its turn, or for the cycle or the lock of the principal checkout."""
        self._event("integration_waiting", reason=reason)

    def integration_open(self) -> None:
        """An execution took the turn of the integrations of its repository."""
        self._event("integration_open")

    def gates_waiting(self, stage: str, commit: str) -> None:
        """A round of gates began to wait for its turn."""
        self._event("gates_waiting", gate_stage=stage, commit=commit)

    def gates_open(self, stage: str, commit: str, red: bool, gates: list[str], reused: Sequence[tuple[str, str]] = ()) -> None:
        self._event("gates_open", gate_stage=stage, commit=commit, red=red, gates=gates, reused=[name for name, _ in reused], reused_from=dict(reused))

    def gate_start(self, stage: str, commit: str, gate: str) -> None:
        self._event("gate_start", gate_stage=stage, commit=commit, gate=gate)

    def gate_provisional(self, stage: str, commit: str, gate: str, status: str, seconds: float,
                         tests: Sequence[str] = ()) -> None:
        """A gate of the open round finished. The project is checked only after the whole round."""
        self._event("gate_provisional", gate_stage=stage, commit=commit, gate=gate, status=status,
                    duration_seconds=round(seconds, 3), tests=[mask(name) for name in tests])

    def red(self, stage: str, commit: str, result, confirmed: bool) -> None:
        self._event("red", commit=commit, gate=result.gate.id, gate_stage=stage, status=result.status,
                    confirmed=confirmed, duration_seconds=result.duration)

    def recovery(self, cause: str, used: int, limit: int) -> None:
        self._event("recovery", cause=cause, used=used, limit=limit)

    def escalation(self, original: dict, used: dict, reason: str, count: int) -> None:
        """The session just opened runs with the agent of an escalation step instead of the configured one."""
        self._event("escalation", original=original, used=used, reason=reason, count=count)

    def correction(self, round: int, findings: int, review: str) -> None:
        self._event("correction", round=round, findings=findings, review=review)

    def review(self, round: int, verdict: str, counts: dict[str, dict[str, int]], handoff_version: str) -> None:
        self._event("review", round=round, verdict=verdict, handoff_version=handoff_version, **counts)

    def task_end(self, result: str, commit: str, acceptance_pending: bool = False) -> None:
        self._event("task_end", result=result, commit=commit, acceptance_pending=acceptance_pending)
        self._ended = True

    def save(self, task: str | None = None) -> None:
        """Write the events kept while no task opened, as in a promotion. Without events, no file.

        A task names them, when a resumption is refused before adopting it.
        """
        if task:
            for event in self.events[self._written:]:
                event["task"] = task
        if self.events:
            self._flush()

    def finish(self, code: int) -> None:
        self._code = code

    def _event(self, name: str, **values) -> None:
        self.events.append({"version": EVENT_VERSION, "event": name, "at": moments.now(), **self._context,
                            "cycle": self.name, **values})
        if self._open_task or self._started:
            self._flush()
        if self.observer:
            self.observer(self.events[-1])

    def _flush(self) -> None:
        if self.directory:
            self._events = self._events or self._open(CYCLE_EVENTS)
            for event in self.events[self._written:]:
                # One write per line, so that a stop leaves at most the last line cut.
                self._events.write(json.dumps(event) + "\n")
            self._events.flush()
        self._written = len(self.events)

    def __enter__(self) -> Telemetry:
        return self

    def __exit__(self, kind, error=None, *_) -> None:
        if self._open_task or self._started:
            try:
                if isinstance(error, Waiting):
                    self._event("wait", cause=error.cause, provider=error.provider, resumes_at=error.resumes_at,
                                count=error.count)
                if kind is not None and not self._ended:
                    self._event("interruption", cause=cause_of(error))
                if kind is None:
                    self._event("cycle_end", result=FINISHED, code=self._code, cause=None)
                else:
                    self._event("cycle_end", result=STOPPED, code=None, cause=cause_of(error))
            except OSError as exc:
                # The original error matters more than its record.
                print(f"Aviso: falha ao registrar o fim do ciclo: {exc.strerror}.", file=sys.stderr, flush=True)
            # The cycle ends once. A later call only prints the summary.
            self._open_task = self._started = False
        if self.records:
            self._summarize()
        for file in (self._metrics, self._log, self._events):
            if file:
                file.close()

    def _summarize(self) -> None:
        print("Métricas por tarefa e papel:")
        groups: dict[str, dict[str, list[Record]]] = {}
        for record in self.records:
            groups.setdefault(record.task, {}).setdefault(record.role, []).append(record)
        for task, roles in groups.items():
            for role, records in (*roles.items(), ("total", [item for items in roles.values() for item in items])):
                print(f"{task} · {role} · sessões {len(records)} · recuperações {recoveries(records)} · "
                      f"{describe([record.metrics for record in records])}")
        counts = interventions(self.events)
        kinds = ", ".join(f"{kind} {count}" for kind, count in counts.items() if count)
        print(f"Recuperações: {recoveries(self.records)} · Paradas que exigem uma pessoa: {sum(counts.values())}"
              + (f" ({kinds})" if kinds else ""))
        for file in (self._metrics, self._log, self._events):
            if file:
                print(f"Registro: {file.name}")


class Events:
    """A private log of one project, by default the transitions of the scheduled resumption.

    The caller holds the lock of the cycle.
    """

    def __init__(self, directory: Path, name: str = EVENTS, *, repeats: bool = False):
        self.path = directory / name
        self.repeats = repeats

    def append(self, event: dict, at: str) -> bool:
        """Write the event and tell whether it did. Without repeats, one equal to the last is not written again.

        The time alone does not make a new event.
        """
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
                if not self.repeats and self._last(content, event) == event:
                    return False
                # A write cut by a crash must not swallow this event too.
                start = b"\n" if content and not content.endswith(b"\n") else b""
                file.write(start + json.dumps({"at": at, **event}).encode() + b"\n")
                os.fsync(descriptor)
                return True
        except OSError as exc:
            raise RuntimeError(f"Falha ao registrar o evento em {self.path}: {exc.strerror}.") from exc

    @staticmethod
    def _last(content: bytes, event: dict) -> dict | None:
        """The last event of the same attempt, since other executions of the project write between two of them."""
        try:
            for line in reversed(content.splitlines()):
                last = json.loads(line)
                del last["at"]
                if (last.get("task"), last.get("attempt")) == (event.get("task"), event.get("attempt")):
                    return last
        except (AttributeError, KeyError, TypeError, ValueError):
            pass
        return None


def recoveries(records: Sequence[Record]) -> int:
    return sum(record.attempt > 1 for record in records)
