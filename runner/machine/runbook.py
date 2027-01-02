"""The runbook of one project on disk: the draft, the authorized list and the changes of their state.

It holds task IDs, commits and values of closed lists, never a prompt, a credential or text of a session.
"""
from __future__ import annotations

from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import stat
from typing import Callable

from jsonschema import Draft202012Validator

from flexus_config.configuration import ConfigError, unique_json_object, validate
from runner.machine import state
from runner.records import moments

DIRECTORY = "flexus-runbook"
CURRENT = "current.json"
VERSION = "0.1.0"
SCHEMA = json.loads((Path(__file__).resolve().parents[2] / "schemas/runbook-0.1.0.schema.json")
                    .read_text(encoding="utf-8"))
CYCLE, PROMOTE, WAIT = "cycle", "promote", "wait"
PENDING, RUNNING, DONE = "pending", "running", "done"
OPEN, WAITING, STOPPED, FINISHED, CLOSED = "open", "waiting", "stopped", "finished", "closed"
ENDED = (FINISHED, CLOSED)
# Why a runbook is not going on. The schema accepts only these names.
REASONS = {
    "no_cycle": "a promoção não tem um ciclo antes dela",
    "not_approved": "há tarefa de ciclo anterior sem aprovação",
    "blocked": "há tarefa BLOCKED à espera de uma pessoa",
    "moved": "o HEAD não é o commit em que o último ciclo terminou",
    "dirty": "há alterações locais no projeto",
    "promotion": "a promoção falhou",
    "failed": "o ciclo parou",
    "interrupted": "o ciclo foi interrompido",
    "paused": "o ciclo foi pausado",
    "cancelled": "o ciclo foi cancelado",
    "dead": "o processo do ciclo terminou sem registrar o fim",
    "refused": "o ciclo foi recusado",
    "limit": "o limite de retomadas automáticas foi atingido",
    "not_authorized": "o ciclo espera sem retomada automática autorizada",
    "overage": "o harness informou uso excedente pago",
    "stop_requested": "uma pessoa pediu a parada depois do passo",
    "wait": "o roteiro espera uma pessoa",
}


class RunbookError(ValueError):
    """The runbook cannot be read or a command does not apply to it. Nothing was written."""


def describe(step: dict) -> str:
    if step["kind"] == CYCLE:
        return f"ciclo {', '.join(step['tasks']) or 'sem tarefa'}"
    return {PROMOTE: "promoção", WAIT: "espera de uma pessoa"}[step["kind"]]


def started(authorized: dict | None) -> list[dict]:
    """The steps of an open runbook that already began. A new authorization keeps them."""
    if not authorized or authorized["state"] in ENDED:
        return []
    return [step for step in authorized["steps"] if step["state"] != PENDING]


class Runbook:
    """Common is the Git directory of the project. Every change reads, alters and writes under a short lock."""

    def __init__(self, common: Path):
        self.directory = common / DIRECTORY
        self.path = self.directory / CURRENT

    def load(self) -> dict:
        """Read without creating anything. An absent file is an empty runbook."""
        content = self._read()
        if content is None:
            return {"draft": None, "authorized": None}
        try:
            document = json.loads(content.decode("utf-8"), object_pairs_hook=unique_json_object)
            validate(document, Draft202012Validator(SCHEMA), "roteiro")
        except (ValueError, RecursionError, ConfigError) as exc:
            raise self._refused(str(exc).rstrip(".")) from None
        return document

    def authorized(self) -> dict | None:
        return self.load()["authorized"]

    @contextmanager
    def change(self):
        """Yield the document and write it when the block changed it and did not raise."""
        self.directory.mkdir(mode=0o700, exist_ok=True)
        if self.directory.is_symlink():
            raise self._refused("a pasta é um link simbólico")
        descriptor = os.open(self.directory, os.O_RDONLY)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            document = self.load()
            before = json.dumps(document, sort_keys=True)
            yield document
            if json.dumps(document, sort_keys=True) != before:
                self._write(document)
        finally:
            os.close(descriptor)

    def set_draft(self, harness: str, steps: list[dict]) -> None:
        with self.change() as document:
            document["draft"] = {"harness": harness, "steps": steps}

    def authorize(self, check: Callable[[list[dict], int], list[str]]) -> dict:
        """Record the draft as the exact list to run. Check returns the problems of the steps not yet started."""
        with self.change() as document:
            draft, previous = document["draft"], document["authorized"]
            if not draft:
                raise RunbookError("Não há rascunho. Use runbook set.")
            kept = started(previous)
            _require_kept(draft["steps"], kept)
            if problems := check(draft["steps"], len(kept)):
                raise RunbookError("Autorização recusada. " + " ".join(problems))
            current = previous if previous and previous["state"] not in ENDED else None
            # A stop or a wait in the middle of a step stays, and only resume continues it.
            held = current and current["state"] != OPEN and any(step["state"] == RUNNING for step in kept)
            pending = [{**step, "state": PENDING, "before": None, "commit": None} for step in draft["steps"][len(kept):]]
            document["authorized"] = {
                "at": moments.now(), "harness": draft["harness"],
                "state": current["state"] if held else OPEN,
                "waiting": current["waiting"] if held else None,
                "stopped": current["stopped"] if held else None,
                "reason": current["reason"] if held else None,
                "stop_after": current["stop_after"] if current else False,
                "runner": current["runner"] if current else None,
                "steps": [*kept, *pending]}
            return document["authorized"]

    def take(self) -> bool:
        """Record this process as the executor, unless another one is alive."""
        with self.change() as document:
            authorized = document["authorized"]
            if not authorized:
                return True
            own, runner = state.current_process(), authorized["runner"]
            if runner != own and state.recorded_process_active(runner):
                return False
            authorized["runner"] = own
            return True

    def release(self) -> None:
        with self.change() as document:
            authorized = document["authorized"]
            if authorized and authorized["runner"] == state.current_process():
                authorized["runner"] = None

    def stop(self) -> str:
        """Stop after the current step, or at once between steps."""
        with self.change() as document:
            authorized = _require_open(document)
            if authorized["state"] != OPEN:
                raise RunbookError("O roteiro já está parado.")
            if any(step["state"] == RUNNING for step in authorized["steps"]):
                authorized["stop_after"] = True
                return "O roteiro para depois do passo atual."
            authorized.update(state=STOPPED, reason="stop_requested")
            return "Roteiro parado."

    def resume(self) -> None:
        """Open a stopped runbook again. A wait step ends here, because a person answered it."""
        with self.change() as document:
            authorized = _require_open(document)
            if state.recorded_process_active(authorized["runner"]):
                raise RunbookError("Já há um executor neste roteiro.")
            if authorized["state"] == WAITING:
                for step in authorized["steps"]:
                    if step["kind"] == WAIT and step["state"] == RUNNING:
                        step["state"] = DONE
            authorized.update(state=OPEN, reason=None, stopped=None, stop_after=False)

    def close(self) -> None:
        """End the runbook. A cycle that runs goes on to its own end."""
        with self.change() as document:
            _require_open(document).update(state=CLOSED, reason=None, waiting=None, stopped=None, stop_after=False)

    def _refused(self, problem: str) -> RunbookError:
        return RunbookError(f"Roteiro recusado em {self.path}: {problem}. O arquivo foi preservado.")

    def _read(self) -> bytes | None:
        if self.directory.is_symlink():
            raise self._refused("a pasta é um link simbólico")
        try:
            descriptor = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise self._refused(exc.strerror) from None
        with open(descriptor, "rb") as file:
            if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                raise self._refused("não é um arquivo regular")
            return file.read()

    def _write(self, document: dict) -> None:
        """Replace the file at once, so a reader finds the previous runbook or the new one."""
        document = {"version": VERSION, **document}
        validate(document, Draft202012Validator(SCHEMA), "roteiro")
        temporary = self.directory / f"{CURRENT}.tmp"
        # A killed process may leave this name behind.
        temporary.unlink(missing_ok=True)
        with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
            json.dump(document, file, indent=2)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, self.path)
        state.sync_directory(self.directory)


def _require_open(document: dict) -> dict:
    authorized = document["authorized"]
    if not authorized or authorized["state"] in ENDED:
        raise RunbookError("Não há roteiro aberto neste projeto.")
    return authorized


def _require_kept(draft: list[dict], kept: list[dict]) -> None:
    listed = [(step["kind"], step["tasks"]) for step in draft[:len(kept)]]
    if listed != [(step["kind"], step["tasks"]) for step in kept]:
        raise RunbookError("Há um roteiro aberto, e o rascunho não mantém os passos já iniciados. "
                           "Encerre com runbook close antes de autorizar outro.")


def is_open(common: Path) -> bool:
    """Whether the runbook has steps that it may still open by itself."""
    authorized = Runbook(common).authorized()
    return bool(authorized and authorized["state"] == OPEN)


def pending(common: Path) -> bool:
    """Whether tick has to open an executor: the runbook is open and no process runs it."""
    authorized = Runbook(common).authorized()
    return bool(authorized and authorized["state"] == OPEN
                and not state.recorded_process_active(authorized["runner"]))


def refuse_run(common: Path) -> None:
    """Refuse a new run while a step of an open runbook runs, quota waits included."""
    authorized = Runbook(common).authorized()
    if not authorized or authorized["state"] != OPEN:
        return
    for number, step in enumerate(authorized["steps"], 1):
        if step["state"] == RUNNING:
            raise RuntimeError(f"run recusado: o passo {number} do roteiro deste projeto está em execução. "
                               "Use runbook show, e runbook stop ou runbook close.")
