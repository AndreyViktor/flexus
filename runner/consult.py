"""Commands that look at the recorded executions, the installed versions, the panel and the limits of the machine, and
the pause and the cancellation of an execution. None of them opens a session.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import datetime
import json
import os
import signal
import sys
import time
from typing import Callable

from runner import (cycle, executions, home, installations, limits, projects, releases, runtimes, state, status,
                    telemetry)
from runner.backlog import parse_tasks
from runner.checkouts import git
from runner.command_line import NO_MAXIMUM
from runner.delivery import BACKLOG
from runner.runtimes import Busy, exclusive
from runner.telemetry import mask

# Seconds that an immediate request waits for the signaled cycle. Its harness alone may take 10 to end.
SIGNAL_WAIT = 30


def describe_schedule(event: dict | None) -> str:
    if event is None:
        return "Nenhuma execução com retomada automática autorizada."
    used = f"{event['used']} de {event['limit']} retomadas automáticas"
    return f"{event['task']} · {event['stage']} · " + {
        cycle.WAIT: f"espera por {event['cause']} até {event['due']} · {used}.",
        cycle.RESUME: f"espera por {event['cause']} vencida em {event['due']} · {used}.",
        cycle.LIMIT: f"limite da retomada automática atingido · {used}. Continue com run --resume.",
        cycle.REFUSED: f"execução {event['state']}, causa {event['cause'] or 'não registrada'}: exige uma pessoa.",
    }[event["event"]]


def show_runtime(worktrees) -> None:
    if not worktrees.runtime.exists() and not worktrees.runtime.is_symlink():
        print(f"Runtime ainda não inicializado: {worktrees.runtime}")
    else:
        print(f"Runtime ativo: {worktrees.active()} · {worktrees.runtime}")
    versions = worktrees.validated()
    if versions:
        print(f"Commits validados:\n{versions}")


def show_versions(worktrees) -> None:
    """List the installed versions with their use, and the projects that are running. Nothing is locked or written."""
    if not worktrees.runtime.exists():
        return
    active = worktrees.active()
    uses, problems = installations.usage(worktrees)
    print("Versões instaladas:")
    for revision, paths in installations.installed(worktrees).items():
        notes = ["ativa"] if revision == active else []
        notes += [f"em execução em {use.root}" if use.state is None else f"execução pendente ({use.state}) em {use.root}"
                  for use in uses if use.revision == revision]
        if not notes:
            recorded = installations.records_use(worktrees.development, revision)
            notes = ["sem uso" if recorded else "uso desconhecido"]
        print(f"  {revision[:12]} · {', '.join(map(str, paths))} · {' · '.join(notes)}")
    running = [use for use in uses if use.state is None]
    if running:
        print("Projetos em execução:")
        for use in running:
            print(f"  {use.root} · {use.revision[:12]}")
    for problem in problems:
        print(f"Aviso: uso de versão não conferido: {problem}", file=sys.stderr, flush=True)


def show_execution(worktrees, target, args: argparse.Namespace) -> int:
    """Describe the recorded execution. It takes no lock and writes nothing, so a cycle may be running."""
    runtime = {"commit": worktrees.active() if worktrees.runtime.exists() else None}

    def read() -> dict:
        inputs = status.collect(target.common, target.home, target.execution or executions.PRINCIPAL)
        found = status.snapshot(inputs, datetime.datetime.now(datetime.timezone.utc))
        return {**found, "runtime": runtime}

    key = None
    if args.json:
        def render(found: dict) -> str:
            return json.dumps(found, sort_keys=True, ensure_ascii=False, indent=None if args.follow else 2)

        def key(found: dict) -> str:
            # The time of the query alone does not make a new line of --follow.
            return render({**found, "at": None})
    else:
        show_runtime(worktrees)
        show_versions(worktrees)
        render = status.text
    if args.follow:
        return status.follow(read, render, args.interval, key=key, write=lambda line: print(line, flush=True))
    if rendered := render(read()):
        print(rendered)
    return 0


def panel_command(worktrees, args: argparse.Namespace, locate: Callable) -> int:
    """Open, end or filter the panel of the machine. It takes no lock of a project and no slot.

    Locate returns the target of a project from its root.
    """
    if args.hide or args.show:
        root = (args.hide or args.show).resolve()
        (projects.hide if args.hide else projects.show)(worktrees.common, root)
        print(f"Projeto {'oculto no' if args.hide else 'de volta ao'} painel: {root}")
        return 0
    from panel import single

    if args.stop:
        print("Painel encerrado." if single.stop(worktrees.common) else "Não há painel aberto.")
        return 0
    data = home.data(worktrees.common)
    if args.project_dir:
        projects.remember(worktrees.common, locate(args.project_dir).project)
    # The internal repository of a package installation is not a project of the person.
    elif not (data and worktrees.development == data / releases.SOURCE):
        projects.remember(worktrees.common, worktrees.development)
    revision = worktrees.active()
    found, reused = single.open_panel(worktrees.common, runtimes.install(worktrees, revision), revision, args.port,
                                      args.allow_actions, args.enable_chat)
    address = single.address(found)
    print(f"Painel em {address} · {'já estava aberto' if reused else 'aberto agora'}")
    print(f"Ações: {'ligadas' if found['actions'] else 'desligadas'} · "
          f"Assistente: {'ligado' if found['chat'] else 'desligado'}. Encerre com panel --stop.")
    # Scripts and tests read the address without opening a window.
    if sys.stdout.isatty():
        import webbrowser

        webbrowser.open(address)
    return 0


def show_limits(worktrees, args: argparse.Namespace) -> int:
    changes = {name: value for name, value in (("executions", args.executions), ("gates", args.gates),
                                               ("excess", args.excess)) if value is not None}
    if changes.get("executions") == NO_MAXIMUM:
        changes["executions"] = None
    values = (limits.configure(worktrees.common, **changes) if changes else limits.settings(worktrees.common))
    print(f"Execuções simultâneas: {values['executions'] or 'sem máximo'} · "
          f"rodadas de gates simultâneas: {values['gates']} · excedente: {values['excess']}")
    return 0


def show_decisions(target, document: dict) -> None:
    """After a cancellation, list what the cycle left for a person to review."""
    task = document["task"]
    if not target.root.is_dir():
        print(f"O worktree {target.root} já foi removido, sem trabalho a revisar.")
        return
    try:
        found = {item.id: item.state for item in parse_tasks(git(target.root, "show", f"HEAD:{BACKLOG}"))}
        backlog = found.get(task["id"], "ausente")
    except (RuntimeError, ValueError):
        backlog = "ilegível no HEAD"
    print(f"Estado no backlog: {backlog}")
    for title, lines in (
            (f"Commits desde o início da tarefa, em {task['base'][:12]}",
             git(target.root, "log", "--no-show-signature", "--format=%h %s", f"{task['base']}..HEAD")),
            ("Alterações locais", git(target.root, "status", "--short", "--untracked-files=all", strip=False))):
        print(f"{title}:\n{mask(lines.rstrip())}" if lines else f"{title}: nenhum registro")
    print("Nada foi removido. Revise e mantenha os commits e as alterações, ou reverta-os, antes de deixar "
          f"{task['id']} em TODO para um novo ciclo.")


@dataclass(frozen=True)
class Order:
    """A pause or a cancellation of the recorded execution of a target."""
    target: object
    execution: state.Execution
    action: str
    immediate: bool
    reason: str | None

    @property
    def label(self) -> str:
        return {state.PAUSE: "Pausa", state.CANCEL: "Cancelamento"}[self.action]

    def require_idle(self, document: dict | None) -> None:
        """An immediate order does not apply while a session of the execution may still be running."""
        if document and self.immediate and document["state"] not in state.ENDED:
            state.require_idle(document, f"{self.label} {'recusado' if self.action == state.CANCEL else 'recusada'}")

    def conclude(self, requested: bool) -> None:
        """Runs with the lock. The cycle may have attended the request already."""
        wanted = state.REQUESTED[self.action]
        document = self.execution.load()
        self.require_idle(document)
        before = document["state"] if document else None
        self.execution.apply_request()
        changed = self.execution.apply(self.action, self.reason)
        document = self.execution.load()
        if document is None:
            raise RuntimeError("Não há execução registrada neste projeto.")
        # Without a request of this command, an execution that was already there is not a success.
        if document["state"] != wanted or not (changed or requested or before != wanted):
            raise RuntimeError(f"{self.label} sem efeito: a execução de {document['task']['id']} está "
                               f"{document['state']}.")
        print(f"Execução {wanted}: {document['task']['id']} · etapa {document['task']['stage']}")
        if self.action == state.CANCEL:
            show_decisions(self.target, document)
        else:
            print("Continue com run --resume ou encerre com cancel.")

    def request(self) -> bool:
        """Leave the order to the cycle that holds the lock. Return whether the cycle was signaled."""
        document = self.execution.load()
        runner = document.get("runner") if document else None
        active = state.recorded_process_active(runner)
        if not active:
            # The cycle died and its session may be what keeps the lock.
            self.require_idle(document)
        # Before the signal, so the cycle finds the request when it closes.
        self.execution.request(self.action, self.reason)
        if not (self.immediate and active):
            return False
        os.kill(runner["pid"], signal.SIGTERM)
        return True

    def attended(self, seconds: float) -> bool:
        """Try to conclude until the time ends. The cycle may also have ended after the first attempt."""
        deadline = time.monotonic() + seconds
        while True:
            try:
                with exclusive(self.target.home, self.target.root):
                    self.conclude(True)
                    return True
            except Busy:
                if time.monotonic() >= deadline:
                    return False
            time.sleep(0.1)


def control(target, action: str, immediate: bool, reason: str | None = None) -> None:
    """Apply a pause or a cancellation, or request it from the cycle that holds the lock."""
    records = telemetry.Telemetry(target.common / telemetry.DIRECTORY)
    order = Order(target, state.Execution(target.home / state.DIRECTORY, settled=records.request), action, immediate,
                  reason)
    # Closes the file of the events that this command writes.
    with records:
        try:
            with exclusive(target.home, target.root):
                return order.conclude(False)
        except Busy:
            pass
        if order.attended(SIGNAL_WAIT if order.request() else 0):
            return
        if immediate:
            raise RuntimeError(f"{order.label}: pedido registrado e ainda não atendido, porque o projeto "
                               f"{target.root} continua ocupado. Consulte status.")
        print(f"{order.label}: pedido registrado. Vale antes da próxima sessão. Consulte status.")


def close_executions(worktrees, target) -> None:
    """Remove what a cancellation left without work."""
    for root in executions.sweep(target.common):
        installations.forget(worktrees.common, root)
