#!/usr/bin/env python3
"""Gerencie o worktree estável que executa o backlog do Flexus ou de um consumidor."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import os
from pathlib import Path
import signal
import sys
from typing import TYPE_CHECKING, Callable

# imports internos: main define o caminho dos módulos ao iniciar, e cada comando carrega só o que usa
if TYPE_CHECKING:
    # Names of the annotations.
    from runner.context.pinned_prompt import Instructions
    from runner.cycle.cycle import Schedule
    from runner.gates import gates
    from runner.machine.targets import Target

ENTRY = Path("scripts/flexus-worktree.py")
LEGACY = Path("scripts/run-codex-tasks.py")
CATALOG = "quality-gates/dogfood.json"
CONSUMER_CATALOG = "quality-gates/project.json"
METHODOLOGY = "quality-gates/methodology.json"
INSTRUCTIONS = (
    "agents/codex-executor.md",
    "AGENTS.md",
    "docs/WORKFLOW.md",
    "docs/ENGINEERING-STANDARDS.md",
    "methodology/ENGINEERING-STANDARDS.md",
)
# Rules owned by the project whose backlog runs. The other instructions always come from the runtime.
LOCAL_INSTRUCTIONS = ("AGENTS.md", "docs/ENGINEERING-STANDARDS.md")
ROLE_INSTRUCTIONS = {role: f"agents/{role}.md" for role in ("technical_planner", "tester", "developer", "reviewer")}
# The second review of a critical profile follows the instructions of the reviewer, with an agent of its own.
ROLE_INSTRUCTIONS["second_reviewer"] = ROLE_INSTRUCTIONS["reviewer"]
VALIDATED = "refs/flexus/validated"
# The cycle ended in a wait for quota or provider. 2 already reports pending items.
WAITING_EXIT = 3


def git(root: Path, *args: str, strip: bool = True) -> str:
    """Imported on use, because main sets the path of the modules."""
    from runner.cycle import checkouts

    return checkouts.git(root, *args, strip=strip)


@dataclass(frozen=True)
class Worktrees:
    development: Path
    runtime: Path
    common: Path

    @classmethod
    def locate(cls, source: Path) -> Worktrees:
        fields = git(source, "worktree", "list", "--porcelain", "-z").split("\0")
        development = Path(fields[0].removeprefix("worktree ")).resolve()
        common = Path(git(source, "rev-parse", "--path-format=absolute", "--git-common-dir"))
        from runner.install import data_folder

        runtime = data_folder.stable(development, common)
        if source not in (development, runtime):
            from runner.runtimes import is_version_worktree

            # A migration interrupted halfway leaves worktrees on both sides.
            data_folder.data(common)
            if not is_version_worktree(runtime, source):
                raise RuntimeError("Use o checkout principal do Flexus ou seu worktree de execução.")
            # The worker of a version treats its own worktree as the runtime.
            runtime = source
        return cls(development, runtime, common)

    @property
    def lock_path(self) -> Path:
        """Lock of Flexus itself. A consumer has its own, in its Git directory."""
        from runner.machine.locks import lock_path

        return lock_path(self.common)

    def approved(self, revision: str) -> bool:
        return git(self.development, "for-each-ref", "--format=%(objectname)",
                   f"{VALIDATED}/{revision}") == revision

    def approve(self, revision: str) -> None:
        git(self.development, "update-ref", f"{VALIDATED}/{revision}", revision)

    def validated(self) -> str:
        """The validated commits, one per line."""
        return git(self.development, "for-each-ref", "--format=%(objectname)", VALIDATED)

    def active(self) -> str:
        registered = git(self.development, "worktree", "list", "--porcelain", "-z").split("\0")
        if self.runtime.is_symlink() or f"worktree {self.runtime}" not in registered:
            raise RuntimeError("Runtime ausente ou inválido. Confira `status` e `init`.")
        from runner.cycle import reading

        state = reading.checkout(self.runtime, "--ignored")
        revision = state.head or git(self.runtime, "rev-parse", "HEAD")
        if state.branch != "HEAD" or not self.approved(revision):
            raise RuntimeError("O runtime deve estar em um commit validado e com HEAD destacado.")
        if state.dirty:
            raise RuntimeError("O worktree de execução contém alterações locais. Revise o runtime.")
        return revision

    def require_active(self, expected: str) -> None:
        if self.active() != expected:
            raise RuntimeError("O commit do runtime mudou durante a operação.")

    def resolve(self, reference: str) -> str:
        return git(self.development, "rev-parse", "--verify", "--end-of-options", f"{reference}^{{commit}}")


def project_catalog(root: Path, revision: str, path: str, stages: tuple[str, ...]) -> gates.Catalog:
    from runner.cycle.checkouts import tracked
    from runner.gates import gates

    text = tracked(root, revision, path)
    if text is None:
        raise RuntimeError(f"{revision[:12]} não contém o catálogo de gates {path}.")
    project = gates.read_catalog(text, f"{revision[:12]}:{path}", gates.PROJECT)
    for stage in stages:
        if not any(gate.required and stage in gate.stages for gate in project.gates):
            raise RuntimeError(f"{revision[:12]}:{path} não tem gate obrigatório na etapa {stage}.")
    return project


def catalog(worktrees: Worktrees, revision: str, consumer: Target | None = None) -> gates.Catalog:
    """Join the methodology of a Flexus commit with its own project gates or with those of a consumer."""
    from runner.gates import gates
    from runner.install.runtime_files import runtime_files

    # Verify that the runtime entry points, instruction sources and declared packages are tracked regular files.
    refused = f"{revision[:12]} não contém os arquivos do runtime de dogfooding"
    try:
        runtime_files(worktrees.development, revision)
    except RuntimeError as error:
        raise RuntimeError(f"{refused}: {error}") from None
    for path in map(str, (ENTRY, LEGACY, CATALOG, *INSTRUCTIONS, *ROLE_INSTRUCTIONS.values())):
        entry = git(worktrees.development, "ls-tree", revision, "--", path)
        if not entry.startswith("100"):
            raise RuntimeError(f"{refused}: {path} precisa ser um arquivo regular rastreado.")
    methodology = gates.read_catalog(git(worktrees.development, "show", f"{revision}:{METHODOLOGY}"),
                                     f"{revision[:12]}:{METHODOLOGY}", gates.METHODOLOGY)
    if consumer:
        return methodology.joined(project_catalog(consumer.root, consumer.base, CONSUMER_CATALOG, ("task",)))
    return methodology.joined(project_catalog(worktrees.development, revision, CATALOG, ("task", "release")))


def read_instructions(worktrees: Worktrees, revision: str, target: Target) -> Instructions:
    """Read each instruction. A consumer brings its own local rules, which are optional."""
    from runner.context.pinned_prompt import Instructions
    from runner.cycle.checkouts import tracked

    texts = {}
    for path in (*INSTRUCTIONS, *ROLE_INSTRUCTIONS.values()):
        local = target.consumer and path in LOCAL_INSTRUCTIONS
        text = tracked(target.root, target.base, path) if local else git(worktrees.runtime, "show", f"{revision}:{path}")
        if text is not None:
            texts[path] = f"## {path}\n{text}"
    return Instructions(texts, INSTRUCTIONS, ROLE_INSTRUCTIONS, LOCAL_INSTRUCTIONS if target.consumer else ())


def run_scheduled(worktrees: Worktrees, revision: str, args: argparse.Namespace) -> int:
    from runner.cycle.cycle import Schedule

    schedule = Schedule()
    try:
        return run_cycle(worktrees, revision, args, schedule)
    except Exception as exc:
        schedule.refuse(exc)
        raise


def run_cycle(worktrees: Worktrees, revision: str, args: argparse.Namespace, schedule: Schedule | None = None, *,
              experiment: Target | None = None, observe: Callable[[str], None] | None = None) -> int:
    """With a schedule, continue the recorded execution only if its wait is over and the operator authorized it.

    An experiment target is a disposable repository: its agents come from the development configuration and its
    sessions are recorded in the telemetry of the development. Observe receives the name of the telemetry cycle.
    """
    from runner.machine.targets import cycle_target, require_lock

    target = experiment or cycle_target(worktrees, revision, args)
    # An experiment holds the lock of Flexus, not one of its disposable repository.
    require_lock(worktrees.common if experiment else target.home, args.lease, target.root)
    worktrees.require_active(revision)
    from runner.cycle.cycle import RESUME
    from runner.cycle.cycle_start import CycleStart
    from runner.cycle.options import choose, refuse
    from runner.machine.consult import describe_schedule

    refuse(args, bool(schedule))
    start = CycleStart(worktrees, revision, args, target, schedule, bool(experiment), Path(__file__).resolve())
    start.attend_request()
    if schedule:
        event = start.decide()
        print(describe_schedule(event), flush=True)
        if not event or event["event"] != RESUME:
            return 0
    start.require_ready()
    start.locate_stop()
    target = start.target
    pinned = catalog(worktrees, revision, target if target.consumer else None)
    instructions = read_instructions(worktrees, revision, target)
    choice = choose(args, start.document)
    start.announce(choice)
    files = start.reserved_files()
    resolved = start.resolve(choice, observe)
    result = start.run(choice, resolved, files, pinned, instructions)
    worktrees.require_active(revision)
    return result


def start_experiment(worktrees: Worktrees, revision: str, args: argparse.Namespace) -> int:
    from runner.records.experiment_run import Runtime, run_experiment

    runtime = Runtime(worktrees, revision, catalog=lambda: catalog(worktrees, revision),
                      instructions=lambda target: read_instructions(worktrees, revision, target), run_cycle=run_cycle)
    return run_experiment(runtime, args)


def schedule(worktrees: Worktrees, args: argparse.Namespace) -> int:
    """Print a job that calls tick, or check its environment. It takes no lock, writes nothing and installs nothing."""
    from runner.machine import scheduler

    checking = args.action == "check"
    if checking:
        findings = [scheduler.check_python()]
        # Nothing else can be resolved without the configuration dependencies.
        if findings[0][0] == scheduler.FAILURE:
            print(" · ".join(findings[0]))
            return 1
    from flexus_config.configuration import resolve_config
    from providers import resolve_agents
    from runner.machine.targets import locate_target

    target = locate_target(worktrees, args.project_dir)
    settings = resolve_config(target.root)
    # The job may run a task of any profile, so its PATH covers the harnesses of all of them.
    harnesses = list(dict.fromkeys(agent.harness for profile in (None, *settings["workflows"])
                                   for agent in resolve_agents(settings, args.harness, profile).values()))
    executables = [harness.executable for harness in harnesses]
    declared = scheduler.environment(executables)
    if checking:
        findings += scheduler.check(declared, harnesses, target.root, target.common)
        for finding in findings:
            print(" · ".join(finding))
        return int(any(status == scheduler.FAILURE for status, *_ in findings))
    scheduler.require_tools(declared, executables)
    tick = [sys.executable, str(worktrees.runtime / ENTRY), "tick",
            *(["--project-dir", str(target.root)] if target.consumer else [])]
    write = {"launchd": scheduler.launchd, "cron": scheduler.cron}[args.action]
    print(write(target.root, declared, scheduler.script(tick, target.common)).rstrip("\n"))
    return 0


def require_fixed(worktrees: Worktrees, source: Path) -> None:
    if source != worktrees.runtime:
        raise RuntimeError(f"Use a CLI fixada em {worktrees.runtime / ENTRY}.")


def keep_index() -> None:
    """A query must not refresh the index of a checkout that a session may be using."""
    os.environ["GIT_OPTIONAL_LOCKS"] = "0"


def adopt_command(worktrees: Worktrees, source: Path, args: argparse.Namespace) -> int:
    from runner.install import releases
    from runner.install.activation import activate
    from runner.machine.locks import exclusive

    if source != worktrees.development:
        raise RuntimeError("A adoção de um pacote parte do repositório interno.")
    with exclusive(worktrees.common, worktrees.development):
        releases.adopt(worktrees, args.revision, activate)
    return 0


def migrate_command(worktrees: Worktrees, source: Path, args: argparse.Namespace) -> int:
    from runner import home
    from runner.machine.locks import exclusive

    if source != worktrees.development:
        raise RuntimeError("Migre pelo checkout de desenvolvimento.")
    if not args.apply:
        keep_index()
        home.migrate(worktrees, args.home, False)
        return 0
    with exclusive(worktrees.common, worktrees.development):
        home.migrate(worktrees, args.home, True)
    return 0


def interrupt_once() -> None:
    """Turn the first SIGINT or SIGTERM into an interruption. The following ones do not cut what it closes."""
    interrupted = False

    def interrupt(*_):
        nonlocal interrupted
        if not interrupted:
            interrupted = True
            raise KeyboardInterrupt

    for kind in (signal.SIGINT, signal.SIGTERM):
        signal.signal(kind, interrupt)


def worker_command(worktrees: Worktrees, source: Path, args: argparse.Namespace) -> int:
    """The child process of the controller, for a cycle or an execution of the experiment."""
    if source != worktrees.runtime:
        raise RuntimeError("A execução interna deve partir do worktree estável.")
    from providers.contract import Waiting
    from runner.records.telemetry import MaskedStream

    # Errors, warnings and reasons may carry text of a session. The handlers of main also write here.
    sys.stdout, sys.stderr = MaskedStream(sys.stdout), MaskedStream(sys.stderr)
    interrupt_once()
    try:
        if args.command == "_experiment":
            return start_experiment(worktrees, args.revision, args)
        return (run_scheduled if args.scheduled else run_cycle)(worktrees, args.revision, args)
    except Waiting as exc:
        print(f"ESPERA: {exc}", file=sys.stderr)
        return WAITING_EXIT


def panel_worker(worktrees: Worktrees, _source: Path, args: argparse.Namespace) -> int:
    keep_index()
    from panel import single
    from runner.install import data_folder

    single.run(worktrees.common, data_folder.stable(worktrees.development, worktrees.common), args.revision, args.port,
               args.allow_actions, args.enable_chat)
    return 0


def query_command(worktrees: Worktrees, source: Path, args: argparse.Namespace) -> int:
    """The commands that take no lock of a project. Only seen writes, in the ledger of the person."""
    from runner.machine import consult
    from runner.machine.targets import chosen_target
    from scripts.panel_command import panel_command

    keep_index()
    if args.command == "status":
        return consult.show_execution(worktrees, chosen_target(worktrees, args), args)
    require_fixed(worktrees, source)
    return {"panel": panel_command, "schedule": schedule, "limits": consult.show_limits, "seen": consult.mark_seen}[args.command](
        worktrees, args)


def control_command(worktrees: Worktrees, source: Path, args: argparse.Namespace) -> int:
    from runner.machine.consult import close_executions, control
    from runner.machine.targets import chosen_target

    keep_index()
    require_fixed(worktrees, source)
    target = chosen_target(worktrees, args)
    control(target, args.command, args.command == "cancel" or args.now, getattr(args, "reason", None))
    if args.command == "cancel":
        close_executions(worktrees, target)
    return 0


def launch_command(worktrees: Worktrees, source: Path, args: argparse.Namespace) -> int:
    from runner.machine import controller
    from runner.machine.targets import locate_target, run_target

    require_fixed(worktrees, source)
    signals = controller.Signals()
    for kind in (signal.SIGINT, signal.SIGTERM):
        signal.signal(kind, signals)
    if args.command == "tick" and not args.project_dir and not args.execution:
        return controller.tick_every_project(worktrees, args, signals, lambda root: locate_target(worktrees, root))
    return controller.launch(worktrees, args, run_target(worktrees, args), signals)


def experiment_command(worktrees: Worktrees, source: Path, args: argparse.Namespace) -> int:
    if args.authorize_cost:
        return launch_command(worktrees, source, args)
    from runner.records.experiment_run import experiment_plan

    # Only the plan: no lock, no session and nothing written.
    keep_index()
    return experiment_plan(worktrees)


def release_command(worktrees: Worktrees, source: Path, args: argparse.Namespace) -> int:
    from runner.install import packaging

    require_fixed(worktrees, source)
    packaging.release(worktrees, args.ref, args.output)
    return 0


def remove_command(worktrees: Worktrees, source: Path, args: argparse.Namespace) -> int:
    from runner import installations

    require_fixed(worktrees, source)
    # Without the lock of Flexus: each project, Flexus included, is checked under its own.
    revision = worktrees.resolve(args.ref)
    path = installations.remove(worktrees, revision, confirm_unknown=args.confirm_unknown)
    print(f"Versão removida: {revision} · {path}. O commit continua validado, e a versão é reinstalada "
          "no próximo uso.")
    return 0


def version_command(worktrees: Worktrees, source: Path, args: argparse.Namespace) -> int:
    """init, promote and rollback, which change the active version."""
    from runner.install.activation import activate, validate_and_activate
    from runner.machine.locks import exclusive

    with exclusive(worktrees.common, worktrees.development):
        if args.command == "init":
            if source != worktrees.development:
                raise RuntimeError("Inicialize o runtime pelo checkout de desenvolvimento.")
            validate_and_activate(worktrees, args.ref, catalog, initialize=True, folder=args.home)
            return 0
        require_fixed(worktrees, source)
        worktrees.active()
        if args.command == "promote":
            validate_and_activate(worktrees, args.ref, catalog, initialize=False)
            return 0
        revision = worktrees.resolve(args.ref)
        if not worktrees.approved(revision):
            raise RuntimeError("Rollback exige um commit anteriormente validado.")
        activate(worktrees, revision)
    return 0


COMMANDS = {
    "status": query_command, "panel": query_command, "schedule": query_command, "limits": query_command, "seen": query_command,
    "pause": control_command, "cancel": control_command,
    "init": version_command, "promote": version_command, "rollback": version_command,
    "migrate": migrate_command, "remove": remove_command, "release": release_command,
    "run": launch_command, "tick": launch_command, "experiment": experiment_command,
    "_cycle": worker_command, "_experiment": worker_command, "_adopt": adopt_command, "_panel": panel_worker,
}


def dispatch(source: Path, args: argparse.Namespace) -> int:
    from runner.install import data_folder
    from runner.runtimes import is_version_worktree

    worktrees = Worktrees.locate(source)
    stable = data_folder.stable(worktrees.development, worktrees.common)
    if args.command not in ("_cycle", "_panel") and is_version_worktree(stable, source):
        raise RuntimeError(f"Use a CLI fixada em {stable / ENTRY}.")
    if args.command not in ("init", "migrate", "_adopt"):
        # An interrupted installation or migration would create state on the wrong side.
        data_folder.data(worktrees.common)
    return COMMANDS[args.command](worktrees, source, args)


def main() -> int:
    try:
        # The runner depends on it. The launcher repeats this message, because it imports nothing of the runtime.
        import fcntl  # noqa: F401
    except ImportError:
        print(("ERRO: o Flexus não roda no Windows nativo, porque o sandbox dos agentes não funciona nele. Instale o "
              "WSL2 e use o Flexus dentro dele, conforme o guia: "
              "https://github.com/AndreyViktor/flexus/blob/main/docs/INSTALLATION.md#windows-pelo-wsl2"), file=sys.stderr)
        return 1
    source = Path(__file__).resolve().parents[1]
    # Modules come from the checkout of this file, which must stay free of bytecode when it is the runtime.
    # The cycle starts in isolated mode, so no other checkout is importable there.
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(source))
    # Private entry that a session runs on its own delivery. It takes no lock and needs no runtime to be located.
    if sys.argv[1:2] == ["_check"]:
        from runner.delivery import checking

        return checking.main(sys.argv[2:])
    from runner.command_line import parse
    from runner.machine.locks import Busy

    args = parse(sys.argv[1:], __doc__, source)
    # SIGINT inherited as ignored, as in a launch in the background, would keep promote and the other commands
    # from stopping. The commands that forward or handle it replace this handler.
    signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        return dispatch(source, args)
    except KeyboardInterrupt:
        print("Execução interrompida.", file=sys.stderr)
        return 130
    except Busy as exc:
        if args.command == "tick":
            # Whoever holds the lock does the work. The next tick looks again.
            print(exc)
            return 0
        print(f"ERRO: {exc}", file=sys.stderr)
        return 1
    except (RuntimeError, OSError, ValueError, ImportError) as exc:
        print(f"ERRO: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
