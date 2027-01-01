"""Limits of the machine, shared by the executions of every project and version.

They live in the Git directory of Flexus. A slot is a lock that the system releases when its owners die, so an abrupt
end needs no cleanup. Executions have no maximum until a person sets one, and each one takes a slot anyway, so a maximum
set later counts the executions already running.
"""
from __future__ import annotations

from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import time
from typing import Callable

from runner.machine import state
from runner.machine.locks import Busy
from runner.records import moments

DIRECTORY = "flexus-limits"
CONFIG = "config.json"
VERSION = "0.1.0"
EXECUTIONS, GATES = "executions", "gates"
WAIT, REFUSE = "wait", "refuse"
# None means no maximum. Only executions accept it.
DEFAULTS = {EXECUTIONS: None, GATES: 1, "excess": WAIT}
# Seconds between two attempts to take a slot.
POLL = 0.2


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
        if name == EXECUTIONS and values[name] is None:
            continue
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
        # A field without a value stays out of the file: an earlier version refuses null and would stop its project.
        given = {name: value for name, value in values.items() if value is not None}
        _write(common / DIRECTORY / CONFIG, {"version": VERSION, **given})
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


def _take(common: Path, kind: str, limit: int | None) -> int | None:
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
        if limit is not None and occupied >= limit:
            return None
        number = 0
        while (descriptor := _locked(directory / f"{kind}-{number}.lock")) is None:
            number += 1
        return descriptor


@contextmanager
def frozen(common: Path):
    """Keep any execution from taking a slot meanwhile, and refuse while one is taken."""
    with _mutex(common, EXECUTIONS):
        for path in _directory(common).glob(f"{EXECUTIONS}-*.lock"):
            if (probe := _locked(path)) is None:
                raise Busy("Há uma execução ativa nesta máquina. Espere os ciclos terminarem ou pause-os.")
            os.close(probe)
        yield


def occupy(common: Path, kind: str, *, wait: bool = True, stopped: Callable[[], bool] = lambda: False,
           waiting: Callable[[], None] | None = None) -> tuple[int, tuple[str, float] | None]:
    """Take a slot, whose owner closes the descriptor. Also return when the wait began and its seconds, if any.

    The configuration is read again at every attempt, so a person can change it while someone waits.
    Waiting is called once, when a wait begins.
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
            since = moments.now(), time.monotonic()
            print(f"{full} Aguardando vez.", flush=True)
            if waiting:
                waiting()
        if stopped():
            raise KeyboardInterrupt
        time.sleep(POLL)


@contextmanager
def gate_turn(common: Path, record: Callable[[str, float], None], waiting: Callable[[], None] | None = None):
    """Hold a turn of gates. Waiting is called when a wait begins, and record receives its start and seconds."""
    descriptor, waited = occupy(common, GATES, waiting=waiting)
    try:
        if waited:
            record(*waited)
        yield
    finally:
        os.close(descriptor)
