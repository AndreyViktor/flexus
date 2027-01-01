"""Packaging of a promoted commit into a released version of Flexus."""
from __future__ import annotations

from pathlib import Path
import subprocess
import sys

from runner import runtimes
from runner.gates.gate_base import git
from runner.install import releases

BUILDER = "launcher/flexus_build.py"


def release(worktrees, reference: str, output: Path) -> None:
    """Package a promoted commit and tag it locally. Publishing the tag is a step of a person."""
    development = worktrees.development
    revision = worktrees.resolve(reference)
    if not worktrees.approved(revision):
        raise RuntimeError(f"Só um commit promovido vira versão. {revision[:12]} não passou nos gates da promoção.")
    value = releases.number(development, revision)
    if value is None or not git(development, "ls-tree", revision, "--", BUILDER):
        raise RuntimeError(f"{revision[:12]} não pode ser empacotado: faltam {releases.NUMBER} ou {BUILDER}.")
    existing = releases.tagged(development, value)
    if existing not in (None, revision):
        raise RuntimeError(f"A tag v{value} já está no commit {existing}. Aumente o número em {releases.NUMBER}.")
    path = runtimes.install(worktrees, revision)
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    built = subprocess.run([sys.executable, "-I", "-B", str(path / BUILDER), str(output)], cwd=path,
                           capture_output=True, text=True)
    if built.returncode:
        raise RuntimeError(f"O pacote não foi construído: {built.stderr.strip()}")
    if not existing:
        # The empty old value refuses a tag created meanwhile.
        git(development, "update-ref", f"refs/tags/v{value}", revision, "")
    print(f"Pacote: {output / built.stdout.strip()}")
    print(f"Tag local v{value} em {revision}. Publicar é um passo de uma pessoa: git push origin v{value}")
