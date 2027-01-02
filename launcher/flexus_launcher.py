"""The flexus command of the package: install the version that it carries and run the active runtime.

The data folder keeps an internal repository with the commit of each installed version. An installation made from a
development checkout is updated only by promote, so this command just runs its runtime. Only the standard library is
used, and nothing of the runtime is imported.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

try:
    import fcntl
except ImportError:  # Native Windows, which main refuses.
    fcntl = None

BUNDLE = Path(__file__).resolve().parent / "flexus_data"
SCRIPT = "scripts/flexus-worktree.py"
# Commands about the project of the current folder. tick without a project covers all of them.
PROJECT_COMMANDS = ("run", "status", "pause", "cancel", "schedule", "panel", "runbook")
# Outside a repository, these would act on the installation itself.
NEED_PROJECT = ("run", "pause", "cancel", "schedule", "runbook")


def _git(root: Path, *args: str, data: bytes | None = None, check: bool = True) -> str | None:
    """Return the output, or None when an unchecked command fails."""
    try:
        result = subprocess.run(["git", *args], cwd=root, input=data, capture_output=True)
    except FileNotFoundError as error:
        if error.filename != "git":
            raise
        raise RuntimeError("O Git não foi encontrado no PATH.") from None
    if result.returncode:
        if not check:
            return None
        raise RuntimeError(f"git {' '.join(args)}: {result.stderr.decode('utf-8', 'replace').strip()}")
    return result.stdout.decode("utf-8").strip()


def _common(root: Path) -> Path | None:
    if not root.is_dir():
        return None
    found = _git(root, "rev-parse", "--path-format=absolute", "--git-common-dir", check=False)
    return Path(found).resolve() if found else None


def data_folder() -> Path:
    folder = Path.home() / ".flexus"
    if folder.is_symlink():
        raise RuntimeError(f"A pasta de dados não pode ser um link: {folder}")
    return folder.resolve()


def _import(source: Path, commit: str) -> None:
    """Add one commit of the package to the internal repository, without its history."""
    if not (source / ".git").is_dir():
        source.mkdir(mode=0o700, exist_ok=True)
        _git(source, "init", "-q")
    shallow = source / ".git/shallow"
    listed = shallow.read_text().split() if shallow.exists() else []
    if commit not in listed:
        _git(source, "index-pack", "--stdin", data=(BUNDLE / "pack").read_bytes())
        shallow.write_text("".join(f"{item}\n" for item in (*listed, commit)))


def install(folder: Path) -> int:
    """Install the version of the package, once. The tag of the version is written last and marks the end."""
    release = json.loads((BUNDLE / "release.json").read_text(encoding="utf-8"))
    commit, version = release["commit"], release["version"]
    source, runtime = folder / "source", folder / "runtime"
    folder.mkdir(mode=0o700, exist_ok=True)
    descriptor = os.open(folder, os.O_RDONLY)
    try:
        # Another first call waits here and then finds the tag.
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        if runtime.exists():
            if _common(runtime) != source / ".git":
                return 0
        elif not source.exists() and any(folder.iterdir()):
            raise RuntimeError(f"A pasta de dados {folder} não está vazia e não pertence a esta instalação.")
        if (source / ".git").is_dir():
            tagged = _git(source, "rev-parse", "--verify", "-q", f"refs/tags/v{version}^{{commit}}", check=False)
            if tagged == commit and runtime.exists():
                return 0
            if tagged and tagged != commit:
                raise RuntimeError(f"A versão {version} instalada é o commit {tagged}, e a do pacote é {commit}.")
        _import(source, commit)
        _git(source, "checkout", "-q", "-f", "--detach", commit)
        # What the installation prints would mix with the answer of the command.
        return subprocess.run([sys.executable, "-I", "-B", str(source / SCRIPT), "_adopt", commit], cwd=source,
                              stdout=sys.stderr).returncode
    finally:
        os.close(descriptor)


def arguments(folder: Path, given: list) -> list:
    """Name the project of the current folder in the commands that take one."""
    if not given or given[0] not in PROJECT_COMMANDS or {"-h", "--help"} & set(given):
        return given
    names = (word.split("=")[0] for word in given[1:])
    if any(len(name) > 4 and "--project-dir".startswith(name) for name in names):
        return given
    found = _git(Path.cwd(), "rev-parse", "--show-toplevel", check=False)
    if not found:
        if given[0] in NEED_PROJECT:
            raise RuntimeError("Execute dentro do repositório Git do projeto ou informe --project-dir.")
        return given
    root = Path(found).resolve()
    # The backlog of Flexus runs without the option. A worktree of one of its executions still names that execution.
    if _common(root) == _common(folder / "runtime") and root.parent != folder / "worktrees":
        return given
    return [*given, "--project-dir", str(root)]


def main() -> int:
    if fcntl is None:
        print(("ERRO: o Flexus não roda no Windows nativo, porque o sandbox dos agentes não funciona nele. Instale o "
              "WSL2 e use o Flexus dentro dele, conforme o guia: "
              "https://github.com/AndreyViktor/flexus/blob/main/docs/INSTALLATION.md#windows-pelo-wsl2"), file=sys.stderr)
        return 1
    try:
        folder = data_folder()
        if code := install(folder):
            return code
        script = str(folder / "runtime" / SCRIPT)
        command = [sys.executable, "-I", "-B", script, *arguments(folder, sys.argv[1:])]
        sys.stdout.flush()
        os.execv(sys.executable, command)
    except (RuntimeError, OSError, ValueError, KeyError) as error:
        print(f"ERRO: {error}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
