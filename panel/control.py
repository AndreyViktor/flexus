"""Pause and cancellation through the command of the promoted runtime. Off unless the person starts the panel with it."""
from __future__ import annotations

from pathlib import Path
import subprocess
import sys

from runner import state
from runner.telemetry import REASONS

TIMEOUT = 60


class Refused(RuntimeError):
    """The action would not reach the execution that the person sees."""


def command(project: Path, runtime: Path, action: str, reason: str | None) -> list[str]:
    call = [sys.executable, str(runtime / "scripts/flexus-worktree.py"), action]
    common = subprocess.run(["git", "-C", str(project), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                            check=True, capture_output=True, text=True).stdout.strip()
    own = subprocess.run(["git", "-C", str(runtime), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                         check=True, capture_output=True, text=True).stdout.strip()
    # The command refuses --project-dir with Flexus itself.
    if Path(common).resolve() != Path(own).resolve():
        call += ["--project-dir", str(project)]
    return call + (["--reason", reason] if action == state.CANCEL else [])


def act(project: Path, runtime: Path, common: Path, action: str, task: str, reason: str | None,
        run=subprocess.run) -> str:
    if action not in (state.PAUSE, state.CANCEL):
        raise ValueError("Ação desconhecida.")
    if action == state.CANCEL and reason not in REASONS:
        raise ValueError("Informe o motivo do cancelamento.")
    document = state.Execution(common / state.DIRECTORY).load()
    # An execution of the experiment lives in its own clone. A request here would wait for the next cycle.
    if not document or document["state"] in state.ENDED:
        raise Refused("Não há execução aberta registrada neste projeto.")
    if document["task"]["id"] != task:
        raise Refused(f"A execução registrada é de {document['task']['id']}, não de {task}.")
    if not (runtime / "scripts/flexus-worktree.py").is_file():
        raise Refused("Runtime promovido não encontrado.")
    result = run(command(project, runtime, action, reason), capture_output=True, text=True, timeout=TIMEOUT)
    output = (result.stdout + result.stderr).strip()
    if result.returncode:
        raise Refused(output or f"O comando saiu com {result.returncode}.")
    return output


def available(common: Path) -> dict | None:
    """Task and state of the recorded execution that an action would reach."""
    document = state.Execution(common / state.DIRECTORY).load()
    if not document or document["state"] in state.ENDED:
        return None
    return {"task": document["task"]["id"], "state": document["state"]}
