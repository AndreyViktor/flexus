"""Versions of the runtime installed on the machine, the projects that use each one and their removal.

Each project that opens a worker has a file of its own in the Git directory of Flexus, apart from the list of tick.
Nothing is written in the consumer.
"""
from __future__ import annotations

import contextlib
from dataclasses import dataclass
import json
import os
from pathlib import Path
import sys

from runner import executions
from runner.gates.gate_base import git
from runner.machine import projects, state
from runner.machine.locks import Busy, exclusive, versions_lock
from runner.runtimes import is_version_worktree, worktree_path

DIRECTORY = "flexus-uses"
VERSION = "0.1.0"


@dataclass(frozen=True)
class Project:
    """A project that may use a version, or a record of one that cannot be read."""
    root: Path | None
    record: Path | None = None
    use: dict | None = None
    problem: str | None = None


@dataclass(frozen=True)
class Use:
    """A project on a version. Without a state it is running; with one, its execution can still be continued."""
    root: Path
    revision: str
    state: str | None = None


@contextlib.contextmanager
def using(common: Path, root: Path, project_common: Path, revision: str):
    """Record that this process runs the project on the version. The caller holds the lock of the project.

    At the end, the record stays without a process while the execution can be continued. Failing to write it at the
    start raises, because the version could then be removed while in use.
    """
    record = projects.record_path(common / DIRECTORY, root)
    document = {"version": VERSION, "project": str(root), "runtime": revision,
                "process": {"pid": os.getpid(), "identity": state.process_identity(os.getpid())}}
    projects.write_record(record, document)
    try:
        yield
    finally:
        _release(record, document, project_common)


def _release(record: Path, document: dict, project_common: Path) -> None:
    """A failure keeps the record and does not change the result of the cycle."""
    try:
        try:
            execution = _execution(project_common)
            ended = execution is None or execution["state"] in state.ENDED
        except (state.StateError, OSError):
            ended = False
        if ended:
            record.unlink(missing_ok=True)
        else:
            projects.write_record(record, {**document, "process": None})
    except OSError as exc:
        print(f"AVISO: o registro de uso {record} não foi atualizado: {exc}", file=sys.stderr)


def installed(worktrees) -> dict[str, list[Path]]:
    """Return the worktrees of each installed version: the stable one, with the active version, and one per version."""
    found: dict[str, list[Path]] = {}
    path = None
    for field in git(worktrees.development, "worktree", "list", "--porcelain", "-z").split("\0"):
        if field.startswith("worktree "):
            path = Path(field.removeprefix("worktree "))
        elif field.startswith("HEAD ") and (path == worktrees.runtime
                                            or is_version_worktree(worktrees.runtime, path)):
            found.setdefault(field.removeprefix("HEAD "), []).append(path)
    return found


def known(worktrees) -> list[Project]:
    """Flexus, every project with a record of use and every one that tick visits."""
    found = {worktrees.development: Project(worktrees.development)}
    unreadable = []
    for record in sorted((worktrees.common / DIRECTORY).glob("*.json")):
        try:
            data = json.loads(record.read_text(encoding="utf-8"))
            process = data["process"]
            if (data["version"] != VERSION or not os.path.isabs(data["project"])
                    or not isinstance(data["runtime"], str)
                    or process is not None and not (isinstance(process["pid"], int) and process["identity"])):
                raise ValueError("versão desconhecida ou campo inválido")
        except FileNotFoundError:
            # Its cycle ended during the reading.
            continue
        except (OSError, ValueError, KeyError, TypeError) as exc:
            unreadable.append(Project(None, record, problem=f"{type(exc).__name__}: {exc}"))
            continue
        root = Path(data["project"])
        found[root] = Project(root, record, data)
    for record, root, problem in projects.registered(worktrees.common):
        if problem:
            unreadable.append(Project(None, record, problem=problem))
        else:
            found.setdefault(root, Project(root, record))
    return [*found.values(), *unreadable]


def forget(common: Path, root: Path) -> None:
    """Drop the records of a worktree that is gone, which would otherwise keep tick and remove from working."""
    for directory in (DIRECTORY, projects.DIRECTORY):
        projects.record_path(common / directory, root).unlink(missing_ok=True)


def _home(worktrees, root: Path) -> Path:
    """Directory with the state and the lock of the execution that runs in the root."""
    if root == worktrees.development:
        return worktrees.common
    # A directory inside another repository would answer with the records of that one.
    if not root.samefile(git(root, "rev-parse", "--show-toplevel").strip()):
        raise RuntimeError(f"{root} deixou de ser a raiz de um repositório Git")
    common = Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").strip())
    return executions.home(common, root)


def _execution(project_common: Path) -> dict | None:
    return state.Execution(project_common / state.DIRECTORY).load()


def _unverified(project: Project, problem: object) -> str:
    where = f" Registro: {project.record}" if project.record else ""
    return f"{project.root or 'registro ilegível'}: {problem}.{where}"


def usage(worktrees) -> tuple[list[Use], list[str]]:
    """Tell who uses which version, without any lock, and what could not be checked."""
    uses, problems = [], []
    for project in known(worktrees):
        if project.problem:
            problems.append(_unverified(project, project.problem))
            continue
        try:
            running = None
            if project.use and state.recorded_process_active(project.use["process"]):
                running = project.use["runtime"]
                uses.append(Use(project.root, running))
            document = _execution(_home(worktrees, project.root))
            if document is None or document["state"] in state.ENDED:
                continue
            revision = document["cycle"]["runtime"]
            alive = document["state"] == "running" and state.recorded_process_active(document.get("runner"))
            if revision != running:
                uses.append(Use(project.root, revision, None if alive else document["state"]))
        except (RuntimeError, OSError) as exc:
            problems.append(_unverified(project, exc))
    return sorted(uses, key=lambda use: str(use.root)), problems


def records_use(development: Path, revision: str) -> bool:
    """Tell whether a version records which projects use it. The use of an earlier one cannot be checked."""
    return bool(git(development, "ls-tree", revision, "--", "runner/installations.py").strip())


def remove(worktrees, revision: str, *, confirm_unknown: bool = False) -> Path:
    """Remove the worktree of an installed version that nobody uses. The validated ref stays."""
    if revision == worktrees.active():
        raise RuntimeError(f"Remoção recusada: {revision[:12]} é a versão ativa.")
    path = worktree_path(worktrees.runtime, revision)
    with versions_lock(worktrees.common):
        if path not in installed(worktrees).get(revision, []):
            raise RuntimeError(f"Remoção recusada: a versão {revision[:12]} não está instalada em {path}.")
        try:
            if not path.is_dir():
                raise RuntimeError("o diretório não existe")
            type(worktrees)(worktrees.development, path, worktrees.common).require_active(revision)
        except RuntimeError as error:
            raise RuntimeError(f"Remoção recusada: worktree da versão inválido em {path}: {error}") from None
        for project in known(worktrees):
            _require_unused(worktrees, project, revision)
        if not confirm_unknown and not records_use(worktrees.development, revision):
            raise RuntimeError(f"Remoção recusada: uso desconhecido, porque a versão {revision[:12]} é anterior ao "
                               "registro de uso. Confira se nenhum projeto a usa e repita com --confirm-unknown.")
        git(worktrees.development, "worktree", "remove", str(path))
    return path


def _require_unused(worktrees, project: Project, revision: str) -> None:
    """Refuse while the project runs on the version or can continue on it, and when that cannot be checked.

    The lock of the project also covers a worker or a harness that outlived its controller.
    """
    problem = project.problem
    if not problem:
        try:
            common = _home(worktrees, project.root)
            try:
                with exclusive(common, project.root):
                    running, document = False, _execution(common)
            except Busy:
                running, document = True, _execution(common)
        except (RuntimeError, OSError) as exc:
            problem = exc
    if problem:
        raise RuntimeError(f"Remoção recusada: não foi possível conferir o uso de {_unverified(project, problem)}")
    pending = (document is not None and document["state"] not in state.ENDED
               and document["cycle"]["runtime"] == revision)
    if running and (pending or project.use and project.use["runtime"] == revision):
        raise RuntimeError(f"Remoção recusada: {project.root} está em execução na versão {revision[:12]}.")
    if pending:
        raise RuntimeError(f"Remoção recusada: {project.root} tem execução {document['state']} na versão "
                           f"{revision[:12]}. Continue até o fim ou encerre com cancel.")
