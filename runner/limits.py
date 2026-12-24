"""Limits of the machine, shared by the executions of every project and version.

They live in the Git directory of Flexus. A slot is a lock that the system releases when its owners die, so an abrupt
end needs no cleanup. The quota record says until when the account of a harness has nothing left.
"""
from __future__ import annotations

from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import time
from typing import Callable

from providers.contract import Harness
from runner import state
from runner.runtimes import Busy

DIRECTORY = "flexus-limits"
CONFIG = "config.json"
VERSION = "0.1.0"
EXECUTIONS, GATES = "executions", "gates"
WAIT, REFUSE = "wait", "refuse"
DEFAULTS = {EXECUTIONS: 2, GATES: 1, "excess": WAIT}
# Seconds between two attempts to take a slot.
POLL = 0.2
# Minutes after each quota wait in a row without a reported renewal. The next one needs a person.
SILENT_WAITS = (15, 30, 60, 120, 240, 240)


class LimitError(RuntimeError):
    """The configuration of the limits cannot be used."""


class Full(Busy):
    """Every slot of the machine is taken."""


def _directory(common: Path) -> Path:
    directory = common / DIRECTORY
    directory.mkdir(mode=0o700, exist_ok=True)
    return directory


@contextmanager
def _mutex(common: Path, name: str):
    """A short exclusion between processes, never held while waiting for anything else."""
    with (_directory(common) / f"{name}.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _write(path: Path, document: dict) -> None:
    temporary = path.with_suffix(f".{os.getpid()}.tmp")
    try:
        temporary.write_text(json.dumps(document) + "\n", encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    state.sync_directory(path.parent)


def _checked(values: dict) -> dict:
    for name in (EXECUTIONS, GATES):
        if type(values[name]) is not int or values[name] < 1:
            raise LimitError(f"O limite {name} precisa ser um inteiro a partir de 1, e não {values[name]!r}.")
    if values["excess"] not in (WAIT, REFUSE):
        raise LimitError(f"O excedente precisa ser {WAIT} ou {REFUSE}, e não {values['excess']!r}.")
    return values


def settings(common: Path) -> dict:
    path = common / DIRECTORY / CONFIG
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
        if document.pop("version") != VERSION or not set(document) <= set(DEFAULTS):
            raise ValueError("versão ou campo desconhecido")
    except FileNotFoundError:
        document = {}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise LimitError(f"Limites ilegíveis em {path}: {exc}. Corrija ou remova o arquivo.") from exc
    return _checked({**DEFAULTS, **document})


def configure(common: Path, **changes) -> dict:
    """Change only the given limits. An invalid value writes nothing."""
    with _mutex(common, "config"):
        values = _checked({**settings(common), **changes})
        _write(common / DIRECTORY / CONFIG, {"version": VERSION, **values})
    return values


def _locked(path: Path) -> int | None:
    """Return a descriptor that holds the lock of the file, or None when another one holds it."""
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(descriptor)
        return None
    except BaseException:
        os.close(descriptor)
        raise
    return descriptor


def _take(common: Path, kind: str, limit: int) -> int | None:
    # The mutex keeps the probe of one process from looking like an occupied slot to another.
    with _mutex(common, kind):
        directory = _directory(common)
        occupied = 0
        # Every file counts, so a reduced limit holds while the slots above it are still taken.
        for path in directory.glob(f"{kind}-*.lock"):
            if (probe := _locked(path)) is None:
                occupied += 1
            else:
                os.close(probe)
        if occupied >= limit:
            return None
        number = 0
        while (descriptor := _locked(directory / f"{kind}-{number}.lock")) is None:
            number += 1
        return descriptor


def occupy(common: Path, kind: str, *, wait: bool = True,
           stopped: Callable[[], bool] = lambda: False) -> tuple[int, tuple[str, float] | None]:
    """Take a slot, whose owner closes the descriptor. Also return when the wait began and its seconds, if any.

    The configuration is read again at every attempt, so a person can change it while someone waits.
    """
    since = None
    while True:
        values = settings(common)
        descriptor = _take(common, kind, values[kind])
        if descriptor is not None:
            return descriptor, since and (since[0], time.monotonic() - since[1])
        what = "execuções simultâneas" if kind == EXECUTIONS else "rodadas de gates simultâneas"
        full = f"A máquina está no máximo de {values[kind]} {what}."
        if not wait or (kind == EXECUTIONS and values["excess"] == REFUSE):
            raise Full(full)
        if since is None:
            since = state.now(), time.monotonic()
            print(f"{full} Aguardando vez.", flush=True)
        if stopped():
            raise KeyboardInterrupt
        time.sleep(POLL)


@contextmanager
def gate_turn(common: Path, record: Callable[[str, float], None]):
    """Hold a turn of gates. Record receives the start and the seconds of a wait, when there was one."""
    descriptor, waited = occupy(common, GATES)
    try:
        if waited:
            record(*waited)
        yield
    finally:
        os.close(descriptor)


class Quota:
    """Until when the account of each harness has no quota left, as seen by one project.

    The account is the harness with its configuration directory, which identifies it without reading credentials.
    """

    def __init__(self, common: Path, project: Path):
        self.common = common
        self.project = str(project)

    def _path(self, harness: Harness) -> Path:
        account = hashlib.sha256(os.fsencode(f"{harness.name}\0{harness.account()}")).hexdigest()
        return self.common / DIRECTORY / f"quota-{account[:32]}.json"

    def _read(self, path: Path) -> dict | None:
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            if record["version"] != VERSION or not isinstance(record["project"], str):
                raise ValueError("versão desconhecida")
            state.parse_moment(record["until"])
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, TypeError, state.StateError) as exc:
            print(f"AVISO: registro de cota ilegível em {path}, ignorado: {exc}", flush=True)
            return None
        return record

    def current(self, harness: Harness) -> dict | None:
        """The record still in force, of any project."""
        record = self._read(self._path(harness))
        if record and state.parse_moment(state.now()) < state.parse_moment(record["until"]):
            return record
        return None

    def block(self, harness: Harness) -> dict | None:
        """The record that keeps this project from opening a session. Its own wait already governs its own record."""
        record = self.current(harness)
        return record if record and record["project"] != self.project else None

    def exhaust(self, harness: Harness, until: str) -> None:
        """Keep the later end. A failure to write does not change the wait of this project."""
        try:
            with _mutex(self.common, "quota"):
                record = self.current(harness)
                if record is None or record["until"] < until:
                    _write(self._path(harness), {"version": VERSION, "harness": harness.name,
                                                 "project": self.project, "until": until})
        except OSError as exc:
            print(f"AVISO: a cota esgotada não foi registrada para as outras execuções: {exc}", flush=True)

    def recover(self, harness: Harness, record: dict) -> None:
        """A session proved that the quota is back. A record written after it was read stays."""
        try:
            with _mutex(self.common, "quota"):
                if self._read(self._path(harness)) == record:
                    self._path(harness).unlink()
        except OSError as exc:
            print(f"AVISO: o registro de cota não foi removido: {exc}", flush=True)
