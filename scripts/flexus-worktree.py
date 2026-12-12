#!/usr/bin/env python3
"""Gerencie o worktree estável que executa o backlog do Flexus."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
import os
from pathlib import Path
import subprocess
import sys

ENTRY = Path("scripts/flexus-worktree.py")
LEGACY = Path("scripts/run-codex-tasks.py")
CATALOG = "quality-gates/dogfood.json"
METHODOLOGY = "quality-gates/methodology.json"
EXECUTION = (
    METHODOLOGY,
    "schemas/gates-0.1.0.schema.json",
    "runner/gates.py",
    "runner/backlog.py",
    "runner/cycle.py",
    "runner/delivery.py",
    "runner/telemetry.py",
    "schemas/handoff-0.1.0.schema.json",
    "providers/__init__.py",
    "providers/contract.py",
    "providers/codex.py",
    "providers/claude_code.py",
    "flexus_config/configuration.py",
    "defaults/flexus-0.1.0.json",
    "schemas/flexus-0.1.0.schema.json",
)
INSTRUCTIONS = (
    "agents/codex-executor.md",
    "AGENTS.md",
    "docs/WORKFLOW.md",
    "docs/ENGINEERING-STANDARDS.md",
    "methodology/ENGINEERING-STANDARDS.md",
)
ROLE_INSTRUCTIONS = {role: f"agents/{role}.md" for role in ("technical_planner", "tester", "developer", "reviewer")}
VALIDATED = "refs/flexus/validated"


def git(root: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=root, text=True, encoding="utf-8", capture_output=True,
    )
    if result.returncode:
        raise RuntimeError(f"git {' '.join(args)}: {result.stderr.strip() or result.stdout.strip()}")
    return result.stdout.strip()


@dataclass(frozen=True)
class Worktrees:
    development: Path
    runtime: Path
    common: Path

    @classmethod
    def locate(cls, source: Path) -> Worktrees:
        fields = git(source, "worktree", "list", "--porcelain", "-z").split("\0")
        development = Path(fields[0].removeprefix("worktree ")).resolve()
        runtime = development.with_name(f"{development.name}-runtime")
        if source not in (development, runtime):
            raise RuntimeError("Use o checkout principal do Flexus ou seu worktree de execução.")
        common = Path(git(source, "rev-parse", "--path-format=absolute", "--git-common-dir"))
        return cls(development, runtime, common)

    @property
    def lock_path(self) -> Path:
        return self.common / "flexus-runtime.lock"

    def approved(self, revision: str) -> bool:
        return git(self.development, "for-each-ref", "--format=%(objectname)",
                   f"{VALIDATED}/{revision}") == revision

    def active(self) -> str:
        registered = git(self.development, "worktree", "list", "--porcelain", "-z").split("\0")
        if self.runtime.is_symlink() or f"worktree {self.runtime}" not in registered:
            raise RuntimeError("Runtime ausente ou inválido. Confira `status` e `init`.")
        branch = git(self.runtime, "rev-parse", "--abbrev-ref", "HEAD")
        revision = git(self.runtime, "rev-parse", "HEAD")
        if branch != "HEAD" or not self.approved(revision):
            raise RuntimeError("O runtime deve estar em um commit validado e com HEAD destacado.")
        if git(self.runtime, "status", "--porcelain", "--untracked-files=all", "--ignored"):
            raise RuntimeError("O worktree de execução contém alterações locais. Revise o runtime.")
        return revision

    def require_active(self, expected: str) -> None:
        if self.active() != expected:
            raise RuntimeError("O commit do runtime mudou durante a operação.")

    def candidate(self, revision: str) -> None:
        branch = git(self.development, "rev-parse", "--abbrev-ref", "HEAD")
        if branch == "HEAD" or git(self.development, "rev-parse", "HEAD") != revision:
            raise RuntimeError("Valide o HEAD da branch no worktree de desenvolvimento.")
        if git(self.development, "status", "--porcelain", "--untracked-files=all"):
            raise RuntimeError("O desenvolvimento contém alterações locais. Confira git status.")

    def resolve(self, reference: str) -> str:
        return git(self.development, "rev-parse", "--verify", "--end-of-options", f"{reference}^{{commit}}")


def acquire(lease: int) -> None:
    try:
        fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        raise RuntimeError("O runtime está ocupado por outra execução ou operação.") from exc


@contextmanager
def exclusive(worktrees: Worktrees):
    with worktrees.lock_path.open("a") as lock:
        acquire(lock.fileno())
        yield lock.fileno()


def catalog(worktrees: Worktrees, revision: str) -> gates.Catalog:
    from runner import gates

    # Verify that the runtime entry points and instruction sources are tracked regular files.
    assets = (ENTRY, LEGACY, CATALOG, *EXECUTION, *INSTRUCTIONS, *ROLE_INSTRUCTIONS.values())
    entries = git(worktrees.development, "ls-tree", revision, "--", *map(str, assets)).splitlines()
    if len(entries) != len(assets) or any(not entry.startswith("100") for entry in entries):
        raise RuntimeError(f"{revision[:12]} não contém os arquivos do runtime de dogfooding.")
    methodology, project = (
        gates.read_catalog(git(worktrees.development, "show", f"{revision}:{path}"), f"{revision[:12]}:{path}", scope)
        for path, scope in ((METHODOLOGY, gates.METHODOLOGY), (CATALOG, gates.PROJECT)))
    for stage in ("task", "release"):
        if not any(gate.required and stage in gate.stages for gate in project.gates):
            raise RuntimeError(f"{revision[:12]}:{CATALOG} não tem gate obrigatório na etapa {stage}.")
    return methodology.joined(project)


def gate_context(worktrees: Worktrees, trusted: str | None, previous: str | None) -> gates.Context:
    """Compare development with the previous commit. Trusted is the runtime whose profiles remain applicable."""
    from runner import gates

    project = worktrees.development
    empty = git(project, "hash-object", "-t", "tree", "/dev/null")
    return gates.Context(project, previous or empty, gates.profiles_since(project, trusted or empty))


def run_gates(worktrees: Worktrees, revision: str, stage: str, selected: gates.Catalog,
              *, trusted: str | None = None, previous: str | None = None,
              capture: gates.Capture | None = None) -> None:
    from runner import gates

    worktrees.candidate(revision)
    context = gate_context(worktrees, trusted, previous)
    print(f"Gates da etapa {stage} em {revision[:12]}", flush=True)
    gates.conclude(gates.execute(context, stage, selected, capture), stage)
    worktrees.candidate(revision)


def activate(worktrees: Worktrees, revision: str, *, initialize: bool) -> None:
    git(worktrees.development, "update-ref", f"{VALIDATED}/{revision}", revision)
    if initialize:
        git(worktrees.development, "worktree", "add", "--detach", str(worktrees.runtime), revision)
    else:
        git(worktrees.runtime, "switch", "--detach", revision)
    worktrees.require_active(revision)
    print(f"Runtime ativo: {revision} · {worktrees.runtime}")


def validate_and_activate(worktrees: Worktrees, reference: str, *, initialize: bool) -> None:
    revision = worktrees.resolve(reference)
    worktrees.candidate(revision)
    if initialize:
        if worktrees.runtime.exists() or worktrees.runtime.is_symlink():
            raise RuntimeError(f"O destino do runtime já existe: {worktrees.runtime}")
        active = None
    else:
        active = worktrees.active()
        if revision == active:
            raise RuntimeError("O candidato já é a versão ativa.")
    candidate = catalog(worktrees, revision)
    selected = catalog(worktrees, active).revised(candidate) if active else candidate
    run_gates(worktrees, revision, "release", selected, trusted=active, previous=active)
    if active:
        worktrees.require_active(active)
    activate(worktrees, revision, initialize=initialize)


def run_cycle(worktrees: Worktrees, revision: str, args: argparse.Namespace) -> int:
    # The controller passes its open file description, retaining the same lock in this process.
    lock_stat = worktrees.lock_path.stat()
    inherited_stat = os.fstat(args.lease)
    if (lock_stat.st_dev, lock_stat.st_ino) != (inherited_stat.st_dev, inherited_stat.st_ino):
        raise RuntimeError("A execução requer o lock do controlador.")
    acquire(args.lease)
    worktrees.require_active(revision)
    pinned = catalog(worktrees, revision)
    required = ", ".join(gate.id for gate in pinned.gates if gate.required and "task" in gate.stages)
    instructions = {path: f"## {path}\n{git(worktrees.runtime, 'show', f'{revision}:{path}')}"
                    for path in (*INSTRUCTIONS, *ROLE_INSTRUCTIONS.values())}
    from flexus_config.configuration import resolve_config
    from providers import resolve_agent
    from runner import cycle, gates, telemetry
    from runner.delivery import MAX_RECOVERIES, Delivery

    verified_head = revision

    def pinned_prompt(task, role: str, details: list[str]) -> str:
        worktrees.require_active(revision)
        header = (f"Tarefa: {task.id}", f"Papel: {role}", f"Desenvolvimento: {worktrees.development}",
                  f"Runtime: {revision}", f"Gates obrigatórios do runtime: {required}", *details)
        selected = (INSTRUCTIONS[0], ROLE_INSTRUCTIONS[role], *INSTRUCTIONS[1:])
        return "\n\n".join(("\n".join(header), *(instructions[path] for path in selected)))

    def confirm_red(red: dict) -> None:
        worktrees.require_active(revision)
        gates.confirm_failure(gate_context(worktrees, revision, verified_head), "task", pinned,
                              red["gate"], (red["test"], red["cause"]), records.log)
        worktrees.require_active(revision)

    def check_with_gates(root: Path) -> None:
        nonlocal verified_head
        cycle.BASELINE["check_clean_git"](root)
        worktrees.require_active(revision)
        head = git(root, "rev-parse", "HEAD")
        worktrees.candidate(head)
        if head != verified_head:
            run_gates(worktrees, head, "task", pinned, trusted=revision, previous=verified_head,
                      capture=records.log)
            worktrees.require_active(revision)
            verified_head = head

    maximum = args.max_tasks if args.max_tasks is not None else (len(args.tasks) if args.tasks else 1)
    if not 1 <= maximum <= 35:
        raise RuntimeError("--max-tasks deve estar entre 1 e 35.")
    if not 0 <= args.recoveries <= MAX_RECOVERIES:
        raise RuntimeError(f"--recoveries deve estar entre 0 e {MAX_RECOVERIES}.")
    print(f"Runtime: {revision} · Desenvolvimento: {worktrees.development}", flush=True)
    delivery = None
    records = telemetry.Telemetry()
    if args.harness or not args.dry_run:
        # Resolved once, so a delivery cannot change the agents of the sessions that follow it.
        settings = resolve_config(worktrees.development)
        agents = {role: resolve_agent(settings, role, args.harness) for role in ROLE_INSTRUCTIONS}
        for role, agent in agents.items():
            print(f"Papel {role}: {agent.harness.label} · {agent.model}", flush=True)
        if not args.dry_run:
            records = telemetry.Telemetry(worktrees.common / telemetry.DIRECTORY, args.logs)
        delivery = Delivery(worktrees.development, agents, pinned_prompt, check_with_gates, confirm_red,
                            recoveries=args.recoveries, records=records)
    with records:
        result = cycle.run(worktrees.development, maximum, args.dry_run, args.tasks, delivery=delivery,
                           check_clean_git=check_with_gates)
    worktrees.require_active(revision)
    return result


def add_cycle_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--tasks", nargs="+", metavar="TNNN")
    parser.add_argument("--max-tasks", type=int)
    parser.add_argument("--harness", metavar="NOME",
                        help="harness de origem, codex ou claude-code, herdado por provider: default")
    parser.add_argument("--recoveries", type=int, default=0, metavar="N",
                        help="sessões extras autorizadas por tarefa para falhas corrigíveis, de 0 a 3. Padrão: 0")
    parser.add_argument("--logs", action="store_true",
                        help="grava mensagens dos agentes e saídas de gates em arquivo privado, com segredos mascarados")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="mostra a versão ativa e as versões validadas")
    commands.add_parser("init", help="valida e instala o primeiro runtime").add_argument("ref", nargs="?", default="HEAD")
    commands.add_parser("promote", help="valida e ativa o HEAD de desenvolvimento").add_argument("ref", nargs="?", default="HEAD")
    commands.add_parser("rollback", help="reativa um commit validado").add_argument("ref")
    add_cycle_options(commands.add_parser("run", help="executa o backlog no worktree de desenvolvimento"))
    # Private entry for the child process launched with the controller's lease.
    if sys.argv[1:2] == ["_cycle"]:
        worker = argparse.ArgumentParser()
        worker.add_argument("revision")
        worker.add_argument("lease", type=int)
        add_cycle_options(worker)
        args = worker.parse_args(sys.argv[2:])
        args.command = "_cycle"
    else:
        args = parser.parse_args()
    source = Path(__file__).resolve().parents[1]
    # Modules come from the checkout of this file, which must stay free of bytecode when it is the runtime.
    # The cycle starts in isolated mode, so no other checkout is importable there.
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(source))
    try:
        worktrees = Worktrees.locate(source)
        if args.command == "_cycle":
            if source != worktrees.runtime:
                raise RuntimeError("A execução interna deve partir do worktree estável.")
            from runner.telemetry import MaskedStream

            # Errors, warnings and reasons may carry text of a session. The handler below also writes here.
            sys.stdout, sys.stderr = MaskedStream(sys.stdout), MaskedStream(sys.stderr)
            return run_cycle(worktrees, args.revision, args)
        with exclusive(worktrees) as lease:
            if args.command == "init":
                if source != worktrees.development:
                    raise RuntimeError("Inicialize o runtime pelo checkout de desenvolvimento.")
                validate_and_activate(worktrees, args.ref, initialize=True)
            elif args.command == "status":
                if not worktrees.runtime.exists() and not worktrees.runtime.is_symlink():
                    print(f"Runtime ainda não inicializado: {worktrees.runtime}")
                else:
                    print(f"Runtime ativo: {worktrees.active()} · {worktrees.runtime}")
                versions = git(worktrees.development, "for-each-ref", "--format=%(objectname)", VALIDATED)
                if versions:
                    print(f"Commits validados:\n{versions}")
            else:
                if source != worktrees.runtime:
                    raise RuntimeError(f"Use a CLI fixada em {worktrees.runtime / ENTRY}.")
                active = worktrees.active()
                if args.command == "run":
                    result = subprocess.run(
                        [sys.executable, "-I", "-B", str(worktrees.runtime / ENTRY),
                         "_cycle", active, str(lease), *sys.argv[2:]],
                        cwd=worktrees.runtime, pass_fds=(lease,),
                    )
                    return result.returncode
                if args.command == "promote":
                    validate_and_activate(worktrees, args.ref, initialize=False)
                else:
                    revision = worktrees.resolve(args.ref)
                    if not worktrees.approved(revision):
                        raise RuntimeError("Rollback exige um commit anteriormente validado.")
                    activate(worktrees, revision, initialize=False)
        return 0
    except (RuntimeError, OSError, ValueError, ImportError) as exc:
        print(f"ERRO: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
