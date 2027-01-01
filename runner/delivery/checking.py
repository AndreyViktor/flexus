"""Check the delivery of the open session with the rules of the Runner, before the session ends (T113).

The session that wrote the handoff runs it on its own commit. The recorded execution is replayed up to the open role,
and the commit goes through the same reading and acceptance that follow the session. Nothing is written, no gate or
RED runs, and the Runner checks everything again afterwards, without reading what this command said.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path

from flexus_config.configuration import ConfigError
from runner import executions
from runner.cycle.backlog import parse_tasks
from runner.cycle.reading import git
from runner.delivery.delivery import Delivery
from runner.delivery.flow import Flow
from runner.delivery.outcomes import HumanWait, _Reached
from runner.delivery.resumption import check_record
from runner.delivery.roles import BACKLOG
from runner.machine import state
from runner.records import telemetry

NOT_RUN = "Este comando não roda gates nem RED, e o Runner confere tudo de novo depois da sessão."


def _skip(*_) -> None:
    """Stand for the gates and the RED, which only the Runner runs."""


def check(root: Path, before: str) -> str:
    """Return the role whose delivery the Runner would accept from HEAD. Before is HEAD before the session."""
    common = Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    found = executions.at(common, root)
    claims = executions.Claims(common, found.id if found else None)
    execution = state.Execution(executions.home(common, root) / state.DIRECTORY, claims=claims)
    document = execution.load()
    if document is None:
        raise RuntimeError(f"Nenhuma execução registrada em {root}.")
    task_id, base = document["task"]["id"], document["task"]["base"]
    task = next((item for item in parse_tasks(git(root, "show", f"{base}:{BACKLOG}")) if item.id == task_id), None)
    if task is None:
        raise RuntimeError(f"{task_id} não está em {BACKLOG} no commit inicial da tarefa.")
    resumption = check_record(root, task_id, document, claims.refs)
    # A delivery without agents or directory: it can neither open a session nor record anything.
    delivery = Delivery(root, {}, _skip, _skip, _skip, execution=state.Execution(claims=claims),
                        check_feature=_skip)
    try:
        Flow(delivery, task, resumption, preview=True, before=before).run()
    except _Reached as point:
        return point.role
    raise RuntimeError(f"{task_id}: não há sessão aberta no estado registrado.")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="_check", description="confere a entrega da sessão aberta, sem gravar")
    parser.add_argument("project", type=Path, help="raiz do checkout em que a sessão trabalha")
    parser.add_argument("before", help="HEAD antes da sessão")
    args = parser.parse_args(argv)
    # git status refreshes the index unless told otherwise.
    os.environ["GIT_OPTIONAL_LOCKS"] = "0"
    try:
        role = check(args.project.resolve(), args.before)
    except HumanWait:
        print(f"Conferência aprovada: a tarefa registra espera humana. {NOT_RUN}")
    except (ConfigError, RuntimeError, OSError, ValueError) as exc:
        # The reason has a line of its own, the same that the Runner would report.
        print(f"Conferência reprovada:\n{telemetry.mask(str(exc))}")
        return 1
    else:
        print(f"Conferência aprovada: entrega de {role}. {NOT_RUN}")
    return 0
