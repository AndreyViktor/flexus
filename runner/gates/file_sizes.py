"""Size of code files and classes, and how much they grew in the last tasks that changed them (T129).

It imports no verifier, check or prompt of the Runner, so that any of them may measure without closing a cycle.
"""
from __future__ import annotations

import ast
from pathlib import Path, PurePosixPath
import re
from typing import Callable, Iterable

from runner.cycle.reading import content, git
from runner.gates import module_imports
from runner.gates.changed_code import current, project_files
from runner.records import telemetry

# A longer file only warns the review, and a plan that changes it decides whether to split it.
LARGE = 400
SUFFIXES = (".py", ".js")
DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
# The growth is measured from before the first of these last tasks.
TASKS = 5
# The largest files, and the largest classes of each one, that the facts name.
FILES = 30
CLASSES = 5
TASK = re.compile(r"\((T\d{3})\)")
QUOTED = re.compile(r"`([^`\n]+)`")


def count(source: bytes | None) -> int:
    return 0 if not source else source.count(b"\n") + (not source.endswith(b"\n"))


def definitions(node: ast.AST, prefix: str = ""):
    """Each function and class of a tree, with its name as Outer.inner."""
    for child in ast.iter_child_nodes(node):
        inner = prefix
        if isinstance(child, DEFINITIONS):
            inner = f"{prefix}{child.name}."
            yield f"{prefix}{child.name}", child
        yield from definitions(child, inner)


def span(node: ast.AST) -> int:
    """From the line of the definition to the last one."""
    return node.end_lineno - node.lineno + 1


def _classes(path: str, source: bytes | None) -> dict[str, int]:
    tree = module_imports.parse(source) if path.endswith(".py") else None
    if tree is None:
        return {}
    return {name: span(node) for name, node in definitions(tree) if isinstance(node, ast.ClassDef)}


def cited(root: Path, text: str) -> set[str]:
    """Code files that a path, a file name or a module name between backticks points to, when to only one."""
    files = [path for path in project_files(root) if path.endswith(SUFFIXES)]
    found = set()
    for token in QUOTED.findall(text):
        matches = [path for path in files if path == token] or [
            path for path in files
            if token in (PurePosixPath(path).name, PurePosixPath(path).stem)
            or path.rsplit(".", 1)[0] == token.replace(".", "/")]
        if len(matches) == 1:
            found.add(matches[0])
    return found


def _history(root: Path, path: str) -> tuple[list[str], str | None]:
    """The last tasks that changed the file, oldest first, and the commit before the first of them."""
    log = git(root, "log", "--format=%H %P%x09%s", "HEAD", "--", f":(literal){path}")
    tasks: list[str] = []
    before = None
    for line in log.splitlines():
        commits, _, title = line.partition("\t")
        task = TASK.search(title)
        if task is None or (task[1] not in tasks and len(tasks) == TASKS):
            continue
        if task[1] not in tasks:
            tasks.append(task[1])
        # The commit itself and then its parents. The first commit of the repository has none.
        before = next(iter(commits.split()[1:]), None)
    return tasks[::-1], before


def _earlier(root: Path, commit: str | None, path: str) -> bytes | None:
    # Both questions are kept by commit ID, and a failed show would be asked again by the next review.
    if commit is None or not git(root, "ls-tree", "--name-only", commit, "--", path):
        return None
    return content(root, commit, path)


def _grown(lines: int, before: int | None, tasks: list[str]) -> str:
    if not tasks:
        return f"{lines} linhas · sem tarefa no histórico"
    change = "novo" if before is None else f"{lines - before:+d} linhas"
    return f"{lines} linhas · {change} em {', '.join(tasks)}"


def _file(root: Path, path: str, source: bytes) -> list[str]:
    tasks, commit = _history(root, path)
    old = _earlier(root, commit, path)
    earlier = _classes(path, old)
    found = [f"Tamanho: {path} · {_grown(count(source), None if old is None else count(old), tasks)}"]
    classes = sorted(_classes(path, source).items(), key=lambda item: (-item[1], item[0]))
    found += [f"Tamanho: {path} · classe {name} · {_grown(lines, earlier.get(name), tasks)}"
              for name, lines in classes[:CLASSES]]
    if len(classes) > CLASSES:
        found.append(f"Tamanho: {path} · mais {len(classes) - CLASSES} classe(s) menores sem linha")
    return found


def lines(root: Path, paths: Callable[[], Iterable[str]]) -> list[str]:
    """The facts about the size of the code files among the paths. A failure becomes a line, never an error."""
    try:
        sources = {path: current(root, path) for path in set(paths()) if path.endswith(SUFFIXES)}
        largest = sorted((path for path, source in sources.items() if source is not None),
                         key=lambda path: (-count(sources[path]), path))
        found = [line for path in largest[:FILES] for line in _file(root, path, sources[path])]
        if len(largest) > FILES:
            found.append(f"Tamanho: mais {len(largest) - FILES} arquivo(s) menores sem linha")
        return found
    except Exception as exc:
        return [f"Tamanho: a medição falhou · {telemetry.mask(f'{type(exc).__name__}: {exc}')}"]
