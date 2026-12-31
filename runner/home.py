"""Data folder of the user, which holds what an installation of Flexus keeps outside its repositories.

The record in the Git directory of Flexus says where it is. Without a record, the installation keeps the earlier
layout, with the runtime beside the development checkout. Launchd and cron declare only PATH and HOME, and every
version shares that directory, so the location is not an environment variable.

The state shared by every project moves to the folder and leaves a link in the Git directory, so that earlier versions
keep using the same limits and records. Each step of the migration looks at the disk and does only what is missing.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import partial
import hashlib
import json
import os
from pathlib import Path
import sys
from typing import Callable

from runner.gate_base import git
from runner.locks import Busy, exclusive, versions_lock
from runner.runtimes import is_version_worktree

RECORD = "flexus-home.json"
VERSION = "0.1.0"
# Relative to the HOME of the person.
DEFAULT = ".flexus"
STABLE = "runtime"
TASKS = "worktrees"


@dataclass(frozen=True)
class Record:
    """An incomplete one belongs to an interrupted init or, when migrated, to an interrupted migration."""
    home: Path
    complete: bool
    migrated: bool


def record(common: Path) -> Record | None:
    """An unreadable record is an error, never the earlier layout."""
    path = common / RECORD
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
        found = Record(Path(document["home"]), document["complete"], document["migrated"])
        if (document["version"] != VERSION or not found.home.is_absolute()
                or not isinstance(found.complete, bool) or not isinstance(found.migrated, bool)):
            raise ValueError("versão desconhecida ou campo inválido")
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise RuntimeError(f"Registro da pasta de dados ilegível em {path}: {type(exc).__name__}: {exc}. "
                           "O arquivo foi preservado.") from exc
    return found


def save(common: Path, value: Record) -> None:
    from runner import projects

    projects.write_record(common / RECORD, {"version": VERSION, "home": str(value.home), "complete": value.complete,
                                            "migrated": value.migrated})


def incomplete(value: Record) -> RuntimeError:
    command = "migrate --apply" if value.migrated else "init"
    return RuntimeError(f"A instalação em {value.home} está incompleta. Repita {command} pelo checkout de "
                        "desenvolvimento.")


def data(common: Path) -> Path | None:
    """Return the data folder in use, or None on the earlier layout."""
    found = record(common)
    if found and not found.complete:
        raise incomplete(found)
    return found.home if found else None


def previous(development: Path) -> Path:
    """The stable runtime of the earlier layout. After a migration, a link to the one in the data folder."""
    return development.with_name(f"{development.name}-runtime")


def stable(development: Path, common: Path) -> Path:
    found = record(common)
    return found.home / STABLE if found else previous(development)


def task_prefix(home: Path, project: Path) -> Path:
    """Start of the path of the task worktrees of a project. Projects with the same name stay apart."""
    return home / TASKS / f"{project.name}-{hashlib.sha256(os.fsencode(project)).hexdigest()[:8]}"


def supported(development: Path, revision: str) -> bool:
    """Tell whether a version of the runtime knows the data folder."""
    return bool(git(development, "ls-tree", revision, "--", "runner/home.py").strip())


def destination(development: Path, common: Path, wanted: Path | None = None) -> Path:
    """Choose and check the data folder. Nothing is written."""
    recorded = record(common)
    asked = Path(os.path.abspath((wanted or (recorded.home if recorded else Path.home() / DEFAULT)).expanduser()))
    if asked.is_symlink():
        raise RuntimeError(f"A pasta de dados não pode ser um link: {asked}")
    home = asked.resolve()
    if recorded and home != recorded.home:
        raise RuntimeError(f"Esta instalação já usa a pasta de dados {recorded.home}, e não {home}.")
    for repository in (development.resolve(), common.resolve()):
        if home == repository or repository in home.parents:
            raise RuntimeError(f"A pasta de dados {home} não pode ficar dentro do repositório {repository}.")
    if home.exists():
        if not home.is_dir():
            raise RuntimeError(f"A pasta de dados precisa ser um diretório: {home}")
        if not recorded and any(home.iterdir()):
            raise RuntimeError(f"A pasta de dados {home} não está vazia e não pertence a esta instalação.")
    return home


def _shared() -> tuple[str, ...]:
    """Directories of the Git directory of Flexus that every version and project use."""
    from runner import installations, limits, projects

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
    _private(home / TASKS)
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
    old, new = previous(development), home / STABLE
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
    found = [(f"criar {home}, só do dono", partial(save, common, Record(home, False, True)))]
    found += [(f"mover {common / name} para {home / name}, com link no lugar", partial(_start_share, common, home, name))
              for name in _shared()]
    *versions, (old, new) = _moves(development, home)
    found += [(f"mover {origin} para {target}", partial(_move, development, origin, target))
              for origin, target in versions]
    found.append((f"mover {old} para {new}, com link no caminho antigo", partial(_move_stable, development, old, new)))
    found.append(("concluir o registro da pasta de dados", partial(save, common, Record(home, True, True))))
    return found


def _start_share(common: Path, home: Path, name: str) -> None:
    _private(home)
    _private(home / TASKS)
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
    from runner import installations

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
    from runner import executions, installations

    commons = {worktrees.common}
    for project in installations.known(worktrees):
        if project.root and project.root.is_dir():
            try:
                commons.add(Path(git(project.root, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()))
            except RuntimeError:
                continue
    return sorted(record.worktree for common in commons for record in executions.records(common) if record.present)


def migrate(worktrees, wanted: Path | None, apply: bool) -> None:
    """Show what moves to the data folder and, with apply, move it. The caller of apply holds the lock of Flexus."""
    from runner import limits

    development, common = worktrees.development, worktrees.common
    recorded = record(common)
    if recorded and recorded.complete:
        destination(development, common, wanted)
        print(f"Nada a mover: a instalação já usa {recorded.home}.")
        return
    if recorded and not recorded.migrated:
        raise incomplete(recorded)
    old = previous(development)
    if not recorded and not (old.is_dir() and not old.is_symlink()):
        raise RuntimeError(f"Não há runtime em {old} para migrar. Use init para instalar.")
    home = destination(development, common, wanted)
    print(f"Migração para {home}:")
    for description, _ in steps(development, common, home):
        print(f"  {description}")
    for path in _staying(worktrees):
        print(f"  permanece, até a execução terminar: {path}")
    if not apply:
        print("Nada foi gravado. Repita com --apply para mover.")
        return
    with versions_lock(common):
        # A step interrupted between the rename and the link would otherwise create the directory again.
        for name in _shared():
            if not os.path.lexists(common / name) and (home / name).is_dir():
                (common / name).symlink_to(home / name)
        if not recorded:
            revision = type(worktrees)(development, old, common).active()
            if not supported(development, revision):
                raise RuntimeError(f"A versão ativa {revision[:12]} não conhece a pasta de dados. Promova antes.")
        _check(development, common, home)
        _require_idle(worktrees)
        with limits.frozen(common):
            for _, run in steps(development, common, home):
                run()
    print(f"Migração concluída. Runtime: {home / STABLE}. O caminho antigo {old} continua como link.")
