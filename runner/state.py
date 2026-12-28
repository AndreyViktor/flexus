"""Keep the position of one cycle on disk, so an interruption does not lose what was already accepted.

The file guides a later resumption. Git and the gates prove what was delivered. It holds commits, paths and values of
closed lists, never text of a session.
"""
from __future__ import annotations

import contextlib
import copy
import ctypes
import datetime
import errno
import json
import os
from pathlib import Path
import re
import stat
import struct
import sys
from typing import Callable

from jsonschema import Draft202012Validator

from flexus_config.configuration import ConfigError, unique_json_object, validate
from providers.contract import HUMAN, INTERRUPTED, PROVIDER, QUOTA, Waiting, cause_of, group_active
from runner.telemetry import mask

DIRECTORY = "flexus-state"
CURRENT = "current.json"
REQUEST = "request.json"
VERSION = "0.1.0"
SCHEMA = Path(__file__).resolve().parents[1] / "schemas/execution-0.1.0.schema.json"
# Stages that follow the roles.
VERIFICATION, DONE, HUMAN_WAIT = "verification", "done", "human_wait"
# States of a cycle that nothing continues.
ENDED = ("finished", "cancelled")
# States of a cycle that waits for its provider, by cause.
WAITING = {QUOTA: "waiting_quota", PROVIDER: "waiting_provider"}
# What a person may request while a cycle holds the lock, and the state that each request leads to.
PAUSE, CANCEL = "pause", "cancel"
REQUESTED = {PAUSE: "paused", CANCEL: "cancelled"}
MOMENT = "%Y-%m-%dT%H:%M:%SZ"
# Fields of `cycle` that each task moves forward. The others stay the same until the end.
PROGRESS = ("selection", "queue", "limit", "started")
SESSION_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")


class StateError(RuntimeError):
    """The state cannot be trusted or written. No session follows."""


def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime(MOMENT)


def parse_moment(text: str) -> datetime.datetime:
    """The schema checks the format, which still admits dates that do not exist."""
    try:
        return datetime.datetime.strptime(text, MOMENT)
    except ValueError:
        raise StateError(f"Estado da execução recusado: horário inválido {text}. O arquivo foi preservado.") from None


def later(minutes: int, since: str | None = None) -> str:
    return (parse_moment(since or now()) + datetime.timedelta(minutes=minutes)).strftime(MOMENT)


def process_identity(pid: int) -> str | None:
    """Read a live process' start identity. A zombie cannot continue a harness session."""
    proc = Path(f"/proc/{pid}/stat")
    if os.path.isdir("/proc/self"):
        try:
            fields = proc.read_text(errors="replace").rsplit(")", 1)[1].split()
        except (FileNotFoundError, ProcessLookupError):
            return None
        if fields[0] == "Z":
            return None
        boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        return f"{boot}:{fields[19]}"
    if sys.platform == "darwin":
        # Darwin's proc_bsdinfo ABI: status at byte 4 and two uint64 start fields at byte 120.
        proc_bsdinfo = ctypes.create_string_buffer(136)
        libproc = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
        proc_pidtbsdinfo = 3
        size = libproc.proc_pidinfo(pid, proc_pidtbsdinfo, ctypes.c_uint64(0), proc_bsdinfo, len(proc_bsdinfo))
        if size == 0 and ctypes.get_errno() == errno.ESRCH:
            return None
        if size == len(proc_bsdinfo):
            status, = struct.unpack_from("=I", proc_bsdinfo, 4)
            if status == 5:  # SZOMB
                return None
            seconds, microseconds = struct.unpack_from("=QQ", proc_bsdinfo, 120)
            return f"{seconds}:{microseconds}"
    raise StateError(f"Não foi possível verificar a identidade do processo {pid}.")


def current_process() -> dict:
    """Identify this process, to tell later whether it still runs."""
    return {"pid": os.getpid(), "identity": process_identity(os.getpid())}


def recorded_process_active(process: dict | None) -> bool:
    """Tell whether a recorded process is still the one running."""
    return bool(process) and process_identity(process["pid"]) == process["identity"]


def require_idle(document: dict, refusal: str) -> None:
    """Refuse while the recorded session has any live process, even when its first one has ended.

    A PID with another identity was reused, which the system allows only after the whole group ended.
    """
    process = document["task"].get("process")
    if process and (recorded_process_active(process)
                    or process_identity(process["pid"]) is None and group_active(process["pid"])):
        raise StateError(f"{refusal}: o harness registrado (PID {process['pid']}) continua ativo.")


def settle(document: dict, action: str, reason: str | None = None) -> bool:
    """Apply a request to a document and tell whether it changed. A pause never replaces an end or an error."""
    if document["state"] in ENDED or (action == PAUSE and document["state"] not in ("running", *WAITING.values())):
        return False
    document["state"] = REQUESTED[action]
    if action == CANCEL and reason:
        document["reason"] = reason
    document.pop("runner", None)
    return True


def fixed_cycle(document: dict) -> dict:
    """Return what a resumed cycle keeps from the record, apart from its progress."""
    return {name: value for name, value in document["cycle"].items() if name not in PROGRESS}


def sync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


class Execution:
    """State of one cycle. Without a directory, nothing is recorded.

    `cycle` holds the facts that stay the same until the end and `agents` describes each role. Nothing on disk changes
    before begin(), adopt() or finish_concluded(), so a run that opens no task and resumes none preserves the state of
    an earlier interruption. `adopting` runs right before adopt() writes, and its failure prevents the adoption.
    `settled` receives the action, the previous state and the document each time a request changes it, before the write.
    """

    def __init__(self, directory: Path | None = None, cycle: dict | None = None, agents: dict | None = None,
                 adopting: Callable[[], None] | None = None, *,
                 settled: Callable[[str, str, dict], None] | None = None, claims=None):
        # executions.Claims of this execution, which names its refs and keeps a task out of two executions.
        self.claims = claims
        self.refs = claims.refs if claims else None
        self.directory = directory
        self.adopting = adopting
        self.settled = settled
        self.cycle = cycle or {}
        self.agents = agents or {}
        self.document: dict | None = None
        schema = json.loads(SCHEMA.read_text(encoding="utf-8")) if directory else None
        self.validator = Draft202012Validator(schema) if schema else None
        self.request_validator = (Draft202012Validator({"$ref": "#/$defs/request", "$defs": schema["$defs"]})
                                  if schema else None)

    def begin(self, task_id: str, base: str, stage: str, *, selection: list[str] | None, queue: list[str] | None,
              limit: int, started: int, corrections: int, workflow: dict | None = None,
              agents: dict | None = None) -> None:
        """Archive the previous state and record a new attempt. The caller has just validated the base commit.

        `agents` describes the roles of this task, when its profile has agents of its own.
        """
        if not self.directory:
            return
        # Until the new state is on disk, the closing of the context must not touch the one just archived.
        self.document = None
        try:
            self._prepare()
        except OSError as exc:
            raise StateError(f"Falha ao arquivar o estado da execução em {self.directory}: {exc.strerror}.") from exc
        with self.claims.claim(task_id) if self.claims else contextlib.nullcontext(1) as lowest:
            self._record_attempt(task_id, base, stage, lowest, selection=selection, queue=queue, limit=limit,
                                 started=started, corrections=corrections, workflow=workflow, agents=agents)

    def _record_attempt(self, task_id: str, base: str, stage: str, lowest: int, *, selection, queue, limit, started,
                        corrections, workflow, agents) -> None:
        try:
            own = self._archive(task_id)
        except OSError as exc:
            raise StateError(f"Falha ao arquivar o estado da execução em {self.directory}: {exc.strerror}.") from exc
        previous = self._previous(task_id, own)
        # Other executions of the repository may have taken numbers, and the pair of task and attempt never repeats.
        attempt = max(own, lowest)
        moment = now()
        document = {
            "version": VERSION, "state": "running", "cause": None, "updated_at": moment, "runner": self._runner(),
            "cycle": {**self.cycle, "selection": selection, "queue": queue, "limit": limit, "started": started},
            "task": {"id": task_id, "attempt": attempt, "started_at": moment, "base": base, "stage": stage,
                     "roles": [], "sessions": 0, "session": None, "red": None, "correction": None,
                     "approved_commit": base, "recoveries_left": self.cycle["authorizations"]["recoveries"],
                     "corrections_left": corrections, "agents": agents or self.agents}}
        if workflow is not None:
            task = document["task"]
            task["workflow"] = workflow
            # The profile caps what --recoveries authorizes for the task.
            task["recoveries_left"] = min(task["recoveries_left"], workflow["recoveries"])
        if previous:
            document["task"]["previous"] = previous
        self._write(document)
        self.document = document

    def require_free(self, tasks: list[str]) -> None:
        """Refuse a task that another execution of the repository keeps."""
        if self.claims:
            self.claims.require_free(tasks)

    def load(self) -> dict | None:
        """Read the current state without creating or changing anything."""
        if not self.directory:
            return None
        if self.directory.is_symlink():
            raise StateError(f"{self.directory} não pode ser um link simbólico.")
        current = self.directory / CURRENT
        content = self._read(current)
        return None if content is None else self._parse(current, content, self.validator)

    def requested(self) -> dict | None:
        """Read the pending request without changing anything."""
        return self._requested()[0]

    def request(self, action: str, reason: str | None = None) -> None:
        """Leave a request for whoever holds the lock. The state belongs to that process."""
        self._prepare()
        path = self.directory / REQUEST
        # An unreadable request stays for a person to review.
        self.requested()
        # The caller does not hold the lock, so another command may be writing too.
        temporary = self.directory / f"{REQUEST}.{os.getpid()}.tmp"
        try:
            self._replace(path, temporary, {"version": VERSION, "action": action, "requested_at": now(),
                                                    **({"reason": reason} if reason else {})},
                          self.request_validator, keep=action == PAUSE)
        except FileExistsError:
            pass  # Either another pause or a cancellation, which prevails.
        except (OSError, ConfigError) as exc:
            raise StateError(f"Falha ao gravar o pedido em {path}: {getattr(exc, 'strerror', None) or exc}") from exc
        finally:
            temporary.unlink(missing_ok=True)

    def apply(self, action: str, reason: str | None = None) -> bool:
        """Change the recorded state as requested and tell whether it changed. The caller holds the lock."""
        document = self.load()
        if document is None or document["state"] in ENDED:
            return False
        if action == CANCEL:
            require_idle(document, "Cancelamento recusado")
        if not self._settle(document, action, reason):
            return False
        # A pause keeps the time of the stop, which tells later local changes from those of the session.
        self._write(document, touch=action == CANCEL)
        return True

    def apply_request(self) -> None:
        """Apply what a cycle did not live to attend. The caller holds the lock and no cycle is open."""
        if self.directory:
            request, content = self._requested()
            if request:
                self.apply(request["action"], request.get("reason"))
                self._discard(content)

    def attend(self) -> None:
        """Stop the cycle before a new session when a person asked for it. The closing applies the request."""
        if self.document and (request := self.requested()):
            print(f"Pedido de {request['action']} atendido. Nenhuma outra sessão será aberta.", flush=True)
            raise KeyboardInterrupt

    def adopt(self, document: dict) -> None:
        """Continue a recorded attempt, which the caller has checked against Git. Only the first call writes."""
        if not self.directory or self.document:
            return
        self._prepare()
        adopted = copy.deepcopy(document)
        adopted.update(state="running", cause=None, runner=self._runner())
        # The authorizations of the resumed cycle include what the operator added to the recorded ones.
        adopted["cycle"].update(self.cycle)
        if self.adopting:
            self.adopting()
        self._write(adopted)
        self.document = adopted

    def spend(self) -> None:
        """Keep the unit of a scheduled resumption refused before adopting. The state and its wait stay as recorded."""
        if document := self.load():
            document["cycle"]["auto_resume"] = dict(self.cycle["auto_resume"])
            self._write(document, touch=False)

    def charge(self) -> None:
        """Keep paid extra usage, after which later sessions of this and of resumed runs need authorization."""
        self.cycle = {**self.cycle, "overage": True}
        if self.document:
            self.document["cycle"]["overage"] = True
            self._write(self.document)

    def waits(self, cause: str) -> int:
        """Count the waits in a row for this cause that led to the current session."""
        wait = self.document.get("wait") if self.document else None
        return wait["count"] if wait and wait["cause"] == cause else 0

    def advance(self, queue: list[str]) -> None:
        """Record that a selected task left the queue without being opened."""
        if self.document:
            self.document["cycle"]["queue"] = list(queue)
            self._write(self.document)

    def open(self, role: str, base: str, sessions: int, attempt: int) -> None:
        """Record a session about to start. Later attempts and a resumed role keep its initial commit."""
        if self.document:
            roles = self.document["task"]["roles"]
            if attempt == 1 and (not roles or roles[-1]["commit"] is not None):
                roles.append({"role": role, "base": base, "handoff": None, "commit": None})
            self.document["task"].pop("process", None)
            self._update(stage=role, sessions=sessions, session=None)

    def identify_process(self, pid: int) -> None:
        if self.document:
            identity = process_identity(pid)
            if identity is not None:
                self._update(process={"pid": pid, "identity": identity})

    def remember(self, document: dict, snapshot: dict) -> None:
        """Persist the verified ref before cleanup, keeping the previous stop time."""
        document["task"]["snapshot"] = snapshot
        self._write(document, touch=False)

    def identify(self, session: str) -> None:
        """Record the harness session. The ID comes from outside, so an unexpected format is left out."""
        if SESSION_ID.fullmatch(session) and mask(session) == session:
            self._update(session=session)

    def accept(self, handoff: str, commit: str, following: str, **fields) -> None:
        """Record an accepted handoff and the stage that became pending in a single write."""
        if self.document:
            self.document["task"]["roles"][-1].update(handoff=handoff, commit=commit)
            self.document["task"].pop("snapshot", None)
            self.document["task"].pop("process", None)
            self.document.pop("wait", None)
            self._update(stage=following, **fields)

    def reject(self, integration: dict) -> None:
        """Record a rejected integration, with the developer pending and one correction less, in a single write."""
        if self.document:
            task = self.document["task"]
            self.document.pop("wait", None)
            self._update(integrations=[*task.get("integrations", []), integration], stage="developer",
                         correction=integration["review"], corrections_left=task["corrections_left"] - 1)

    def recover(self, left: int, role: str | None = None) -> None:
        """Record a recovery and, for a role, one more delivery failure of it in the task, in a single write."""
        if self.document:
            self.document.pop("wait", None)
            if role is not None:
                failures = self.document["task"].setdefault("failures", {})
                failures[role] = failures.get(role, 0) + 1
            self._update(recoveries_left=left)

    def refused(self, items: list[dict]) -> None:
        """Keep the refusals resolved in a session, so the review is told after a resumption too."""
        if self.document:
            self.document["task"].setdefault("refusals", []).extend(items)
            self._write(self.document)

    def escalate(self, role: str, session: int, escalation: dict) -> None:
        """Record the escalated agent of the session about to start, the last one of each role."""
        if self.document:
            self.document["task"].setdefault("escalated", {})[role] = {"session": session, **escalation}
            self._write(self.document)

    def wait(self) -> None:
        """Record a wait for a person, which the cycle still has to verify."""
        if self.document:
            self.document["cause"] = HUMAN
            self.document.pop("wait", None)
            self._update(stage=VERIFICATION)

    def conclude(self, outcome: str, commit: str) -> None:
        self._update(stage=outcome, approved_commit=commit)

    def finish_concluded(self, document: dict, commit: str) -> None:
        """Close the cycle when resumption verified the last task and the queue opened no other one."""
        if self.directory and self.document is None:
            finished = copy.deepcopy(document)
            finished.update(state="finished", cause=HUMAN if finished["task"]["stage"] == HUMAN_WAIT else None)
            finished.pop("runner", None)
            finished["task"]["approved_commit"] = commit
            self._write(finished)

    def __enter__(self) -> Execution:
        return self

    def __exit__(self, kind, error, _) -> None:
        if not self.document:
            return
        self.document.pop("wait", None)
        self.document.pop("runner", None)
        if kind is None:
            self.document["state"] = "finished"
        elif isinstance(error, Waiting):
            self.document.update(state=WAITING[error.cause], cause=error.cause, wait={
                "cause": error.cause, "provider": error.provider, "resumes_at": error.resumes_at, "count": error.count})
        elif issubclass(kind, KeyboardInterrupt):
            self.document["cause"] = INTERRUPTED
        else:
            self.document.update(state="stopped", cause=cause_of(error))
        content = None
        try:
            request, content = self._requested()
            if request:
                self._settle(self.document, request["action"], request.get("reason"))
        except StateError as exc:
            # The next command with the lock refuses it again.
            print(f"Aviso: {exc}", flush=True)
        if self.document["state"] == "running":
            self.document["state"] = "interrupted"
        try:
            self._write(self.document)
            # Only now, so that a second signal or a failed write leaves the request for the next command.
            self._discard(content)
        except StateError as exc:
            # A wait that is not on disk cannot be resumed on time, so it ends as an error.
            if kind is None or isinstance(error, Waiting):
                raise
            # The error that stopped the cycle matters more and keeps propagating.
            print(f"Aviso: {exc}", flush=True)

    def _settle(self, document: dict, action: str, reason: str | None) -> bool:
        previous = document["state"]
        changed = settle(document, action, reason)
        if changed and self.settled:
            self.settled(action, previous, document)
        return changed

    def _update(self, **fields) -> None:
        if self.document:
            self.document["task"].update(fields)
            self._write(self.document)

    @staticmethod
    def _runner() -> dict:
        """Identify this process, so a command without the lock signals it and no other."""
        return current_process()

    def _requested(self) -> tuple[dict | None, bytes | None]:
        if not self.directory:
            return None, None
        if self.directory.is_symlink():
            raise StateError(f"{self.directory} não pode ser um link simbólico.")
        path = self.directory / REQUEST
        content = self._read(path)
        return (None if content is None else self._parse(path, content, self.request_validator)), content

    def _discard(self, content: bytes | None) -> None:
        """Remove an attended request, unless another one took its place."""
        path = self.directory / REQUEST
        if content is not None and self._read(path) == content:
            try:
                path.unlink()
            except OSError as exc:
                raise StateError(f"Falha ao remover o pedido atendido em {path}: {exc.strerror}") from exc

    def _archive(self, task_id: str) -> int:
        """Keep the previous state under its own name and return the number of the new attempt."""
        self._prepare()
        current = self.directory / CURRENT
        content = self._read(current)
        if content is not None:
            previous = self._parse(current, content, self.validator)["task"]
            archived = self.directory / f"{previous['id']}-{previous['attempt']}.json"
            try:
                os.link(current, archived)
            except FileExistsError:
                # An interruption between this link and the next write leaves both names with the same content.
                if self._read(archived) != content:
                    raise StateError(f"{archived} já existe com outro conteúdo. Revise os dois estados antes de "
                                     f"executar; {current} foi preservado.") from None
            sync_directory(self.directory)
        name = re.compile(rf"{task_id}-([1-9][0-9]*)\.json")
        attempts = [int(match[1]) for match in map(name.fullmatch, os.listdir(self.directory)) if match]
        return max(attempts, default=0) + 1

    def _previous(self, task_id: str, attempt: int) -> dict | None:
        """Point to the archived attempt of the same task, so a deliberate restart is told from a failure."""
        if attempt == 1:
            return None
        path = self.directory / f"{task_id}-{attempt - 1}.json"
        content = self._read(path)
        if content is None:
            return None
        document = self._parse(path, content, self.validator)
        return {"attempt": attempt - 1, "state": document["state"], "reason": document.get("reason")}

    def _prepare(self) -> None:
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.directory.is_symlink():
            raise StateError(f"{self.directory} não pode ser um link simbólico.")
        self.directory.chmod(0o700)

    def _read(self, path: Path) -> bytes | None:
        try:
            descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise StateError(f"Estado da execução ilegível em {path}: {exc.strerror}. O arquivo foi preservado.") from exc
        with open(descriptor, "rb") as file:
            if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                raise StateError(f"{path} precisa ser um arquivo regular.")
            return file.read()

    def _parse(self, path: Path, content: bytes, validator: Draft202012Validator) -> dict:
        try:
            document = json.loads(content.decode("utf-8"), object_pairs_hook=unique_json_object)
        except (ValueError, RecursionError):
            problem = "JSON inválido"
        else:
            version = document.get("version") if isinstance(document, dict) else None
            if isinstance(version, str) and version != VERSION:
                problem = f"versão diferente de {VERSION}"
            else:
                try:
                    validate(document, validator, "estado")
                    return document
                except ConfigError as exc:
                    problem = str(exc).rstrip(".")
        raise StateError(f"Estado da execução recusado em {path}: {problem}. O arquivo foi preservado. "
                         "Revise-o e mova-o antes de executar.")

    def _write(self, document: dict, *, touch: bool = True) -> None:
        """Replace the file at once, so a reader finds the previous state or the new one."""
        if touch:
            document["updated_at"] = now()
        path = self.directory / CURRENT
        try:
            # The lock of the cycle excludes another writer of this name.
            self._replace(path, self.directory / f"{CURRENT}.tmp", document, self.validator)
        except (OSError, ConfigError) as exc:
            raise StateError(f"Falha ao gravar o estado da execução em {path}: "
                             f"{getattr(exc, 'strerror', None) or exc}") from exc

    def _replace(self, path: Path, temporary: Path, document: dict, validator: Draft202012Validator, *,
                 keep: bool = False) -> None:
        """Publish a complete file at once. With keep, an existing one raises FileExistsError instead."""
        validate(document, validator, "estado")
        # A killed process may leave this name behind.
        temporary.unlink(missing_ok=True)
        with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
            json.dump(document, file, indent=2)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
        (os.link if keep else os.replace)(temporary, path)
        sync_directory(self.directory)
