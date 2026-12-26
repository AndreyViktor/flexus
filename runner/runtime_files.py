"""Files of the runtime, derived from the declared packages and data, and first-party imports resolved by the AST."""
from __future__ import annotations

import ast
from pathlib import Path, PurePosixPath

from runner.gates import git

# Packages with Python code. Each one needs __init__.py at its top.
PACKAGES = ("runner", "providers", "flexus_config", "panel")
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
    for package in PACKAGES:
        if f"{package}/__init__.py" not in entries:
            raise RuntimeError(f"{revision[:12]} não contém {package}/__init__.py.")
    for data in DATA:
        if data not in entries and not any(path.startswith(f"{data}/") for path in entries):
            raise RuntimeError(f"{revision[:12]} não contém {data}.")
    return sorted(entries)


def _first_party(tracked: set[str]) -> set[str]:
    """Top-level names tracked as name.py or as a directory with some .py file."""
    names = set()
    for path in tracked:
        if path.endswith(".py"):
            parts = PurePosixPath(path).parts
            names.add(parts[0][:-3] if len(parts) == 1 else parts[0])
    return names


def _resolve(module: str, tracked: set[str]) -> str | None:
    base = module.replace(".", "/")
    for candidate in (f"{base}.py", f"{base}/__init__.py"):
        if candidate in tracked:
            return candidate
    return None


def _imported(path: str, tree: ast.AST) -> list[list[str]]:
    """Return, for each import, the module names that may satisfy it, in order of preference."""
    package = PurePosixPath(path).parent.parts
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend([alias.name] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                parts = list(package[:len(package) - node.level + 1]) if node.level <= len(package) else []
                if not parts:
                    continue
                base = ".".join([*parts, *([node.module] if node.module else [])])
            else:
                base = node.module
            found.extend([f"{base}.{alias.name}", base] for alias in node.names)
    return found


def undeclared_imports(root: Path, revision: str, entries: list[str]) -> list[tuple[str, str]]:
    """Return sorted (module, importer) pairs of first-party imports that resolve outside the given files."""
    tracked = set(filter(None, git(root, "ls-tree", "-r", "-z", "--name-only", revision).split("\0")))
    first_party = _first_party(tracked)
    declared = set(entries)
    missing = set()
    for path in entries:
        if not path.endswith(".py"):
            continue
        tree = ast.parse(git(root, "show", f"{revision}:{path}"), filename=path)
        for options in _imported(path, tree):
            if options[-1].split(".")[0] not in first_party:
                continue
            resolved = next(filter(None, (_resolve(name, tracked) for name in options)), None)
            if resolved not in declared:
                missing.add((options[-1], path))
    return sorted(missing)
