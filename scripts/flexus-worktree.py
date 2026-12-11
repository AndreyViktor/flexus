#!/usr/bin/env python3
"""Gerencie o worktree estável que executa o backlog do Flexus."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys

ENTRY = Path("scripts/flexus-worktree.py")
LEGACY = Path("scripts/run-codex-tasks.py")
CATALOG = Path("quality-gates/dogfood.json")
EXECUTION = (
    "runner/backlog.py",
    "runner/cycle.py",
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
VALIDATED = "refs/flexus/validated"
ROLE = "developer"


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


def catalog(worktrees: Worktrees, revision: str) -> dict[str, list[str]]:
    # Verify that the runtime entry points and instruction sources are tracked regular files.
    assets = (ENTRY, LEGACY, CATALOG, *EXECUTION, *INSTRUCTIONS)
    entries = git(worktrees.development, "ls-tree", revision, "--", *map(str, assets)).splitlines()
    if len(entries) != len(assets) or any(not entry.startswith("100") for entry in entries):
        raise RuntimeError(f"{revision[:12]} não contém os arquivos do runtime de dogfooding.")
    raw = json.loads(git(worktrees.development, "show", f"{revision}:{CATALOG}"))
    result: dict[str, list[str]] = {}
    if not isinstance(raw, list) or not raw:
        raise RuntimeError(f"Catálogo vazio ou inválido em {revision[:12]}:{CATALOG}.")
    for gate in raw:
        if not isinstance(gate, dict) or gate.keys() != {"id", "python"}:
            raise RuntimeError(f"Gate inválido em {revision[:12]}:{CATALOG}.")
        name, args = gate["id"], gate["python"]
        if (not isinstance(name, str) or not name or name in result
                or not isinstance(args, list) or not args
                or not all(isinstance(arg, str) and arg and "\0" not in arg for arg in args)):
            raise RuntimeError(f"Gate inválido ou repetido em {revision[:12]}:{CATALOG}.")
        result[name] = args
    return result


def run_gates(worktrees: Worktrees, revision: str, gates: dict[str, list[str]],
              *, previous: str | None = None) -> None:
    project = worktrees.development
    worktrees.candidate(revision)
    baseline = previous or git(project, "hash-object", "-t", "tree", "/dev/null")
    git(project, "diff", "--check", baseline, revision, "--")
    for name, args in gates.items():
        print(f"Gate {name} · {revision[:12]}", flush=True)
        result = subprocess.run([sys.executable, "-B", *args], cwd=project)
        if result.returncode:
            raise RuntimeError(f"Gate {name} falhou com código {result.returncode}.")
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
    gates = catalog(worktrees, active) if active else candidate
    run_gates(worktrees, revision, gates, previous=active)
    if active:
        changed_gates = {name: args for name, args in candidate.items() if gates.get(name) != args}
        if changed_gates:
            run_gates(worktrees, revision, changed_gates, previous=active)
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
    gates = catalog(worktrees, revision)
    instructions = "\n\n".join(
        f"## {path}\n{git(worktrees.runtime, 'show', f'{revision}:{path}')}" for path in INSTRUCTIONS
    )
    # Isolated mode leaves the import path empty of checkouts. Only the pinned runtime is added.
    sys.path.insert(0, str(worktrees.runtime))
    from flexus_config.configuration import resolve_config
    from providers import resolve_agent
    from runner import cycle

    verified_head = revision

    def pinned_prompt(task) -> str:
        worktrees.require_active(revision)
        return (
            f"Tarefa: {task.id}\n"
            f"Desenvolvimento: {worktrees.development}\n"
            f"Runtime: {revision}\n"
            f"Gates obrigatórios do runtime: {', '.join(gates)}\n\n"
            f"{instructions}"
        )

    def check_with_gates(root: Path) -> None:
        nonlocal verified_head
        cycle.BASELINE["check_clean_git"](root)
        worktrees.require_active(revision)
        head = git(root, "rev-parse", "HEAD")
        worktrees.candidate(head)
        if head != verified_head:
            run_gates(worktrees, head, gates, previous=verified_head)
            worktrees.require_active(revision)
            verified_head = head

    maximum = args.max_tasks if args.max_tasks is not None else (len(args.tasks) if args.tasks else 1)
    if not 1 <= maximum <= 35:
        raise RuntimeError("--max-tasks deve estar entre 1 e 35.")
    print(f"Runtime: {revision} · Desenvolvimento: {worktrees.development}", flush=True)
    agent = None
    if args.harness or not args.dry_run:
        # Resolved once, so a delivery cannot change the agent of the sessions that follow it.
        agent = resolve_agent(resolve_config(worktrees.development), ROLE, args.harness)
        print(f"Papel {ROLE}: {agent.harness.label} · {agent.model}", flush=True)
    result = cycle.run(worktrees.development, maximum, args.dry_run, args.tasks, agent=agent,
                       make_prompt=pinned_prompt, check_clean_git=check_with_gates)
    worktrees.require_active(revision)
    return result


def add_cycle_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--tasks", nargs="+", metavar="TNNN")
    parser.add_argument("--max-tasks", type=int)
    parser.add_argument("--harness", metavar="NOME",
                        help="harness de origem, codex ou claude-code, herdado por provider: default")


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
    try:
        worktrees = Worktrees.locate(source)
        if args.command == "_cycle":
            if source != worktrees.runtime:
                raise RuntimeError("A execução interna deve partir do worktree estável.")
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
