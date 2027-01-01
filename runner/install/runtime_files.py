"""Files of the runtime, derived from the declared packages and data, and first-party imports outside of them."""
from __future__ import annotations

import ast
from pathlib import Path, PurePosixPath

from runner.gates.gate_base import blobs, git
from runner.gates.module_imports import imported, parse, resolve

# Packages with Python code. Each of their folders with code needs __init__.py.
PACKAGES = ("runner", "providers", "flexus_config", "panel", "scripts")
# Data read by the runtime: a directory needs at least one tracked file, a file must be tracked itself.
DATA = ("schemas", "defaults", "prices", "quality-gates/methodology.json", "VERSION", "launcher", "pyproject.toml",
        "requirements-config.txt")


def _entries(root: Path, revision: str) -> dict[str, str]:
    """Return mode by path of every entry tracked in the commit under the declaration."""
    output = git(root, "ls-tree", "-r", "-z", revision, "--", *PACKAGES, *DATA)
    entries = {}
    for record in filter(None, output.split("\0")):
        meta, path = record.split("\t", 1)
        entries[path] = meta.split(" ", 1)[0]
    return entries


def runtime_files(root: Path, revision: str) -> list[str]:
    """Return the sorted runtime files of a commit, or raise RuntimeError naming what is absent or irregular."""
    entries = _entries(root, revision)
    for path, mode in sorted(entries.items()):
        if not mode.startswith("100"):
            raise RuntimeError(f"{revision[:12]}:{path} precisa ser um arquivo regular.")
    for init in _inits(entries):
        if init not in entries:
            raise RuntimeError(f"{revision[:12]} não contém {init}.")
    for data in DATA:
        if data not in entries and not any(path.startswith(f"{data}/") for path in entries):
            raise RuntimeError(f"{revision[:12]} não contém {data}.")
    return sorted(entries)


def _inits(entries: dict[str, str]) -> list[str]:
    """The __init__.py of each package and of each of their folders that holds Python code, directly or below."""
    folders = set(PACKAGES)
    for path in entries:
        parts = PurePosixPath(path).parts
        if path.endswith(".py") and parts[0] in PACKAGES:
            folders.update("/".join(parts[:end]) for end in range(2, len(parts)))
    return [f"{folder}/__init__.py" for folder in sorted(folders)]


def _first_party(tracked: set[str]) -> set[str]:
    """Top-level names tracked as name.py or as a directory with some .py file."""
    names = set()
    for path in tracked:
        if path.endswith(".py"):
            parts = PurePosixPath(path).parts
            names.add(parts[0][:-3] if len(parts) == 1 else parts[0])
    return names


def _defines(tree: ast.Module | None, name: str) -> bool:
    """Whether a package may give this name itself. A star import or __getattr__ may give any name."""
    if tree is None or name == "*":
        return True
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            found.add(node.id)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            found.add(node.name)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            found.update((alias.asname or alias.name).split(".")[0] for alias in node.names)
    return bool(found & {name, "*", "__getattr__"})


def _resolved(options: list[str], tracked: set[str], trees: dict[str, ast.Module | None]) -> tuple[str, str | None]:
    """The module of an import and its file. An __init__.py does not stand for a submodule that it lacks."""
    for name in options:
        found = resolve(name, tracked)
        if not found:
            continue
        submodule = name != options[0] and found.endswith("/__init__.py")
        if submodule and not _defines(trees.get(found), options[0].rsplit(".", 1)[1]):
            return options[0], None
        return name, found
    return options[-1], None


def undeclared_imports(root: Path, revision: str, entries: list[str]) -> list[tuple[str, str]]:
    """Return sorted (module, importer) pairs of first-party imports that resolve outside the given files."""
    tracked = set(filter(None, git(root, "ls-tree", "-r", "-z", "--name-only", revision).split("\0")))
    first_party = _first_party(tracked)
    declared = set(entries)
    sources = [path for path in entries if path.endswith(".py")]
    # A source with a syntax error has no tree and is left to the gates.
    trees = dict(zip(sources, map(parse, blobs(root, (f"{revision}:{path}" for path in sources)))))
    missing = set()
    for path, tree in trees.items():
        for options in imported(path, tree) if tree else ():
            if options[-1].split(".")[0] not in first_party:
                continue
            module, file = _resolved(options, tracked, trees)
            if file not in declared:
                missing.add((module, path))
    return sorted(missing)


def require_imports(root: Path, revision: str) -> None:
    """Raise RuntimeError naming each first-party import of the runtime that has no file in it."""
    missing = undeclared_imports(root, revision, runtime_files(root, revision))
    if missing:
        found = ", ".join(f"{module} (importado por {importer})" for module, importer in missing)
        raise RuntimeError(f"{revision[:12]} não contém os arquivos do runtime de dogfooding: {found}.")
