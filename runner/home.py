"""Preparation of the data folder of the user and the migration to it. data_folder says where it is.

The state shared by every project moves to the folder and leaves a link in the Git directory, so that earlier versions
keep using the same limits and records. Each step of the migration looks at the disk and does only what is missing.
"""
from __future__ import annotations

from functools import partial
import os
from pathlib import Path
import sys
from typing import Callable

from runner import executions, installations
from runner.gates.gate_base import git
from runner.install import data_folder
from runner.machine import limits, projects
from runner.machine.locks import Busy, exclusive, versions_lock
from runner.runtimes import is_version_worktree

def _shared() -> tuple[str, ...]:
    """Directories of the Git directory of Flexus that every version and project use."""
    return limits.DIRECTORY, projects.DIRECTORY, installations.DIRECTORY, projects.PANEL


def _private(directory: Path) -> None:
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    directory.chmod(0o700)


def _share(common: Path, home: Path, name: str) -> None:
    """Keep one directory of shared state in the data folder, with a link where every version looks for it."""
    old, new = common / name, home / name
    if old.is_symlink():
        if old.resolve() != new:
            raise RuntimeError(f"{old} é um link para outro lugar, e não para {new}.")
        _private(new)
        return
    if old.exists():
        if os.path.lexists(new):
            raise RuntimeError(f"Há estado em {old} e em {new}. Junte-os num só antes de continuar.")
        old.rename(new)
    _private(new)
    old.symlink_to(new)


def prepare(common: Path, home: Path) -> None:
    _private(home)
    _private(home / data_folder.TASKS)
    for name in _shared():
        _share(common, home, name)


def _listed(development: Path) -> dict[Path, bool]:
    """Return each worktree of Flexus and whether it is locked."""
    found: dict[Path, bool] = {}
    path = None
    for field in git(development, "worktree", "list", "--porcelain", "-z").split("\0"):
        if field.startswith("worktree "):
            path = Path(field.removeprefix("worktree "))
            found[path] = False
        elif field.split(" ")[0] == "locked":
            found[path] = True
    return found


def _moves(development: Path, home: Path) -> list[tuple[Path, Path]]:
    """Origin and destination of the runtime worktrees still to move, the stable one last."""
    old, new = data_folder.previous(development), home / data_folder.STABLE
    found = [(path, new.with_name(f"{new.name}-{path.name[-12:]}"))
             for path in sorted(_listed(development)) if is_version_worktree(old, path)]
    return [*found, (old, new)]


def _move(development: Path, origin: Path, target: Path) -> None:
    if origin.is_dir() and not origin.is_symlink():
        if os.path.lexists(target):
            raise RuntimeError(f"A origem {origin} e o destino {target} existem. Confira os dois antes de continuar.")
        git(development, "worktree", "move", str(origin), str(target))
    elif target.is_dir():
        # Interrupted between the rename and the update of Git.
        if origin in _listed(development):
            git(development, "worktree", "repair", str(target))
    else:
        print(f"AVISO: o worktree {origin} não existe mais no disco e não foi movido.", file=sys.stderr)


def _move_stable(development: Path, origin: Path, target: Path) -> None:
    if not (target.is_dir() or origin.is_dir()):
        raise RuntimeError(f"O runtime não está em {origin} nem em {target}.")
    _move(development, origin, target)
    if not os.path.lexists(origin):
        origin.symlink_to(target)
    elif origin.resolve() != target:
        raise RuntimeError(f"{origin} precisa ser um link para {target}.")


def steps(development: Path, common: Path, home: Path) -> list[tuple[str, Callable[[], None]]]:
    """Each step of the migration with its description, in order."""
    found = [(f"criar {home}, só do dono", partial(data_folder.save, common, data_folder.Record(home, False, True)))]
    found += [(f"mover {common / name} para {home / name}, com link no lugar", partial(_start_share, common, home, name))
              for name in _shared()]
    *versions, (old, new) = _moves(development, home)
    found += [(f"mover {origin} para {target}", partial(_move, development, origin, target))
              for origin, target in versions]
    found.append((f"mover {old} para {new}, com link no caminho antigo", partial(_move_stable, development, old, new)))
    done = data_folder.Record(home, True, True)
    found.append(("concluir o registro da pasta de dados", partial(data_folder.save, common, done)))
    return found


def _start_share(common: Path, home: Path, name: str) -> None:
    _private(home)
    _private(home / data_folder.TASKS)
    _share(common, home, name)


def _check(development: Path, common: Path, home: Path) -> None:
    """Refuse before the first step what would stop the migration in the middle."""
    ancestor = next(path for path in (home, *home.parents) if path.exists())
    listed = _listed(development)
    moves = _moves(development, home)
    for origin in (*(common / name for name in _shared()), *(origin for origin, _ in moves)):
        if origin.is_dir() and not origin.is_symlink() and origin.stat().st_dev != ancestor.stat().st_dev:
            raise RuntimeError(f"{home} fica em outro sistema de arquivos que {origin}. Informe outra pasta em --home.")
    for origin, target in moves:
        if listed.get(origin):
            raise RuntimeError(f"O worktree {origin} está travado. Use git worktree unlock antes de migrar.")
        if origin.is_dir() and not origin.is_symlink() and os.path.lexists(target):
            raise RuntimeError(f"A origem {origin} e o destino {target} existem. Confira os dois antes de migrar.")
    for name in _shared():
        old, new = common / name, home / name
        if old.is_dir() and not old.is_symlink() and os.path.lexists(new):
            raise RuntimeError(f"Há estado em {old} e em {new}. Junte-os num só antes de migrar.")


def _require_idle(worktrees) -> None:
    """Name the consumer that is running. The caller holds the lock of Flexus."""
    for project in installations.known(worktrees):
        if project.root == worktrees.development:
            continue
        problem = project.problem
        if not problem:
            try:
                with exclusive(installations._home(worktrees, project.root), project.root):
                    continue
            except Busy:
                raise Busy(f"Migração recusada: há um ciclo ativo no projeto {project.root}.") from None
            except (RuntimeError, OSError) as exc:
                problem = exc
        # A running cycle also takes a slot, which is checked apart.
        print(f"AVISO: não foi possível conferir {project.root or project.record}: {problem}", file=sys.stderr)


def _staying(worktrees) -> list[Path]:
    """Worktrees of open executions, which keep the path that their state and harness session recorded."""
    commons = {worktrees.common}
    for project in installations.known(worktrees):
        if project.root and project.root.is_dir():
            try:
                commons.add(Path(git(project.root, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()))
            except RuntimeError:
                continue
    return sorted(record.worktree for common in commons for record in executions.records(common) if record.present)


def _apply(worktrees, home: Path, recorded: bool) -> None:
    """The part of migrate under the lock of the versions. A recorded migration has already checked the active one."""
    development, common = worktrees.development, worktrees.common
    with versions_lock(common):
        # A step interrupted between the rename and the link would otherwise create the directory again.
        for name in _shared():
            if not os.path.lexists(common / name) and (home / name).is_dir():
                (common / name).symlink_to(home / name)
        if not recorded:
            revision = type(worktrees)(development, data_folder.previous(development), common).active()
            if not data_folder.supported(development, revision):
                raise RuntimeError(f"A versão ativa {revision[:12]} não conhece a pasta de dados. Promova antes.")
        _check(development, common, home)
        _require_idle(worktrees)
        with limits.frozen(common):
            for _, run in steps(development, common, home):
                run()


def migrate(worktrees, wanted: Path | None, apply: bool) -> None:
    """Show what moves to the data folder and, with apply, move it. The caller of apply holds the lock of Flexus."""
    development, common = worktrees.development, worktrees.common
    recorded = data_folder.record(common)
    if recorded and recorded.complete:
        data_folder.destination(development, common, wanted)
        print(f"Nada a mover: a instalação já usa {recorded.home}.")
        return
    if recorded and not recorded.migrated:
        raise data_folder.incomplete(recorded)
    old = data_folder.previous(development)
    if not recorded and not (old.is_dir() and not old.is_symlink()):
        raise RuntimeError(f"Não há runtime em {old} para migrar. Use init para instalar.")
    home = data_folder.destination(development, common, wanted)
    print(f"Migração para {home}:")
    for description, _ in steps(development, common, home):
        print(f"  {description}")
    for path in _staying(worktrees):
        print(f"  permanece, até a execução terminar: {path}")
    if not apply:
        print("Nada foi gravado. Repita com --apply para mover.")
        return
    _apply(worktrees, home, recorded is not None)
    print(f"Migração concluída. Runtime: {home / data_folder.STABLE}. O caminho antigo {old} continua como link.")
