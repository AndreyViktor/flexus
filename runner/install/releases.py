"""Numbered versions of Flexus: what a project may require of them, how one is chosen and installed.

The number is the VERSION file of a commit. A released version is the tag v<number> on a validated commit.
"""
from __future__ import annotations

from pathlib import Path
import re

from runner.gates.gate_base import git
from runner.install import data_folder
from runner.records import versions

NUMBER = "VERSION"
# Internal repository of an installation made from the package, inside the data folder.
SOURCE = "source"
REPOSITORY = "https://github.com/AndreyViktor/flexus.git"
# The schema of flexus.yaml accepts the same forms.
REQUIREMENT = re.compile(r">=\d+\.\d+(\.\d+)?|\d+\.\d+\.\d+")


def number(root: Path, revision: str) -> str | None:
    """The number of a commit, or None for one without it."""
    if not git(root, "ls-tree", revision, "--", NUMBER):
        return None
    found = git(root, "show", f"{revision}:{NUMBER}").strip()
    return found if versions.order(found) else None


def parse(requirement: str) -> tuple[bool, tuple[int, int, int]]:
    """Return whether the requirement is a minimum, and its number."""
    if not isinstance(requirement, str) or not REQUIREMENT.fullmatch(requirement):
        raise RuntimeError(f"flexus.yaml.flexus precisa ser '>=X.Y', '>=X.Y.Z' ou 'X.Y.Z', e não {requirement!r}.")
    digits = requirement.removeprefix(">=")
    return requirement.startswith(">="), versions.order(digits if digits.count(".") == 2 else f"{digits}.0")


def satisfies(requirement: str, found: str | None) -> bool:
    minimum, wanted = parse(requirement)
    position = versions.order(found)
    return position is not None and (position >= wanted if minimum else position == wanted)


def tagged(root: Path, value: str) -> str | None:
    """The commit of the tag of a version, or None."""
    name = f"refs/tags/v{value}"
    if not git(root, "for-each-ref", "--format=%(refname)", name).strip():
        return None
    return git(root, "rev-parse", "--verify", f"{name}^{{commit}}").strip()


def choose(worktrees, requirement: str) -> str | None:
    """The installed commit that serves the requirement. A minimum runs on the active one, so a rollback holds."""
    minimum, wanted = parse(requirement)
    development = worktrees.development
    if not minimum:
        value = ".".join(map(str, wanted))
        released = tagged(development, value)
        if released and worktrees.approved(released) and number(development, released) == value:
            return released
    active = worktrees.active()
    return active if satisfies(requirement, number(development, active)) else None


def refusal(worktrees, requirement: str, current: str) -> RuntimeError:
    """Tell what the project requires, what is installed and how to update."""
    _, wanted = parse(requirement)
    value = ".".join(map(str, wanted))
    message = (f"O projeto exige o Flexus {requirement}, e a versão instalada é "
               f"{number(worktrees.development, current) or 'sem número'} ({current}). Atualize com: "
               f"uv tool install --force 'git+{REPOSITORY}@v{value}'")
    folder = data_folder.data(worktrees.common)
    if not folder or worktrees.development != folder / SOURCE:
        message += ". Nesta instalação de desenvolvimento, atualize o checkout e use promote"
    return RuntimeError(f"{message}.")


def check_fields(pinned: str | None, requirement: str | None) -> None:
    if pinned is not None and requirement is not None:
        raise RuntimeError("flexus.yaml declara runtime e flexus. Mantenha só o campo flexus.")


def adopt(worktrees, revision: str, activate) -> None:
    """Install the commit of a package in its internal repository. The caller holds the lock of Flexus.

    A newer number becomes the active version. An older one is only validated, for a project that fixes it.
    """
    development = worktrees.development
    if development != (Path.home() / data_folder.DEFAULT / SOURCE).resolve():
        raise RuntimeError("A adoção de um pacote vale só para o repositório interno da instalação.")
    value = number(development, revision)
    if value is None:
        raise RuntimeError(f"A versão {revision[:12]} não tem número em {NUMBER}.")
    recorded = data_folder.record(worktrees.common)
    if not recorded or not recorded.complete:
        activate(worktrees, revision, data=development.parent)
    elif versions.order(value) > (versions.order(number(development, worktrees.active())) or ()):
        activate(worktrees, revision)
    else:
        git(development, "update-ref", f"refs/flexus/validated/{revision}", revision)
    # Written last: it marks the installation as concluded.
    git(development, "update-ref", f"refs/tags/v{value}", revision)
