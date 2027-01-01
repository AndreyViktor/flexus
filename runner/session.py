"""Open one role session through the harness of its agent."""
from __future__ import annotations

from pathlib import Path
from typing import Callable

from providers import Agent, HarnessError
from providers.contract import Progress, Session
from runner.records import telemetry


def open_session(agent: Agent, role: str, task_id: str, prompt: str, root: Path,
                 log: Callable[[str, str], None] = lambda title, text: None,
                 identify: Callable[[str], None] = lambda session: None,
                 charge: Callable[[], None] = lambda: None, *,
                 lease: int | None = None, identify_process: Callable[[int], None] | None = None,
                 progress: Progress | None = None) -> Session:
    """Run one session. What the agent says goes to the log and never to the terminal."""
    def report(kind: str, text: str) -> None:
        if kind == "started":
            print(f"Sessão {text}", flush=True)
            identify(text)
        elif kind == "warning":
            print(f"Aviso: {text}", flush=True)
        elif kind == "overage":
            charge()
        else:
            log(f"{task_id} · {role} · {kind}", text)

    print(f"Nova sessão {agent.harness.label} para {task_id} · {role} · "
          + " · ".join(filter(None, (agent.model, agent.effort))), flush=True)
    try:
        # Only the Runner of a working tree holds a lease, and its harness also takes the progress.
        process = {"lease": lease, "identify": identify_process, "progress": progress} if lease is not None else {}
        session = agent.harness.launch(prompt, root, agent.model, report, agent.effort, **process)
    except HarnessError as exc:
        # The same error keeps its cause and everything else that the adapter reported.
        exc.args = (f"{exc} {task_id} interrompida; confira o estado Git.",)
        raise
    print(f"{task_id}: sessão {session.id} · {telemetry.describe([session.metrics])}", flush=True)
    return session
