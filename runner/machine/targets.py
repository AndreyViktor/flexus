"""Project and execution that a command addresses, and the lock that a cycle receives from the controller."""
from __future__ import annotations

import argparse
from dataclasses import dataclass, replace
import os
from pathlib import Path

from runner import executions
from runner.cycle.checkouts import git
from runner.machine import locks


@dataclass(frozen=True)
class Target:
    """Project whose backlog the cycle runs. Base is the commit whose gates, profiles and local rules stay valid."""
    root: Path
    common: Path
    base: str
    consumer: bool = False
    # Directory with the state and the lock: the shared Git directory, or that of an execution in a worktree.
    home: Path | None = None
    # Identifier and principal checkout of an execution in a worktree.
    execution: str | None = None
    origin: Path | None = None

    def __post_init__(self) -> None:
        if self.home is None:
            object.__setattr__(self, "home", self.common)

    @property
    def project(self) -> Path:
        return self.origin or self.root


def locate_consumer(worktrees, root: Path) -> Target:
    if not root.is_dir():
        raise RuntimeError(f"--project-dir não é um diretório: {root}")
    if not root.samefile(git(root, "rev-parse", "--show-toplevel")):
        raise RuntimeError(f"Informe a raiz do repositório Git em --project-dir: {root}")
    common = Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    if common.samefile(worktrees.common):
        raise RuntimeError("--project-dir aponta para o próprio Flexus. Execute o backlog dele sem a opção.")
    return Target(root, common, git(root, "rev-parse", "--verify", "HEAD^{commit}"), consumer=True)


def execution_target(worktrees, record: executions.Record) -> Target:
    common = record.directory.parent.parent
    return Target(record.worktree, common, record.base, not common.samefile(worktrees.common), record.directory,
                  record.id, record.project)


def locate_target(worktrees, root: Path | None, execution: str | None = None) -> Target:
    """Locate the project and execution of a command. The worktree of an execution stands for that execution."""
    common = worktrees.common
    if root:
        root = root.resolve()
        if root.is_dir():
            common = Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir"))
            if found := executions.at(common, root):
                if execution not in (None, found.id):
                    raise RuntimeError(f"{root} é o worktree da execução {found.id}, e não de {execution}.")
                return execution_target(worktrees, found)
    if execution and execution != executions.PRINCIPAL:
        if root:
            common = Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir"))
        return execution_target(worktrees, executions.find(common, execution))
    if root:
        return locate_consumer(worktrees, root)
    return Target(worktrees.development, worktrees.common, git(worktrees.development, "rev-parse", "HEAD"))


def chosen_target(worktrees, args: argparse.Namespace) -> Target:
    """The execution asked for, or the only one of the project that has not ended."""
    root = args.project_dir
    target = locate_target(worktrees, root)
    # The worktree of an execution already names it.
    name = args.execution if target.execution else executions.choose(target.common, args.execution)
    return locate_target(worktrees, root, name)


def run_target(worktrees, args: argparse.Namespace) -> Target:
    """Project of run, tick or experiment. A new cycle starts on the principal checkout, even with --worktree."""
    if (number := getattr(args, "parallel", None)) is not None:
        if args.command != "run" or args.resume or args.worktree:
            raise RuntimeError("--parallel vale só em run, sem --resume nem --worktree.")
        if not 1 <= number <= 35:
            raise RuntimeError("--parallel deve estar entre 1 e 35.")
    if args.command == "tick" or args.command == "run" and args.resume:
        if getattr(args, "worktree", False):
            raise RuntimeError("--worktree começa um ciclo novo e não vale com --resume.")
        return chosen_target(worktrees, args)
    if getattr(args, "execution", None):
        raise RuntimeError("--execution exige --resume.")
    if getattr(args, "worktree", False) and len(args.tasks or ()) != 1:
        raise RuntimeError("--worktree exige exatamente uma tarefa em --tasks.")
    if not getattr(args, "project_dir", None):
        return Target(worktrees.development, worktrees.common, "")
    target = locate_target(worktrees, args.project_dir)
    if target.execution:
        raise RuntimeError(f"{target.root} é o worktree da execução {target.execution}. Continue com run --resume.")
    return target


def cycle_target(worktrees, revision: str, args: argparse.Namespace) -> Target:
    """Project of a cycle that already has the lock of the controller."""
    if not args.project_dir and not args.execution:
        return Target(worktrees.development, worktrees.common, revision)
    target = locate_target(worktrees, args.project_dir, args.execution)
    return target if target.consumer else replace(target, base=revision)


def require_lock(common: Path, lease: int, project: Path) -> None:
    """The controller passes its open file description, retaining the same lock in this process."""
    lock_stat = locks.lock_path(common).stat()
    inherited_stat = os.fstat(lease)
    if (lock_stat.st_dev, lock_stat.st_ino) != (inherited_stat.st_dev, inherited_stat.st_ino):
        raise RuntimeError("A execução requer o lock do controlador.")
    locks.acquire(lease, project)
