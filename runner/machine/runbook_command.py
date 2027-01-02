"""The commands of a runbook that a person runs, and the executor that they and tick open."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import signal
import sys
from typing import Callable

from runner.command_line import parse
from runner.cycle.backlog import parse_tasks
from runner.cycle.checkouts import git
from runner.machine import controller, runbook, runbook_plan
from runner.machine.runbook_run import INTERRUPTED_CODE, Executor
from runner.machine.targets import locate_target, run_target
from runner.records import notices, telemetry

ENTRY = "scripts/flexus-worktree.py"
STATES = {runbook.OPEN: "aberto", runbook.WAITING: "esperando uma pessoa", runbook.STOPPED: "parado",
          runbook.FINISHED: "concluído", runbook.CLOSED: "encerrado"}
STEPS = {runbook.PENDING: "pendente", runbook.RUNNING: "iniciado", runbook.DONE: "concluído"}


def runbook_command(worktrees, args: argparse.Namespace, promote: Callable[[str], object]) -> int:
    """Also the private entry _runbook, with which the executor and tick start the next step."""
    private = args.command == "_runbook"
    if private:
        worktrees.require_active(args.revision)
    elif args.action == "show":
        # A query must not refresh the index of a checkout that a session may be using.
        os.environ["GIT_OPTIONAL_LOCKS"] = "0"
    target = locate_target(worktrees, args.project_dir)
    if target.execution:
        raise RuntimeError("O roteiro é do checkout principal do projeto, e não de um worktree de execução.")
    book = runbook.Runbook(target.common)
    if private or args.action in ("authorize", "resume"):
        if not private:
            _open(book, target, args.action)
        return _execute(worktrees, target, promote, person=not private and args.action == "resume")
    if args.action == "set":
        book.set_draft(args.harness, runbook_plan.parse_steps(args.steps))
    elif args.action == "stop":
        print(book.stop())
    elif args.action == "close":
        book.close()
        print("Roteiro encerrado. Um ciclo em execução segue até o próprio fim.")
    if args.action in ("set", "show"):
        _show(book, target)
    return 0


def _problems(target, steps: list[dict], started: int) -> list[str]:
    tasks = parse_tasks(git(target.root, "show", "HEAD:docs/TASKS.md"))
    return [f"Passo {number}: {reason}." for number, reason in
            runbook_plan.problems(steps, tasks, consumer=target.consumer, started=started)]


def _open(book: runbook.Runbook, target, action: str) -> None:
    if action == "resume":
        book.resume()
        return
    authorized = book.authorize(lambda steps, started: _problems(target, steps, started))
    print("Autorizado:")
    _list(authorized["steps"])


def _list(steps: list[dict]) -> None:
    for number, step in enumerate(steps, 1):
        ran = f" · {STEPS[step['state']]}" if "state" in step else ""
        print(f"  {number}. {runbook.describe(step)}{ran}", flush=True)


def _show(book: runbook.Runbook, target) -> None:
    document = book.load()
    draft, authorized = document["draft"], document["authorized"]
    print(f"Roteiro de {target.root}")
    if draft:
        print(f"Rascunho ({draft['harness']}):")
        _list(draft["steps"])
        for problem in _problems(target, draft["steps"], len(runbook.started(authorized))):
            print(f"  Problema · {problem}")
    else:
        print("Sem rascunho.")
    if not authorized:
        print("Nada autorizado.")
        return
    reason = authorized["reason"]
    where = f" no passo {authorized['stopped']}" if authorized["stopped"] else ""
    why = f": {runbook.REASONS[reason]}" if reason else ""
    waiting = f" · espera até {authorized['waiting']}" if authorized["waiting"] else ""
    stopping = " · para depois do passo atual" if authorized["stop_after"] else ""
    print(f"Autorizado em {authorized['at']} ({authorized['harness']}) · {STATES[authorized['state']]}{where}{why}"
          f"{waiting}{stopping}")
    _list(authorized["steps"])


def _execute(worktrees, target, promote: Callable[[str], object], *, person: bool) -> int:
    # SIGTERM interrupts like SIGINT, also while a promotion runs.
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    project = ["--project-dir", str(target.root)] if target.consumer else []
    policy = notices.load((target.root, target.common, worktrees.development, worktrees.common, worktrees.runtime))
    notifier = notices.Notices(policy, target.common / telemetry.DIRECTORY, target.root.name) if policy else None

    def notify(name: str) -> None:
        if notifier:
            notifier.runbook(name)

    executor = Executor(target.root, promote=promote, launch=lambda given: _launch(worktrees, [*given, *project]),
                        replace=lambda: _replace(worktrees, project), notify=notify, active=worktrees.active)
    # Tick visits a consumer with an open runbook, even if this process dies before its first cycle.
    if target.consumer:
        controller.register(worktrees, target)
    try:
        return executor.run(person=person)
    finally:
        if target.consumer:
            controller.register(worktrees, target)


def _launch(worktrees, arguments: list[str]) -> int:
    """Run the controller of run or tick in this process, which forwards the signals to its worker."""
    args = parse(arguments, "", worktrees.runtime)
    signals = controller.Signals()
    kinds = (signal.SIGINT, signal.SIGTERM)
    for kind in kinds:
        signal.signal(kind, signals)
    try:
        code = controller.launch(worktrees, args, run_target(worktrees, args), signals)
    finally:
        for kind in kinds:
            signal.signal(kind, signal.default_int_handler)
    return INTERRUPTED_CODE if signals.received else code


def _replace(worktrees, project: list[str]) -> None:
    """Become the executor of the active version, with the same process and signals."""
    sys.stdout.flush()
    sys.stderr.flush()
    command = [sys.executable, "-I", "-B", str(Path(worktrees.runtime) / ENTRY), "_runbook", worktrees.active(),
               *project]
    os.execv(sys.executable, command)
