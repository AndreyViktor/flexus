"""Pause and cancellation through the command of the promoted runtime. Off unless the person asks for them."""
from __future__ import annotations

from pathlib import Path
import subprocess
import sys

from panel import runtime
from runner import executions
from runner.machine import state
from runner.records.telemetry import REASONS

TIMEOUT = 60


class Refused(RuntimeError):
    """The action would not reach the execution that the person sees."""


def command(project: Path, path: Path, action: str, reason: str | None, execution: str | None = None) -> list[str]:
    options = [*(["--execution", execution] if execution else []),
               *(["--reason", reason] if action == state.CANCEL else [])]
    return [sys.executable, str(path / runtime.SCRIPT), *runtime.arguments(path, project, action, *options)]


def act(project: Path, promoted: Path, common: Path, action: str, task: str, reason: str | None,
        trial: bool = False, run=subprocess.run, execution: str | None = None) -> str:
    """Act on one execution, the one of the principal checkout when none is named."""
    if action not in (state.PAUSE, state.CANCEL):
        raise ValueError("Ação desconhecida.")
    if action == state.CANCEL and reason not in REASONS:
        raise ValueError("Informe o motivo do cancelamento.")
    name = execution or executions.PRINCIPAL
    # The text of the request never makes a path: only a recorded execution has a directory.
    records = {record.id: record for record in executions.records(common)}
    if name != executions.PRINCIPAL and name not in records:
        raise Refused("Execução desconhecida neste projeto.")
    # The experiment runs in the principal checkout of its own clone.
    if trial and name == executions.PRINCIPAL:
        raise Refused("O ciclo em andamento é do experimento, e o painel não o interrompe.")
    directory = common if name == executions.PRINCIPAL else records[name].directory
    document = state.Execution(directory / state.DIRECTORY).load()
    # An execution of the experiment lives in its own clone. A request here would wait for the next cycle.
    if not document or document["state"] in state.ENDED:
        raise Refused("Não há execução aberta registrada neste projeto.")
    if document["task"]["id"] != task:
        raise Refused(f"A execução registrada é de {document['task']['id']}, não de {task}.")
    if not (promoted / runtime.SCRIPT).is_file():
        raise Refused("Runtime promovido não encontrado.")
    # With another execution open, the command of the runtime only acts on the one that it names.
    named = name != executions.PRINCIPAL or any(record.present and executions._open(record.directory)
                                                for record in records.values())
    result = run(command(project, promoted, action, reason, name if named else None), capture_output=True, text=True,
                 timeout=TIMEOUT)
    output = (result.stdout + result.stderr).strip()
    if result.returncode:
        raise Refused(output or f"O comando saiu com {result.returncode}.")
    return output
