"""Activation of a version: the release gates of the candidate and the change of the stable worktree."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Callable

from runner import home
from runner.cycle.checkouts import git, require_commit
from runner.cycle.cycle_gates import run_gates
from runner.gates import gates, reuse
from runner.install import data_folder
from runner.install.runtime_files import require_imports
from runner.records import telemetry


def activate(worktrees, revision: str, *, data: Path | None = None) -> None:
    """Data is the folder of a first installation. Without it, the installed runtime changes version."""
    if (data or data_folder.data(worktrees.common)) and not data_folder.supported(worktrees.development, revision):
        raise RuntimeError(f"A versão {revision[:12]} não conhece a pasta de dados e não pode ser ativada.")
    worktrees.approve(revision)
    if data:
        # Recorded first, so that an interrupted init can be repeated on the same folder.
        data_folder.save(worktrees.common, data_folder.Record(data, False, False))
        home.prepare(worktrees.common, data)
        worktrees = replace(worktrees, runtime=data / data_folder.STABLE)
    if data and not worktrees.runtime.exists():
        git(worktrees.development, "worktree", "add", "--detach", str(worktrees.runtime), revision)
    else:
        git(worktrees.runtime, "switch", "--detach", revision)
    worktrees.require_active(revision)
    if data:
        data_folder.save(worktrees.common, data_folder.Record(data, True, False))
    print(f"Runtime ativo: {revision} · {worktrees.runtime}")


def validate_and_activate(worktrees, reference: str, catalog: Callable[..., gates.Catalog], *, initialize: bool,
                          folder: Path | None = None) -> None:
    """Catalog joins the gates of a commit, from the worktrees and the revision."""
    revision = worktrees.resolve(reference)
    require_commit(worktrees.development, revision)
    data = None
    if initialize:
        recorded = data_folder.record(worktrees.common)
        old = data_folder.previous(worktrees.development)
        if recorded and recorded.migrated and not recorded.complete:
            raise data_folder.incomplete(recorded)
        if old.exists() or old.is_symlink():
            hint = "" if recorded else ". Para movê-lo para a pasta de dados, use migrate"
            raise RuntimeError(f"O destino do runtime já existe: {old}{hint}")
        data = data_folder.destination(worktrees.development, worktrees.common, folder)
        target = data / data_folder.STABLE
        if (target.exists() or target.is_symlink()) and not (recorded and not recorded.complete):
            raise RuntimeError(f"O destino do runtime já existe: {target}")
        active = None
    else:
        active = worktrees.active()
        if revision == active:
            raise RuntimeError("O candidato já é a versão ativa.")
    candidate = catalog(worktrees, revision)
    require_imports(worktrees.development, revision)
    selected = catalog(worktrees, active).revised(candidate) if active else candidate
    promote_gates(worktrees, revision, selected, active)
    if active:
        worktrees.require_active(active)
    activate(worktrees, revision, data=data)


def promote_gates(worktrees, revision: str, selected: gates.Catalog, active: str | None) -> None:
    """Run the release stage and record its results, failed ones too, for the start of later cycles."""
    environment = reuse.environment()
    with telemetry.Telemetry(worktrees.common / reuse.PROMOTIONS) as records:
        def report(result: gates.Result) -> None:
            records.gate("release", revision, result, getattr(selected.waivers.get(result.gate.id), "expires", None),
                         gates.definition(result.gate, revision, environment))

        try:
            run_gates(worktrees.development, revision, "release", selected, trusted=active, previous=active,
                      report=report)
        finally:
            records.save()
