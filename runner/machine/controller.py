"""The controller of the workers: their locks and slots, the signals it forwards and the queue of tick."""
from __future__ import annotations

import argparse
import contextlib
from dataclasses import dataclass, replace
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Callable

from flexus_config import workflows as profiles
from flexus_config.configuration import resolve_config
from runner import executions, installations, parallel
from runner.cycle.backlog import effective, parse_tasks
from runner.cycle.cycle import validate_selection
from runner.install import data_folder
from runner.machine import limits, projects, runbook
from runner.machine.locks import Busy, exclusive, single_cycle
from runner.runtimes import select, worker_command

# Seconds after which a tick with resumed cycles still open looks again for waits that are over. It stays below the
# interval of the scheduler, which starts no other tick while this one runs.
RESCAN_SECONDS = 300
# Exit codes of a worker that are not failures: done, pending for a person and waiting for the provider.
EXPECTED_CODES = (0, 2, 3)


class Signals:
    """Forward an interruption to every open worker and remember that it arrived."""

    def __init__(self) -> None:
        self.workers: list[subprocess.Popen] = []
        self.pending: int | None = None

    @property
    def received(self) -> bool:
        return self.pending is not None

    def __call__(self, signum, _) -> None:
        self.pending = signum
        for worker in list(self.workers):
            worker.send_signal(signum)

    def follow(self, worker: subprocess.Popen) -> None:
        """A worker created while the signal arrived receives it too."""
        self.workers.append(worker)
        if self.pending is not None:
            worker.send_signal(self.pending)


@dataclass
class Worker:
    target: object
    process: subprocess.Popen
    # The lock of the project, the slot of the execution and the record of the version in use.
    resources: contextlib.ExitStack


def _admit(resources: contextlib.ExitStack, target, occupy: Callable[..., int],
           stopped: Callable[[], bool], *, wait: bool) -> tuple[int, int]:
    """Take the lock of a principal checkout and a slot, and never hold the lock while waiting for the slot.

    The executions in worktrees hold slots and need this lock to integrate, so holding it would block both forever.
    """
    resources.enter_context(single_cycle(target.home, target.root))
    held = resources.enter_context(contextlib.ExitStack())
    lease = held.enter_context(exclusive(target.home, target.root))
    try:
        return lease, occupy(wait=False)
    except limits.Full:
        if not wait:
            raise
    held.close()
    slot = occupy(wait=True)
    # An integration or an operation of a person may hold the lock for a moment.
    while True:
        try:
            return held.enter_context(exclusive(target.home, target.root)), slot
        except Busy:
            if stopped():
                raise KeyboardInterrupt
            time.sleep(limits.POLL)


def _require_parallel(worktrees, args: argparse.Namespace, revision: str) -> None:
    if getattr(args, "parallel", None) and not executions.git(
            worktrees.development, "ls-tree", revision, "--", "runner/parallel.py"):
        raise RuntimeError(f"A versão {revision[:12]} não executa --parallel. Use uma versão mais nova.")


def _hold_principal(resources: contextlib.ExitStack, args: argparse.Namespace, target, occupy: Callable[..., int],
                    sweep: Callable[[], None], signals: Signals, *, wait: bool) -> tuple[int, ...]:
    """The locks of a principal checkout or of a recorded execution. Return what the worker inherits, the lock first."""
    if getattr(args, "dry_run", False):
        resources.enter_context(single_cycle(target.home, target.root))
        return (resources.enter_context(exclusive(target.home, target.root)),)
    # The worker keeps the slot if the controller dies. It does not need to know it, so any version counts.
    passed = _admit(resources, target, occupy, lambda: signals.received, wait=wait)
    if args.command != "experiment":
        sweep()
    if target.execution and not target.root.is_dir():
        raise RuntimeError(f"A execução {target.execution} não tem mais o worktree {target.root}.")
    return passed


def start(worktrees, args: argparse.Namespace, target, signals: Signals, *, wait: bool,
          announce: Callable[[], None] = lambda: None, planning: bool = False,
          extra: tuple[str, ...] = ()) -> Worker:
    """Open the worker of one project, with its lock, a slot of the machine and on its version.

    Without wait, a full machine raises Full. A dry run uses no slot. With --worktree, the execution is reserved
    first and the worker runs it, while the principal checkout is only read. Planning marks an execution of
    run --parallel that will reserve files, and extra arguments are repeated last to the worker.
    """
    if args.command == "tick" and not target.execution and runbook.pending(target.common):
        return _start_runbook(worktrees, target, signals, announce)
    resources = contextlib.ExitStack()
    dry_run = getattr(args, "dry_run", False)
    isolated = getattr(args, "worktree", False) and not dry_run

    def occupy(*, wait: bool = wait) -> int:
        slot, _ = limits.occupy(worktrees.common, limits.EXECUTIONS, wait=wait, stopped=lambda: signals.received)
        resources.callback(os.close, slot)
        return slot

    def sweep() -> None:
        for root in executions.sweep(target.common):
            installations.forget(worktrees.common, root)

    try:
        if isolated:
            revision = select(worktrees, target, False)
            if not executions.supported(worktrees.development, revision):
                raise RuntimeError(f"A versão {revision[:12]} não executa em worktree. Use uma versão mais nova.")
            sweep()
            # Before the reservation, so that a full machine leaves no worktree behind.
            slot = occupy()
            data = data_folder.data(worktrees.common)
            record, lease = resources.enter_context(executions.reserve(
                target.common, target.root, args.tasks[0], data and data_folder.task_prefix(data, target.root),
                planning=planning))
            target = replace(target, root=record.worktree, base=record.base, home=record.directory,
                             execution=record.id, origin=record.project)
            passed = (lease, slot)
        else:
            passed = _hold_principal(resources, args, target, occupy, sweep, signals, wait=wait)
            lease = passed[0]
            revision = (worktrees.active() if args.command == "experiment"
                        else select(worktrees, target, args.command == "tick" or args.resume))
        _require_parallel(worktrees, args, revision)
        # Recorded before the installation, so that a removal sees the use or the worktree is created again.
        resources.enter_context(installations.using(worktrees.common, target.root, target.home, revision))
        if args.command == "run" and not dry_run:
            remember(worktrees, target.project)
        # The child starts in the runtime, so a relative path is resolved here and repeated last.
        project = ["--project-dir", str(target.project)] if target.consumer else []
        chosen = ["--execution", target.execution] if target.execution else []
        scheduled = ["--resume", "--scheduled"] if args.command == "tick" else []
        command, directory = worker_command(
            worktrees, target, revision,
            ["_experiment" if args.command == "experiment" else "_cycle", revision, str(lease),
             *_forwarded(args.arguments), *project, *chosen, *scheduled, *extra])
        announce()
        process = subprocess.Popen(command, cwd=directory, pass_fds=passed)
    except BaseException:
        resources.close()
        raise
    signals.follow(process)
    return Worker(target, process, resources)


def _start_runbook(worktrees, target, signals: Signals, announce: Callable[[], None]) -> Worker:
    """The executor of a pending runbook instead of a worker. Each of its steps takes the locks that it needs."""
    project = ["--project-dir", str(target.root)] if target.consumer else []
    command = [sys.executable, "-I", "-B", str(worktrees.runtime / "scripts/flexus-worktree.py"), "_runbook",
               worktrees.active(), *project]
    announce()
    process = subprocess.Popen(command, cwd=worktrees.runtime)
    signals.follow(process)
    return Worker(target, process, contextlib.ExitStack())


def _forwarded(arguments: list[str]) -> list[str]:
    """Drop --execution, which the controller resolved. An earlier version does not know the option."""
    kept, skip = [], False
    for argument in arguments:
        if not skip and not argument.startswith("--exec"):
            kept.append(argument)
        skip = not skip and argument.startswith("--exec") and "=" not in argument
    return kept


def finish(worktrees, args: argparse.Namespace, worker: Worker, signals: Signals) -> int:
    """Wait for the worker and release what it held."""
    with worker.resources:
        code = worker.process.wait()
        signals.workers.remove(worker.process)
        target = worker.target
        if (target.consumer or target.execution) and (args.command == "tick" or args.command == "run" and not args.dry_run):
            register(worktrees, target)
    return code


def launch(worktrees, args: argparse.Namespace, target, signals: Signals) -> int:
    """Run the worker of one project to its end. Tick never waits for a slot."""
    if getattr(args, "parallel", None) and not args.dry_run:
        return run_parallel(worktrees, args, target, signals)
    return finish(worktrees, args, start(worktrees, args, target, signals, wait=args.command != "tick"), signals)


def run_parallel(worktrees, args: argparse.Namespace, target, signals: Signals) -> int:
    """Run up to args.parallel tasks of one project at the same time, each as an execution in a worktree.

    After a task that failed or waits, no other one opens, and those already open go on.
    """
    running: dict[str, Worker] = {}
    tried: set[str] = set()
    codes: list[int] = []

    def backlog() -> list:
        return parse_tasks(executions.git(target.root, "show", "HEAD:docs/TASKS.md"))

    # Refuses another run of this checkout, and another --parallel, while this one is open.
    with single_cycle(target.home, target.root):
        parallel.require_compatible(target.common)
        workflows = resolve_config(target.root)["workflows"]
        if args.tasks:
            validate_selection(effective(backlog()), args.tasks)
        maximum = args.max_tasks if args.max_tasks is not None else len(args.tasks or ()) or args.parallel
        if not 1 <= maximum <= 35:
            raise RuntimeError("--max-tasks deve estar entre 1 e 35.")
        opened = 0
        while True:
            while (len(running) < args.parallel and opened < maximum and not signals.received
                   and all(code in (0, 2) for code in codes)):
                tasks = backlog()
                # A task that a person runs by itself also counts while its process is alive.
                busy = [*running, *(record.task for record, _, _ in parallel.others(target.common, "")
                                    if executions._locked(record.directory) and record.task not in running)]
                task_id = parallel.following(tasks, args.tasks, tried, busy, workflows)
                if task_id is None:
                    break
                if held := executions.holder(target.common, task_id, None):
                    tried.add(task_id)
                    codes.append(2)
                    print(f"{task_id}: não aberta, está na execução {held}.", flush=True)
                    continue
                task = next(task for task in tasks if task.id == task_id)
                planned = parallel.PLANNER in workflows[profiles.selected(task)[0]]["roles"]
                own = argparse.Namespace(**{**vars(args), "worktree": True, "tasks": [task_id]})
                try:
                    # With a worker open, waiting for a slot of the machine could wait for its own.
                    running[task_id] = start(worktrees, own, target, signals, wait=not running, planning=planned,
                                             extra=("--tasks", task_id, "--max-tasks", "1"))
                except limits.Full:
                    if not running:
                        raise
                    break
                except KeyboardInterrupt:
                    break
                except (RuntimeError, OSError, ValueError, ImportError) as exc:
                    if not running:
                        raise
                    tried.add(task_id)
                    codes.append(1)
                    print(f"ERRO: {task_id}: {exc}", file=sys.stderr, flush=True)
                    break
                tried.add(task_id)
                opened += 1
            if not running:
                break
            while all(worker.process.poll() is None for worker in running.values()):
                time.sleep(0.05)
            for task_id, worker in list(running.items()):
                if worker.process.poll() is None:
                    continue
                del running[task_id]
                codes.append(finish(worktrees, args, worker, signals))
                print(f"Tarefa encerrada: {task_id} · código {codes[-1]}", flush=True)
    return _parallel_code(args, signals, tried, codes)


def _parallel_code(args: argparse.Namespace, signals: Signals, tried: set[str], codes: list[int]) -> int:
    """Exit code of run --parallel, after telling the listed tasks that it did not open."""
    if signals.received:
        return 130
    left = [task_id for task_id in args.tasks or () if task_id not in tried]
    if left:
        print(f"Não abertas: {', '.join(left)}.", flush=True)
    if any(code not in EXPECTED_CODES for code in codes):
        return 1
    if 3 in codes:
        return 3
    return 2 if 2 in codes or left else 0


def remember(worktrees, root: Path) -> None:
    """Show the project in the panel of the machine. A failure does not change the cycle."""
    try:
        projects.remember(worktrees.common, root)
    except OSError as exc:
        print(f"AVISO: {root} não foi registrado no painel: {exc}", file=sys.stderr)


def register(worktrees, target) -> None:
    """Keep the list of tick up to date. A failure does not change the result of the cycle."""
    try:
        projects.settle(worktrees.common, target.root, target.home)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"AVISO: o registro de {target.root} para o tick não foi atualizado: {exc}", file=sys.stderr)


def tick_every_project(worktrees, args: argparse.Namespace, signals: Signals,
                       locate: Callable[[Path | None], object]) -> int:
    """Tick Flexus and the registered projects, without one waiting for the cycle of another.

    Each project is a record, a root and a problem of the record. Flexus has no record and no root. A problem of one
    does not keep the others waiting.
    """
    def listed() -> list[tuple]:
        return [(None, None, None), *projects.registered(worktrees.common)]

    def key(item: tuple):
        record, root, problem = item
        return record if problem else root

    queue = listed()
    several = len(queue) > 1
    running: dict[Path | None, Worker] = {}
    codes: list[int] = []
    # What failed in this tick is left to the next one.
    failed: set = set()
    scanned = time.monotonic()
    while True:
        full = []
        for item in queue:
            if signals.received:
                break
            record, root, problem = item
            # Its execution was closed by the sweep of an earlier item.
            if record and not record.exists():
                continue
            if problem:
                print(f"ERRO: registro de projeto ilegível em {record}: {problem}", file=sys.stderr, flush=True)
                codes.append(1)
                failed.add(key(item))
                continue
            name = root or worktrees.development

            def announce(name=name) -> None:
                if several:
                    print(f"Projeto: {name}", flush=True)

            try:
                running[root] = start(worktrees, args, locate(root), signals, wait=False, announce=announce)
            except limits.Full:
                full.append(item)
            except Busy as exc:
                announce()
                print(exc, flush=True)
                codes.append(0)
            except (RuntimeError, OSError, ValueError, ImportError) as exc:
                announce()
                origin = f" Registro: {record}" if record else ""
                print(f"ERRO: {name}: {exc}{origin}", file=sys.stderr, flush=True)
                codes.append(1)
                failed.add(key(item))
        queue = full
        if not running:
            break
        deadline = time.monotonic() + 1
        while time.monotonic() < deadline and all(worker.process.poll() is None for worker in running.values()):
            time.sleep(0.05)
        for root, worker in list(running.items()):
            if worker.process.poll() is None:
                continue
            del running[root]
            codes.append(finish(worktrees, args, worker, signals))
            if codes[-1] not in EXPECTED_CODES:
                failed.add(root)
            if several:
                print(f"Projeto encerrado: {root or worktrees.development} · código {codes[-1]}", flush=True)
        if running and time.monotonic() - scanned >= RESCAN_SECONDS:
            scanned = time.monotonic()
            known = {*running, *failed, *map(key, queue)}
            found = [item for item in listed() if key(item) not in known]
            several = several or any(root is not None for _, root, _ in found)
            queue += found
    if signals.received:
        return 130
    for _, root, _ in queue:
        print(f"Sem vaga para {root or worktrees.development}: fica para o próximo tick.", flush=True)
    if any(code not in EXPECTED_CODES for code in codes):
        return 1
    return next((code for code in (3, 2) if code in codes), 0)
