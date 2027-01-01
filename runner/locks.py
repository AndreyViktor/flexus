"""Locks that keep two processes apart: the one of each project and the one of the installed versions."""
from __future__ import annotations

from contextlib import contextmanager
import fcntl
import os
from pathlib import Path

# The name of the lock of Flexus before the lock of each project, so that an earlier runtime still excludes its cycles.
LOCK = "flexus-runtime.lock"
VERSIONS_LOCK = "flexus-versions.lock"
class Busy(RuntimeError):
    """Another process holds the lock."""


def lock_path(common: Path) -> Path:
    return common / LOCK


def acquire(lease: int, project: Path) -> None:
    try:
        fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        raise Busy(f"O runtime está ocupado por outra execução ou operação do projeto {project}.") from exc


@contextmanager
def exclusive(common: Path, project: Path):
    with lock_path(common).open("a") as lock:
        acquire(lock.fileno(), project)
        yield lock.fileno()


@contextmanager
def single_cycle(common: Path, project: Path):
    """One cycle of a checkout at a time, also while it waits without the lock of the project.

    The lock is on the directory itself, so that no file is added.
    """
    descriptor = os.open(common, os.O_RDONLY)
    try:
        acquire(descriptor, project)
        yield
    finally:
        os.close(descriptor)


@contextmanager
def versions_lock(common: Path):
    """Serialize the installation and the removal of version worktrees. It waits for the holder."""
    with (common / VERSIONS_LOCK).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield
