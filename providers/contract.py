"""Run one fresh agent session behind a harness-neutral contract."""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from typing import Callable

# Receives the event kind ("started", "message" or "warning") and its text.
Report = Callable[[str, str], None]


class HarnessError(RuntimeError):
    """The harness is unavailable or its session did not finish successfully."""


@dataclass(frozen=True)
class Metrics:
    """Input tokens include cached ones. None marks a value the harness does not report."""
    duration_seconds: float
    input_tokens: int | None = None
    cached_input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: float | None = None
    denials: int | None = None


@dataclass(frozen=True)
class Session:
    id: str
    metrics: Metrics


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

    def start(self, session_id: str) -> None:
        if self.session_id is None:
            self.session_id = session_id
            self.report("started", session_id)

    def read(self, event: dict) -> None:
        raise NotImplementedError


class Harness:
    name: str
    label: str
    executable: str
    help_command: tuple[str, ...]
    # Help tokens required by command(). A missing one prevents the launch.
    capabilities: tuple[str, ...]
    models: dict[str, str]
    transcript: type[Transcript]

    def command(self, model: str) -> list[str]:
        raise NotImplementedError

    def environment(self) -> dict[str, str]:
        return dict(os.environ)

    def check(self) -> None:
        if not shutil.which(self.executable):
            raise HarnessError(f"{self.label} CLI não encontrado no PATH; instale e autentique primeiro.")
        result = subprocess.run([self.executable, *self.help_command], text=True, encoding="utf-8",
                                capture_output=True, check=False, env=self.environment())
        missing = [item for item in self.capabilities if item not in result.stdout]
        if result.returncode or missing:
            raise HarnessError(
                f"O Runner requer {self.label} CLI com suporte a {', '.join(missing or self.capabilities)}. "
                "Nenhuma tarefa foi iniciada; não há fallback sem sandbox."
            )

    def launch(self, prompt: str, cwd: Path, model: str, report: Report) -> Session:
        transcript = self.transcript(cwd, model, report)
        started = time.monotonic()
        # A file avoids a pipe deadlock while the harness already emits events.
        with tempfile.TemporaryFile("w+", encoding="utf-8") as stdin:
            stdin.write(prompt)
            stdin.seek(0)
            try:
                process = subprocess.Popen(self.command(model), cwd=cwd, env=self.environment(), stdin=stdin,
                                           stdout=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
            except OSError as exc:
                raise HarnessError(f"{self.label} não iniciou: {exc}") from exc
            with process:
                try:
                    for line in process.stdout:
                        self._read(transcript, line)
                    code = process.wait()
                except BaseException:
                    stop(process)
                    raise
        detail = f" Último erro informado: {transcript.error}" if transcript.error else ""
        if code:
            raise HarnessError(f"{self.label} terminou com erro ({code}).{detail}")
        if not transcript.completed or transcript.session_id is None:
            raise HarnessError(f"{self.label} encerrou sem confirmar a sessão e o resultado.{detail}")
        return Session(transcript.session_id, Metrics(time.monotonic() - started, **transcript.metrics))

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
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
