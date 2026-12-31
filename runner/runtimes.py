"""Versions of the runtime that run cycles.

flexus-runtime holds the active version and is moved by promote and rollback. Every consumer, and a resumption of
Flexus on another version, runs from a sibling worktree of that version, whose HEAD no command moves.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import sys

from runner.gate_base import git
from runner.locks import lock_path, versions_lock

COMMIT = re.compile(r"[0-9a-f]{40}")


def worktree_path(stable: Path, revision: str) -> Path:
    return stable.with_name(f"{stable.name}-{revision[:12]}")


def is_version_worktree(stable: Path, path: Path) -> bool:
    return path.parent == stable.parent and re.fullmatch(rf"{re.escape(stable.name)}-[0-9a-f]{{12}}", path.name) is not None


def install(worktrees, revision: str) -> Path:
    """Return the worktree of a validated version, created on first use. An invalid one is refused, never repaired."""
    from runner import home

    path = worktree_path(worktrees.runtime, revision)
    # Two projects may ask for the same version at the same time.
    with versions_lock(worktrees.common):
        # A migration holds this lock, so a command started before it would recreate the old place.
        if worktrees.runtime != home.stable(worktrees.development, worktrees.common):
            raise RuntimeError("A pasta de dados mudou durante o comando. Repita-o.")
        try:
            if not path.exists() and not path.is_symlink():
                git(worktrees.development, "worktree", "add", "--detach", str(path), revision)
            type(worktrees)(worktrees.development, path, worktrees.common).require_active(revision)
        except RuntimeError as error:
            raise RuntimeError(f"Worktree da versão inválido em {path}: {error}") from None
    return path


def _declared(root: Path) -> tuple:
    """The runtime and flexus fields alone: the schema of the active version may refuse fields of another one."""
    import yaml
    from flexus_config.configuration import StrictLoader, resolve_config

    path = root / "flexus.yaml"
    if not path.exists():
        return None, None
    try:
        data = yaml.load(path.read_text(encoding="utf-8"), Loader=StrictLoader)
    except (OSError, UnicodeError, yaml.YAMLError):
        data = False
    if data is None or isinstance(data, dict):
        return (data or {}).get("runtime"), (data or {}).get("flexus")
    # Refuses the file with the usual message.
    resolve_config(root)
    return None, None


def _recorded(common: Path):
    """The version of the registered execution. The worker reads and checks the whole record."""
    from runner import state

    try:
        return json.loads((common / state.DIRECTORY / "current.json").read_text(encoding="utf-8"))["cycle"]["runtime"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def select(worktrees, target, resume: bool) -> str:
    """Choose the version of a cycle. The caller holds the lock of the project."""
    def validated(revision) -> bool:
        # Checked before Git reads it: the value comes from files that a session can write.
        return isinstance(revision, str) and COMMIT.fullmatch(revision) is not None and worktrees.approved(revision)

    if resume:
        recorded = _recorded(target.home)
        # Without a validated version, the worker of the active one refuses or finds nothing to continue.
        return recorded if validated(recorded) else worktrees.active()
    if not target.consumer:
        return worktrees.active()
    from runner import releases

    declared, required = _declared(target.root)
    releases.check_fields(declared, required)
    if required is not None:
        if chosen := releases.choose(worktrees, required):
            return chosen
        raise releases.refusal(worktrees, required, worktrees.active())
    if declared is None:
        return worktrees.active()
    if validated(declared):
        print("AVISO: o campo runtime de flexus.yaml é o formato antigo. Troque-o pelo campo flexus, com a versão "
              "mínima ou fixa.", file=sys.stderr, flush=True)
        return declared
    raise RuntimeError(f"O projeto declara o runtime {declared} em flexus.yaml, que não é uma versão validada. O ativo "
                       f"é {worktrees.active()}. Declare a versão no campo flexus.")


def worker_command(worktrees, target, revision: str, lease_command: list[str]) -> tuple[list[str], Path]:
    """Command and directory of the child process that runs the cycle on the chosen version."""
    stable = worktrees.runtime
    # A consumer and an execution in a worktree never run from the stable worktree, which a promotion moves.
    pinned = target.consumer or target.execution
    path = stable if not pinned and revision == worktrees.active() else install(worktrees, revision)
    python = [sys.executable, "-I", "-B"]
    entry = path / "scripts/flexus-worktree.py"
    from runner import home

    # An earlier version would refuse a worktree in the data folder, so the wrapper places it.
    needed = "runner/home.py" if home.data(worktrees.common) else "runner/runtimes.py"
    if path == stable or git(worktrees.development, "ls-tree", revision, "--", needed):
        return [*python, str(entry), *lease_command], path
    compat = Path(__file__).with_name("runtime_compat.py")
    return [*python, str(compat), str(path), str(lock_path(target.home)), *lease_command], path
