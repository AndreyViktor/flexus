"""Run one fresh agent session behind a harness-neutral contract."""
from __future__ import annotations

import ctypes
from dataclasses import dataclass, fields
import datetime
import errno
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from typing import Callable

from . import refusals, tools

# Receives the metrics known so far, whenever the incremental sum changes.
Progress = Callable[["Metrics"], None]
# Receives the event kind ("started", "message", "warning", "stderr" or "overage") and its text, if any.
Report = Callable[[str, str], None]


@dataclass(frozen=True)
class Metrics:
    """Input tokens include cached ones. None marks a value the harness does not report."""
    duration_seconds: float | None = None
    input_tokens: int | None = None
    cached_input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: float | None = None
    denials: int | None = None
    # Input split by category. Uncached, cache write and cache read add up to input_tokens.
    uncached_input_tokens: int | None = None
    cache_write_tokens: int | None = None
    cache_read_tokens: int | None = None
    # Cache writes by validity, when the harness reports it.
    cache_write_5m_tokens: int | None = None
    cache_write_1h_tokens: int | None = None
    # Model name to its TOKEN_CATEGORIES, as the harness reported them.
    models: dict[str, dict[str, int]] | None = None
    # Responses of the model, each counted once, and the context of the main session, from the usage of each response.
    calls: int | None = None
    initial_context_tokens: int | None = None
    max_context_tokens: int | None = None
    # Total of the harness minus the incremental sum, by token category, for the categories that differ.
    incremental_divergence: dict[str, int] | None = None
    # True when the tokens are the incremental sum, without the total of the harness. None without any token. The
    # output of that sum is the final count of each response, or the last known usage of one still in progress.
    partial: bool | None = None
    # Tool output of the main session by class of providers.tools.CLASSES: {"calls": n, "chars": n}.
    tool_output: dict[str, dict[str, int]] | None = None
    # Tracked file read, relative to the project, to the blob ID of each read, in order.
    reads: dict[str, list[str]] | None = None
    # For each read of reads, the [first, last] lines that it showed, or None when they cannot be known.
    read_lines: dict[str, list] | None = None
    # Each response once, in order of arrival: [model, uncached, cache write, cache read, output]. None without them.
    # The output is the final count of the message, or null when the harness did not report it.
    responses: list[list] | None = None
    # Refused permissions of the session: tool, by, action, why, paths and repeated. None when a detail is missing.
    refusals: list[dict] | None = None


# Token categories of each model in Metrics.models.
TOKEN_CATEGORIES = ("uncached_input_tokens", "cache_write_tokens", "cache_read_tokens", "output_tokens")
# A model name comes from the harness. Any other form stays out of the records.
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@\[\]-]{0,127}")


def model_name(value: object) -> str | None:
    return value if isinstance(value, str) and MODEL.fullmatch(value) else None


# Why a cycle stopped. The list is closed, and the schema of the execution state repeats it.
CAUSES = (QUOTA, PROVIDER, DELIVERY, CONFIGURATION, PERMISSION, SECURITY, HUMAN, NO_PROGRESS, INTERRUPTED, UNKNOWN,
          MODEL_ACCESS) = ("quota", "provider", "delivery", "configuration", "permission", "security", "human", "no_progress",
                           "interrupted", "unknown", "model_access")


def cause_of(error: BaseException) -> str:
    """Read the cause that an exception declares. Anything absent or outside the list is unknown."""
    if isinstance(error, KeyboardInterrupt):
        return INTERRUPTED
    cause = getattr(error, "cause", None)
    return cause if cause in CAUSES else UNKNOWN


@dataclass(frozen=True)
class Interruption:
    """Why a session failed. The renewal is in UTC, and the limit comes from a list of the adapter."""
    cause: str = UNKNOWN
    renews_at: str | None = None
    limit: str | None = None


class HarnessError(RuntimeError):
    """The harness is unavailable or its session did not finish successfully."""

    # What is known about a session that started and failed.
    metrics = Metrics()
    overage: bool | None = None
    observed_model: str | None = None

    def __init__(self, message: str, cause: str = UNKNOWN, *, renews_at: str | None = None, limit: str | None = None):
        super().__init__(message)
        self.cause = cause
        self.renews_at = renews_at
        self.limit = limit


class Waiting(RuntimeError):
    """The provider has no quota or is unavailable. The cycle ends and a resumption continues it later.

    Resumes_at is None when the harness did not report the renewal. Count includes the earlier waits in a row with the
    same cause.
    """

    def __init__(self, message: str, cause: str, provider: str, resumes_at: str | None, count: int):
        super().__init__(message)
        self.cause = cause
        self.provider = provider
        self.resumes_at = resumes_at
        self.count = count


@dataclass(frozen=True)
class Session:
    """Overage tells whether the session used paid extra usage. None means that the harness did not report it."""
    id: str
    metrics: Metrics
    overage: bool | None = None
    # The model that the harness confirmed. None means that it did not.
    observed_model: str | None = None


def now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def renewal(moment: datetime.datetime) -> str | None:
    """Normalize a renewal time to UTC. A time that has passed says nothing about the next attempt."""
    moment = moment.astimezone(datetime.timezone.utc)
    return f"{moment:%Y-%m-%dT%H:%M:%SZ}" if moment > now() else None


def _refusal(item: object) -> bool:
    """Only values of closed lists and paths inside the project."""
    return (isinstance(item, dict) and item.get("tool") in (*refusals.TOOLS, "other")
            and item.get("by") in (*refusals.REASONS, None) and item.get("action") in refusals.ACTIONS
            and item.get("why") in (*refusals.WHY, None)
            and type(item.get("repeated")) is bool and isinstance(item.get("paths"), list)
            and all(isinstance(path, str) and not Path(path).is_absolute() and ".." not in Path(path).parts
                    for path in item["paths"]))


class Transcript:
    """Accumulate one session from the JSON events of a harness."""

    def __init__(self, cwd: Path, model: str, report: Report):
        self.cwd = cwd
        self.model = model
        self.report = report
        self.session_id: str | None = None
        self.completed = False
        self.error: str | None = None
        self.metrics: dict = {}
        self.overage: bool | None = None
        self.observed_model: str | None = None
        # Last usage of each response by message ID: model, TOKEN_CATEGORIES and whether it is of the main session.
        self.usage: dict[str, tuple[str | None, dict[str, int], bool]] = {}
        # Final output count of each response by message ID, when the harness reports it.
        self.final: dict[str, int] = {}
        self.progress: Callable[[], None] = lambda: None
        self.tools: dict[str, dict[str, int]] = {}
        self.files = tools.Reads(cwd)

    def tool(self, kind: str, chars: int) -> None:
        total = self.tools.setdefault(kind if kind in tools.CLASSES else tools.OTHER, {"calls": 0, "chars": 0})
        total["calls"] += 1
        total["chars"] += chars

    def start(self, session_id: str) -> None:
        if self.session_id is None:
            self.session_id = session_id
            self.report("started", session_id)

    def read(self, event: dict) -> None:
        raise NotImplementedError

    def interruption(self) -> Interruption:
        """Classify a session that failed, from what the harness reported about its own error."""
        return Interruption()

    def measure(self, duration: float) -> Metrics:
        """Keep only numbers, so that no text of a session reaches the metrics."""
        known = {field.name for field in fields(Metrics)} - {"models", "incremental_divergence", "partial",
                                                              "tool_output", "reads", "read_lines",
                                                              "responses",
                                                              "refusals"}
        values = {name: value for name, value in self.metrics.items() if name in known and type(value) in (int, float)}
        models = self.metrics.get("models")
        if isinstance(models, dict):
            values["models"] = {name: {key: usage[key] for key in TOKEN_CATEGORIES if type(usage.get(key)) is int}
                                for name, usage in models.items() if model_name(name) and isinstance(usage, dict)}
        reported = any(type(values.get(key)) is int for key in TOKEN_CATEGORIES)
        # The output of each response is its final count, or the last known usage while it has none.
        known_usage = {identity: (model, {**usage, **({TOKEN_CATEGORIES[3]: self.final[identity]} if identity in self.final else {})},
                                  main) for identity, (model, usage, main) in self.usage.items()}
        if self.usage:
            sums = {key: sum(usage[key] for _, usage, _ in known_usage.values()) for key in TOKEN_CATEGORIES}
            contexts = [sum(usage[key] for key in TOKEN_CATEGORIES[:3]) for _, usage, main in self.usage.values()
                        if main]
            values.update(calls=len(self.usage), initial_context_tokens=contexts[0] if contexts else None,
                          max_context_tokens=max(contexts) if contexts else None)
            if reported:
                values["incremental_divergence"] = {key: values[key] - sums[key] for key in TOKEN_CATEGORIES
                                                    if type(values.get(key)) is int and values[key] != sums[key]}
            else:
                by_model: dict[str, dict[str, int]] = {}
                for model, usage, _ in known_usage.values():
                    if model_name(model):
                        total = by_model.setdefault(model, dict.fromkeys(TOKEN_CATEGORIES, 0))
                        for key in TOKEN_CATEGORIES:
                            total[key] += usage[key]
                values.update(sums, models=by_model, cached_input_tokens=sums["cache_read_tokens"],
                              input_tokens=sum(sums[key] for key in TOKEN_CATEGORIES[:3]))
        values["tool_output"] = {kind: {key: total[key] for key in ("calls", "chars")}
                                 for kind, total in self.tools.items() if kind in tools.CLASSES
                                 and all(type(total.get(key)) is int for key in ("calls", "chars"))}
        values["reads"], values["read_lines"] = self.files.kept()
        found = self.metrics.get("refusals")
        if isinstance(found, list) and all(map(_refusal, found)):
            values["refusals"] = [{key: item.get(key) for key in ("tool", "by", "action", "why", "paths", "repeated")}
                                  for item in found]
        if self.usage:
            # Without a final count, the output of a response is null, never its initial usage.
            values["responses"] = [[model, *(usage[key] for key in TOKEN_CATEGORIES[:3]), self.final.get(identity)]
                                   for identity, (model, usage, _) in self.usage.items()
                                   if model_name(model) and all(type(usage[key]) is int for key in TOKEN_CATEGORIES)]
        values["partial"] = False if reported else True if self.usage else None
        return Metrics(duration, **values)


class Harness:
    name: str
    label: str
    executable: str
    help_command: tuple[str, ...]
    # Help tokens required by command(). A missing one prevents the launch.
    capabilities: tuple[str, ...]
    models: dict[str, str]
    # Start of an explicit version of this harness in the configuration.
    prefix: str
    # Versions checked with the CLI and the efforts that it really applies. Without any effort, the Runner cannot use the
    # version. One that is not here is accepted without the check, so that a new model does not wait for a promotion.
    versions: dict[str, tuple[str, ...]] = {}
    # Model and effort of each review when the project declares no model for it. Without a pair, the alias applies.
    reviews: dict[str, tuple[str, str]] = {}
    transcript: type[Transcript]
    # Programs that the sandbox needs on Linux, each with the package that installs it.
    linux_sandbox: tuple[tuple[str, str], ...] = ()

    def command(self, model: str, effort: str | None = None) -> list[str]:
        """Build the launch command. Without an effort, the CLI applies its own default."""
        raise NotImplementedError

    def environment(self) -> dict[str, str]:
        return dict(os.environ)

    def check(self) -> None:
        if not shutil.which(self.executable):
            raise HarnessError(f"{self.label} CLI não encontrado no PATH; instale e autentique primeiro.",
                               CONFIGURATION)
        result = subprocess.run([self.executable, *self.help_command], text=True, encoding="utf-8",
                                capture_output=True, check=False, env=self.environment())
        missing = [item for item in self.capabilities if item not in result.stdout]
        if result.returncode or missing:
            raise HarnessError(
                f"O Runner requer {self.label} CLI com suporte a {', '.join(missing or self.capabilities)}. "
                "Nenhuma tarefa foi iniciada; não há fallback sem sandbox.", CONFIGURATION
            )

    def launch(self, prompt: str, cwd: Path, model: str, report: Report, effort: str | None = None, *,
               lease: int | None = None, identify: Callable[[int], None] | None = None,
               progress: Progress | None = None) -> Session:
        transcript = self.transcript(cwd, model, report)
        started = time.monotonic()
        if progress is not None:
            transcript.progress = lambda: progress(transcript.measure(time.monotonic() - started))
        try:
            self._run(prompt, transcript, effort, lease, identify)
        except HarnessError as exc:
            exc.metrics = transcript.measure(time.monotonic() - started)
            exc.overage = transcript.overage
            exc.observed_model = transcript.observed_model
            raise
        return Session(transcript.session_id, transcript.measure(time.monotonic() - started), transcript.overage,
                       transcript.observed_model)

    def _run(self, prompt: str, transcript: Transcript, effort: str | None, lease: int | None,
             identify: Callable[[int], None] | None) -> None:
        # Anonymous files avoid a pipe deadlock while the harness already emits events.
        with tempfile.TemporaryFile("w+", encoding="utf-8") as stdin, tempfile.TemporaryFile() as stderr:
            stdin.write(prompt)
            stdin.seek(0)
            received = []
            handlers = {}
            process = None
            try:
                # Defer interruption until Popen gives us a child we can stop and reap.
                if lease is not None:
                    for kind in (signal.SIGINT, signal.SIGTERM):
                        handlers[kind] = signal.signal(kind, lambda signum, _: received.append(signum))
                try:
                    process = subprocess.Popen(self.command(transcript.model, effort), cwd=transcript.cwd,
                                               env=self.environment(), stdin=stdin, stdout=subprocess.PIPE,
                                               stderr=stderr, text=True, encoding="utf-8", errors="replace",
                                               start_new_session=True,
                                               pass_fds=() if lease is None else (lease,))
                except OSError as exc:
                    raise HarnessError(f"{self.label} não iniciou: {exc}", CONFIGURATION) from exc
                finally:
                    for kind, handler in handlers.items():
                        signal.signal(kind, handler)
                if received:
                    signal.raise_signal(received[0])
                if identify is not None:
                    identify(process.pid)
                for line in process.stdout:
                    self._read(transcript, line)
                code = process.wait()
            except BaseException:
                if process is not None:
                    stop(process)
                raise
            finally:
                if process is not None:
                    process.stdout.close()
                stderr.seek(0)
                diagnostics = stderr.read().decode("utf-8", errors="replace").strip()
                if diagnostics:
                    transcript.report("stderr", diagnostics)
        # A CLI that fails before its first event explains the cause only in stderr.
        cause = transcript.error or diagnostics[diagnostics.rfind("\n") + 1:]
        detail = f" Último erro informado: {cause}" if cause else ""
        if code:
            message = f"{self.label} terminou com erro ({code}).{detail}"
        elif not transcript.completed or transcript.session_id is None:
            message = f"{self.label} encerrou sem confirmar a sessão e o resultado.{detail}"
        else:
            return
        found = transcript.interruption()
        raise HarnessError(message, found.cause, renews_at=found.renews_at, limit=found.limit)

    def _read(self, transcript: Transcript, line: str) -> None:
        try:
            event = json.loads(line)
        except ValueError:
            return
        if not isinstance(event, dict):
            return
        try:
            transcript.read(event)
        except (KeyError, TypeError, AttributeError) as exc:
            raise HarnessError(f"{self.label} emitiu um evento {event.get('type')!r} fora do contrato.") from exc


def stop(process: subprocess.Popen) -> None:
    group = process.pid
    deadline = time.monotonic() + 10
    # Keep the launcher unreaped during cleanup so its PID cannot be reused
    # as a group ID while we wait for live descendants.
    for kind in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(group, kind)
        except ProcessLookupError:
            break
        except PermissionError:
            # macOS can return EPERM for a group whose only members are zombies.
            if group_active(group):
                raise
            break
        while group_active(group):
            if kind == signal.SIGTERM and time.monotonic() >= deadline:
                break
            time.sleep(0.05)
        else:
            break
    process.wait()


def group_active(group: int) -> bool:
    if sys.platform == "darwin":
        libproc = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
        proc_pgrp_only, proc_pidtbsdinfo, zombie = 2, 3, 5
        size = libproc.proc_listpids(proc_pgrp_only, group, None, 0)
        while True:
            if size <= 0:
                return False
            pids = (ctypes.c_int * (size // ctypes.sizeof(ctypes.c_int) + 1))()
            count = libproc.proc_listpids(proc_pgrp_only, group, pids, ctypes.sizeof(pids))
            if count < 0:
                raise OSError(ctypes.get_errno(), "proc_listpids")
            if count < ctypes.sizeof(pids):
                break
            size *= 2
        # proc_bsdinfo exposes the status at byte 4, including for zombies.
        info = (ctypes.c_uint32 * 34)()
        for pid in pids[:count // ctypes.sizeof(ctypes.c_int)]:
            size = libproc.proc_pidinfo(pid, proc_pidtbsdinfo, ctypes.c_uint64(0), info, ctypes.sizeof(info))
            if size == ctypes.sizeof(info):
                if info[1] != zombie:
                    return True
            elif ctypes.get_errno() != errno.ESRCH:
                raise OSError(ctypes.get_errno(), "proc_pidinfo")
        return False
    for stat in Path("/proc").glob("[0-9]*/stat"):
        try:
            status, _, pgid, *_ = stat.read_text(errors="replace").rsplit(")", 1)[1].split()
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue
        if int(pgid) == group and status != "Z":
            return True
    return False
