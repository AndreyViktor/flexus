"""One panel on the machine: open the one that runs, replace an outdated one, end it and serve it.

The record says which process is the panel and which one is its assistant session. Only a process whose identity
matches the record receives a signal. Everything stays in flexus-panel, in the Git directory of Flexus.
"""
from __future__ import annotations

import contextlib
import fcntl
from functools import partial
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from panel import chat
from panel.__main__ import ADDRESS, Panel, serve, server
from runner.machine import projects, state

DEFAULT_PORT = 8790
RECORD, SESSION, LOCK, LOG = "panel.json", "session.json", "lock", "panel.log"
VERSION = "0.1.0"
# Seconds that a new panel has to record itself.
STARTING = 30


def _directory(common: Path) -> Path:
    directory = common / projects.PANEL
    directory.mkdir(mode=0o700, exist_ok=True)
    return directory


@contextlib.contextmanager
def _locked(common: Path):
    """One opening or ending at a time. The others wait, so two calls find the same panel."""
    directory = _directory(common)
    with (directory / LOCK).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield directory


def _read(path: Path, *fields: str) -> dict | None:
    """A record of a process. An unreadable one is warned about and names nobody."""
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
        # A PID of 0 or 1 would reach other processes than the recorded one.
        if (found["version"] != VERSION or not isinstance(found["pid"], int) or found["pid"] <= 1
                or not isinstance(found["identity"], str) or any(name not in found for name in fields)):
            raise ValueError("versão desconhecida ou campo inválido")
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"AVISO: registro do painel ilegível em {path}: {type(exc).__name__}: {exc}", file=sys.stderr)
        return None
    return found


def _panel_record(directory: Path) -> dict | None:
    return _read(directory / RECORD, "port", "commit", "code", "actions", "chat")


def _confirmed(process: dict | None) -> bool:
    """Whether the recorded process is still the one running. One that cannot be checked is not."""
    try:
        return state.recorded_process_active(process)
    except (state.StateError, OSError):
        return False


def _end(process: dict | None, send, seconds: float) -> None:
    """Ask the confirmed process to end and then force it. Send is os.kill, or os.killpg for a whole group."""
    if not _confirmed(process):
        return
    for number in (signal.SIGTERM, signal.SIGKILL):
        with contextlib.suppress(ProcessLookupError):
            send(process["pid"], number)
        deadline = time.monotonic() + seconds
        while _confirmed(process):
            if time.monotonic() >= deadline:
                break
            time.sleep(0.05)
        else:
            return
    raise RuntimeError(f"O processo {process['pid']} não terminou.")


def _stop(directory: Path) -> bool:
    """End the panel and the session that it left, and drop their records. Tell whether a panel was running."""
    found = _panel_record(directory)
    running = _confirmed(found)
    # Longer than the panel waits for its session, so it has the chance to end it by itself.
    _end(found, os.kill, chat.CLOSING + 5)
    _end(_read(directory / SESSION), os.killpg, chat.CLOSING)
    for name in (RECORD, SESSION):
        (directory / name).unlink(missing_ok=True)
    return running


def stop(common: Path) -> bool:
    with _locked(common) as directory:
        return _stop(directory)


def _start(directory: Path, common: Path, code: Path, commit: str, port: int, actions: bool,
           assistant: bool) -> dict:
    """Run the panel in the background, from the worktree of its version, and wait until it records itself."""
    command = [sys.executable, "-I", "-B", str(code / "scripts/flexus-worktree.py"), "_panel", commit, str(port),
               *(["--allow-actions"] if actions else []), *(["--enable-chat"] if assistant else [])]
    log = directory / LOG
    with open(os.open(log, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as output:
        process = subprocess.Popen(command, cwd=code, stdin=subprocess.DEVNULL, stdout=output, stderr=output,
                                   start_new_session=True)
    deadline = time.monotonic() + STARTING
    while True:
        found = _panel_record(directory)
        if found and found["pid"] == process.pid:
            return found
        if process.poll() is not None or time.monotonic() >= deadline:
            break
        time.sleep(0.05)
    process.kill()
    process.wait()
    (directory / RECORD).unlink(missing_ok=True)
    reason = log.read_text(encoding="utf-8", errors="replace").strip() or "sem resposta a tempo"
    raise RuntimeError(f"O painel não abriu na porta {port}. Se ela estiver ocupada, use --port.\n{reason}")


def open_panel(common: Path, code: Path, commit: str, port: int | None, actions: bool,
               assistant: bool) -> tuple[dict, bool]:
    """Return the record of the panel and whether it was already open.

    An open panel keeps what a person already allowed, also when it is replaced. It only gains what is asked now.
    """
    with _locked(common) as directory:
        found = _panel_record(directory)
        code = code.resolve()
        if _confirmed(found):
            if (found["commit"] == commit and found["code"] == str(code) and (found["actions"] or not actions)
                    and (found["chat"] or not assistant)):
                return found, True
            actions, assistant = actions or found["actions"], assistant or found["chat"]
            port = found["port"]
        elif port is None:
            port = DEFAULT_PORT
        _stop(directory)
        return _start(directory, common, code, commit, port, actions, assistant), False


def _record_session(directory: Path, pid: int) -> None:
    identity = state.process_identity(pid)
    # A session that already ended leaves nothing to clean.
    if identity:
        projects.write_record(directory / SESSION, {"version": VERSION, "pid": pid, "identity": identity})


def run(common: Path, runtime: Path, commit: str, port: int, actions: bool, assistant: bool) -> None:
    """Serve the panel of the machine until a signal ends it. The record is written once the port is open."""
    directory = _directory(common)
    session = chat.Chat(opened=partial(_record_session, directory),
                        ended=partial((directory / SESSION).unlink, missing_ok=True)) if assistant else None
    panel = Panel(partial(projects.visible, common), runtime, actions, session, version=commit)
    running = server(panel, port)
    record = {"version": VERSION, "pid": os.getpid(), "identity": state.process_identity(os.getpid()),
              "port": running.server_address[1], "commit": commit,
              "code": str(Path(__file__).resolve().parents[1]), "actions": actions, "chat": assistant}
    serve(running, session, partial(projects.write_record, directory / RECORD, record))


def address(found: dict) -> str:
    return f"http://{ADDRESS}:{found['port']}"
