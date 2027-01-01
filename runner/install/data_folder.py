"""Where the data folder of the user is, which holds what an installation of Flexus keeps outside its repositories.

The record in the Git directory of Flexus says where it is. Without a record, the installation keeps the earlier
layout, with the runtime beside the development checkout. Launchd and cron declare only PATH and HOME, and every
version shares that directory, so the location is not an environment variable.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path

from runner.gates.gate_base import git
from runner.machine import projects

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
