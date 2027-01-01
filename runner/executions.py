"""Executions of one repository: their identity, their directory, the tasks they hold and their worktrees.

The execution of the principal checkout keeps its state and lock in the shared Git directory. Each execution in a
worktree has a directory of its own there, with its record, state and lock. Its worktree and branch are removed only
when nothing can continue it and nothing in them would be lost.
"""
from __future__ import annotations

from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from runner.cycle.backlog import parse_tasks
from runner.gates import gate_base
from runner.machine import state
from runner.machine.locks import Busy, exclusive, lock_path

DIRECTORY = "flexus-executions"
RECORD = "execution.json"
# Files that the plan of an execution of run --parallel reserved. Null while it plans.
FILES = "files.json"
VERSION = "0.1.0"
# The execution of the principal checkout.
PRINCIPAL = "principal"
REFS = "refs/flexus/executions"
TASK = re.compile(r"T[0-9]+")


def git(root: Path, *args: str) -> str:
    return gate_base.git(root, *args).strip()


@dataclass(frozen=True)
class Record:
    """An execution in a worktree. A closed one has no worktree left, and only its state stays."""
    id: str
    task: str
    project: Path
    worktree: Path
    branch: str
    # Branch of the principal checkout when the execution started.
    source: str
    base: str
    directory: Path
    closed: bool = False

    @property
    def present(self) -> bool:
        return not self.closed and self.worktree.is_dir()


def _write(record: Record) -> None:
    document = {"version": VERSION, "task": record.task, "project": str(record.project),
                "worktree": str(record.worktree), "branch": record.branch, "source": record.source,
                "base": record.base, "closed": record.closed}
    temporary = record.directory / f"{RECORD}.{os.getpid()}.tmp"
    try:
        temporary.write_text(json.dumps(document) + "\n", encoding="utf-8")
        os.replace(temporary, record.directory / RECORD)
    finally:
        temporary.unlink(missing_ok=True)
    state.sync_directory(record.directory)


def keep_files(directory: Path, files: list[str] | None) -> None:
    temporary = directory / f"{FILES}.{os.getpid()}.tmp"
    try:
        temporary.write_text(json.dumps(files) + "\n", encoding="utf-8")
        os.replace(temporary, directory / FILES)
    finally:
        temporary.unlink(missing_ok=True)
    state.sync_directory(directory)


def records(common: Path) -> list[Record]:
    """Return the readable records. An unreadable one is reported and does not stop the others."""
    found = []
    for directory in sorted((common / DIRECTORY).glob("*")):
        try:
            data = json.loads((directory / RECORD).read_text(encoding="utf-8"))
            if data["version"] != VERSION:
                raise ValueError("versão desconhecida")
            found.append(Record(directory.name, data["task"], Path(data["project"]), Path(data["worktree"]),
                                data["branch"], data["source"], data["base"], directory, bool(data["closed"])))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            print(f"Aviso: registro de execução ilegível em {directory}: {type(exc).__name__}.", file=sys.stderr,
                  flush=True)
    return found


def find(common: Path, name: str) -> Record:
    for record in records(common):
        if record.id == name:
            return record
    raise RuntimeError(f"Execução desconhecida: {name}.")


def at(common: Path, root: Path) -> Record | None:
    """Return the execution whose worktree is this directory."""
    return next((record for record in records(common) if not record.closed and record.worktree == root), None)


def home(common: Path, root: Path) -> Path:
    """Directory with the state and the lock of the execution that runs in this checkout."""
    record = at(common, root)
    return record.directory if record else common


def _load(directory: Path) -> dict | None:
    return state.Execution(directory / state.DIRECTORY).load()


def _locked(directory: Path) -> bool:
    """Tell whether a process holds the lock of the execution. Nothing is created."""
    try:
        with lock_path(directory).open("r") as lock:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except FileNotFoundError:
        return False
    except BlockingIOError:
        return True
    return False


def _open(directory: Path) -> bool:
    """Tell whether an execution has not ended: it can be continued or a process still runs it."""
    document = _load(directory)
    return bool(document and document["state"] not in state.ENDED) or _locked(directory)


@contextmanager
def _mutex(common: Path):
    """Short exclusion of the reservations of a repository, on the state directory so that no file is added."""
    directory = common / state.DIRECTORY
    directory.mkdir(mode=0o700, exist_ok=True)
    descriptor = os.open(directory, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)


def _branch_tip(record: Record) -> str:
    return git(record.project, "for-each-ref", "--format=%(objectname)", f"refs/heads/{record.branch}")


def _pending_commits(record: Record, tip: str) -> list[str]:
    """Commits of the branch that the source branch does not have. Without the source, those after the start."""
    source = f"refs/heads/{record.source}"
    since = source if git(record.project, "for-each-ref", "--format=%(objectname)", source) else record.base
    return git(record.project, "rev-list", "--abbrev-commit", f"{since}..{tip}").split() if tip else []


def _done_and_not_integrated(record: Record) -> bool:
    tip = _branch_tip(record)
    if not _pending_commits(record, tip):
        return False
    try:
        tasks = parse_tasks(git(record.project, "show", f"{tip}:docs/TASKS.md"))
    except (RuntimeError, ValueError):
        return True
    return any(task.id == record.task and task.state == "DONE" for task in tasks)


def _holds(record: Record, task: str) -> bool:
    if record.task != task or not record.present:
        return False
    try:
        document = _load(record.directory)
    except state.StateError:
        return True
    if document is None:
        return _locked(record.directory)
    if document["state"] == "cancelled":
        return False
    return document["state"] not in state.ENDED or _done_and_not_integrated(record)


def holder(common: Path, task: str, own: str | None) -> str | None:
    """Return the execution, other than own, that keeps this task: open, queued or concluded and not integrated."""
    if own != PRINCIPAL:
        document = _load(common)
        if (document and document["state"] not in state.ENDED
                and (document["task"]["id"] == task or task in (document["cycle"]["queue"] or ()))):
            return PRINCIPAL
    return next((record.id for record in records(common) if record.id != own and _holds(record, task)), None)


def _numbers(directory: Path, task: str, suffix: str = "") -> list[int]:
    name = re.compile(rf"{task}-([1-9][0-9]*){re.escape(suffix)}")
    found = os.listdir(directory) if directory.is_dir() else []
    return [int(match[1]) for match in map(name.fullmatch, found) if match]


def _require_free(common: Path, task: str, own: str | None) -> None:
    if held := holder(common, task, own):
        raise RuntimeError(f"{task} já está na execução {held}. Continue ou encerre essa execução, ou integre a "
                           "branch dela.")


class Claims:
    """What one execution may take. Own is None for a preview that belongs to no execution yet."""

    def __init__(self, common: Path, own: str | None):
        self.common = common
        self.own = own

    @property
    def refs(self) -> str | None:
        """Prefix of the refs of the Runner. None keeps those of the principal checkout."""
        return None if self.own in (None, PRINCIPAL) else f"{REFS}/{self.own}"

    def require_free(self, tasks: list[str]) -> None:
        for task in tasks:
            _require_free(self.common, task, self.own)

    @contextmanager
    def claim(self, task: str):
        """Exclude other reservations while a new attempt is recorded, and yield its lowest number."""
        with _mutex(self.common):
            _require_free(self.common, task, self.own)
            if self.refs:
                yield int(self.own.rsplit("-", 1)[1])
            else:
                yield max(_numbers(self.common / DIRECTORY, task), default=0) + 1


@contextmanager
def reserve(common: Path, root: Path, task: str, prefix: Path | None = None, *, planning: bool = False):
    """Create the execution of a task with its lock, worktree and branch, and close it at the end.

    Yield the record and the descriptor of the lock. The principal checkout is only read. The worktree is named
    after the prefix, which is the root itself by default. Planning marks an execution that will reserve files.
    """
    if not TASK.fullmatch(task):
        raise RuntimeError(f"Tarefa inválida: {task}.")
    with ExitStack() as held:
        with _mutex(common):
            _require_free(common, task, None)
            try:
                source = git(root, "symbolic-ref", "--quiet", "--short", "HEAD")
            except RuntimeError:
                raise RuntimeError(f"Deixe {root} em uma branch antes de usar --worktree.") from None
            base = git(root, "rev-parse", "--verify", "HEAD^{commit}")
            used = [*_numbers(common / state.DIRECTORY, task, ".json"), *_numbers(common / DIRECTORY, task)]
            current = _load(common)
            if current and current["task"]["id"] == task:
                used.append(current["task"]["attempt"])
            name = f"{task}-{max(used, default=0) + 1}"
            base_path = prefix or root
            record = Record(name, task, root, base_path.with_name(f"{base_path.name}-{name}"), f"flexus/{name}", source,
                            base, common / DIRECTORY / name)
            if os.path.lexists(record.worktree) or _branch_tip(record):
                raise RuntimeError(f"O destino {record.worktree} ou a branch {record.branch} já existe.")
            record.directory.mkdir(mode=0o700, parents=True)
            try:
                lease = held.enter_context(exclusive(record.directory, root))
                _write(record)
                if planning:
                    keep_files(record.directory, None)
                git(root, "worktree", "add", "-b", record.branch, str(record.worktree), base)
            except BaseException:
                shutil.rmtree(record.directory, ignore_errors=True)
                raise
        print(f"Execução {record.id}: worktree {record.worktree} · branch {record.branch}", flush=True)
        try:
            yield record, lease
        finally:
            _close_if_ended(record)


def close(record: Record) -> bool:
    """Remove the worktree and branch when nothing would be lost. The caller holds the lock of an ended execution."""
    tip = _branch_tip(record)
    pending = _pending_commits(record, tip)
    present = record.worktree.is_dir()
    changed = False
    if present:
        changed = (git(record.worktree, "rev-parse", "--abbrev-ref", "HEAD") != record.branch
                   or bool(git(record.worktree, "status", "--porcelain", "--untracked-files=all")))
    if pending or changed:
        print(f"Execução {record.id} preservada: {record.worktree} · branch {record.branch} · commits não "
              f"integrados: {', '.join(pending) or 'nenhum'}{' · há alterações locais' if changed else ''}",
              flush=True)
        if present:
            return False
    if present:
        # Without --force, Git also refuses to remove what changed since the check.
        git(record.project, "worktree", "remove", str(record.worktree))
    else:
        print(f"Aviso: o worktree {record.worktree} não existe mais.", flush=True)
    if tip and not pending:
        git(record.project, "update-ref", "-d", f"refs/heads/{record.branch}", tip)
    _write(Record(**{**vars(record), "closed": True}))
    return True


def _close_if_ended(record: Record) -> bool:
    """Close an execution that nothing continues. A failure keeps everything and is only reported."""
    try:
        document = _load(record.directory)
        if document and document["state"] not in state.ENDED:
            return False
        return close(record)
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        print(f"Aviso: a execução {record.id} em {record.worktree} não foi encerrada: {exc}", flush=True)
        return False


def sweep(common: Path) -> list[Path]:
    """Close the ended executions that no process holds, and return the worktrees that are gone."""
    if not (common / DIRECTORY).is_dir():
        return []
    removed = []
    with _mutex(common):
        for record in records(common):
            if record.closed:
                continue
            try:
                with exclusive(record.directory, record.project):
                    if _close_if_ended(record):
                        removed.append(record.worktree)
            except Busy:
                continue
    return removed


def choose(common: Path, wanted: str | None) -> str:
    """Return the execution that a command acts on: the one asked for, or the only one that has not ended."""
    known = records(common)
    if wanted:
        if wanted != PRINCIPAL and wanted not in {record.id for record in known}:
            raise RuntimeError(f"Execução desconhecida: {wanted}.")
        return wanted
    if not known:
        return PRINCIPAL
    found = [record.id for record in known if record.present and _open(record.directory)]
    if _open(common):
        found.insert(0, PRINCIPAL)
    if len(found) > 1:
        raise RuntimeError(f"Há mais de uma execução não encerrada neste projeto: {', '.join(found)}. Informe "
                           "--execution ID.")
    return found[0] if found else PRINCIPAL


def supported(development: Path, revision: str) -> bool:
    """Tell whether a version of the runtime can run an execution in a worktree."""
    return bool(git(development, "ls-tree", revision, "--", "runner/executions.py"))
