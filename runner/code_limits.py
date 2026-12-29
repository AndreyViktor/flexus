"""Limits of complexity, size and names of the code that a task changes, compared with a reference commit.

Only what changed is judged. Code that already exceeded a limit has to leave better, or at least no larger. Every limit
and option is a constant of the runtime: nothing comes from a file of the project that is judged.
"""
from __future__ import annotations

import ast
from collections import Counter
from dataclasses import dataclass
import inspect
from importlib import metadata
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from typing import IO

from flexus_config.configuration import ConfigError
from runner.handoffs import read_handoff
from runner.reading import git
from runner.roles import DEVELOPER, HANDOFFS

VERSION = "0.17.8"
COMPLEXITY = 10
LINES = 500
SUFFIXES = (".py", ".js")
# Violations named in the reason of the gate. The output holds all of them.
NAMED = 20
# A limit of 0 makes Ruff report the value of every function.
OPTIONS = ("check", "--isolated", "--no-cache", "--ignore-noqa", "--target-version", "py39", "--select",
           "C901,F401,F821,F841", "--config", "lint.mccabe.max-complexity=0", "--output-format", "json")
MEASURED = re.compile(r"\((\d+) > 0\)$")
DEVELOPER_HANDOFF = re.compile(rf"{HANDOFFS}/(T\d{{3}})/(\d+)-{DEVELOPER}\.json")
DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


@dataclass(frozen=True)
class Change:
    """A changed file of code. A side is None when there is no code there."""
    path: str
    before: bytes | None
    after: bytes | None


@dataclass(frozen=True, eq=False)
class Function:
    path: str
    name: str
    dump: str
    complexity: int
    line: int


@dataclass(frozen=True)
class Violation:
    """Value is None for what no exception can accept."""
    text: str
    path: str
    function: str | None = None
    value: int | None = None


def _untracked(root: Path, *paths: str) -> list[str]:
    return [path for path in git(root, "ls-files", "--others", "--exclude-standard", "-z", "--", *paths).split("\0")
            if path]


def _blob(root: Path, mode: str, name: str, path: str) -> bytes | None:
    """A regular file of code at the reference. A link or a submodule is not code."""
    if not (mode.startswith("100") and path.endswith(SUFFIXES)):
        return None
    return subprocess.run(["git", "cat-file", "blob", name], cwd=root, capture_output=True, check=True).stdout


def _current(root: Path, path: str) -> bytes | None:
    target = root / path
    if not path.endswith(SUFFIXES) or target.is_symlink() or not target.is_file():
        return None
    return target.read_bytes()


def changed_code(root: Path, base: str) -> list[Change]:
    """The code that differs between the reference and the tree, with a renamed file compared with its former path."""
    fields = iter(git(root, "diff", "--raw", "--no-abbrev", "-M", "-z", base, "--").split("\0"))
    found = []
    for header in fields:
        if not header:
            continue
        mode, _, name, _, status = header.lstrip(":").split()
        former = next(fields)
        path = next(fields) if status.startswith("R") else former
        found.append(Change(path, _blob(root, mode, name, former), _current(root, path)))
    found += [Change(path, None, _current(root, path)) for path in _untracked(root)]
    return [change for change in found if change.before is not None or change.after is not None]


def _ruff(sources: dict[str, bytes]) -> dict[str, list[dict]]:
    """Findings of Ruff for each Python source, run once outside the project."""
    try:
        version = metadata.version("ruff")
    except metadata.PackageNotFoundError:
        version = None
    if version != VERSION:
        _unavailable(f"exige o Ruff {VERSION} e encontrou {version or 'nenhum'}; instale com "
                     f"{sys.executable} -m pip install -r requirements-dev.txt")
    with tempfile.TemporaryDirectory(prefix="flexus-limits-") as directory:
        root = Path(directory).resolve()
        for name, source in sources.items():
            (root / name).parent.mkdir(parents=True)
            (root / name).write_bytes(source)
        result = subprocess.run([sys.executable, "-I", "-B", "-m", "ruff", *OPTIONS, *sources], cwd=root,
                                capture_output=True, text=True, encoding="utf-8")
        if result.returncode not in (0, 1):
            _unavailable(f"não conseguiu rodar o Ruff: {result.stderr.strip()}")
        found: dict[str, list[dict]] = {name: [] for name in sources}
        for item in json.loads(result.stdout):
            found[Path(item["filename"]).resolve().relative_to(root).as_posix()].append(item)
    return found


def _unavailable(message: str) -> None:
    # Imported here, since runner.gates imports this module.
    from runner.gates import GateUnavailable

    raise GateUnavailable(f"O gate code-limits {message}.")


def _definitions(node: ast.AST, prefix: str = ""):
    for child in ast.iter_child_nodes(node):
        inner = prefix
        if isinstance(child, DEFINITIONS):
            inner = f"{prefix}{child.name}."
            if not isinstance(child, ast.ClassDef):
                yield f"{prefix}{child.name}", child
        yield from _definitions(child, inner)


def _functions(path: str, source: bytes, findings: list[dict]) -> list[Function]:
    """The functions of a source with their complexity. A source that does not parse has none."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return []
    for node in ast.walk(tree):
        # A docstring indented in another place is still the same.
        if isinstance(node, DEFINITIONS) and ast.get_docstring(node) is not None:
            node.body[0].value.value = inspect.cleandoc(node.body[0].value.value)
    measured = {item["location"]["row"]: int(MEASURED.search(item["message"])[1])
                for item in findings if item["code"] == "C901"}
    return [Function(path, name, ast.dump(node), measured[node.lineno], node.lineno)
            for name, node in _definitions(tree) if node.lineno in measured]


def _pair(old: list[Function], pending: list[Function], key) -> list[tuple[Function, Function]]:
    """Consume one earlier function for each pending one with the same key."""
    found = []
    for item in list(pending):
        match = next((earlier for earlier in old if key(earlier) == key(item)), None)
        if match:
            old.remove(match)
            pending.remove(item)
            found.append((item, match))
    return found


def _altered(old: list[Function], new: list[Function]) -> list[tuple[Function, int | None]]:
    """Each function that the task created or altered, with its earlier complexity or None when it is new.

    One that stayed or only moved is left out.
    """
    old, pending = list(old), list(new)
    _pair(old, pending, lambda item: (item.path, item.name, item.dump))
    _pair(old, pending, lambda item: item.dump)
    found = [(item, earlier.complexity) for item, earlier in
             _pair(old, pending, lambda item: (item.path, item.name))]
    for item in pending:
        same = [earlier for earlier in old if earlier.name.split(".")[-1] == item.name.split(".")[-1]]
        if len(same) == 1:
            old.remove(same[0])
        found.append((item, same[0].complexity if len(same) == 1 else None))
    return found


def _complexity(old: list[Function], new: list[Function]) -> list[Violation]:
    found = []
    for function, before in _altered(old, new):
        limit = COMPLEXITY if before is None else max(COMPLEXITY, before - 1)
        if function.complexity > limit:
            found.append(Violation(f"{function.path}:{function.line} {function.name}: complexidade "
                                   f"{function.complexity}, limite {limit}", function.path, function.name,
                                   function.complexity))
    return found


def _count(source: bytes | None) -> int:
    return 0 if not source else source.count(b"\n") + (not source.endswith(b"\n"))


def _size(change: Change) -> list[Violation]:
    lines, limit = _count(change.after), max(LINES, _count(change.before))
    if lines <= limit:
        return []
    return [Violation(f"{change.path}: {lines} linhas, limite {limit}", change.path, value=lines)]


def _introduced(path: str, before: list[dict], after: list[dict]) -> list[Violation]:
    """Syntax errors of the current file and the names that it has more often than before."""
    syntax = [item for item in after if item["code"] in (None, "invalid-syntax")]
    if syntax:
        return [Violation(f"{path}:{syntax[0]['location']['row']} erro de sintaxe: {syntax[0]['message']}", path)]
    known = Counter((item["code"], item["message"]) for item in before)
    found = []
    for item in sorted(after, key=lambda entry: entry["location"]["row"]):
        key = item["code"], item["message"]
        if item["code"] == "C901":
            continue
        if known[key]:
            known[key] -= 1
        else:
            found.append(Violation(f"{path}:{item['location']['row']} {item['code']} {item['message']}", path))
    return found


def _python(changes: list[Change]) -> list[Violation]:
    sides = {f"{side}/{number}/{Path(change.path).name}": source
             for number, change in enumerate(changes) if change.path.endswith(".py")
             for side, source in (("old", change.before), ("new", change.after)) if source is not None}
    if not sides:
        return []
    findings = _ruff(sides)
    old: list[Function] = []
    new: list[Function] = []
    found = []
    for number, change in enumerate(changes):
        before, after = (f"{side}/{number}/{Path(change.path).name}" for side in ("old", "new"))
        if before in sides:
            old += _functions(change.path, sides[before], findings[before])
        if after in sides:
            new += _functions(change.path, sides[after], findings[after])
            found += _introduced(change.path, findings.get(before, []), findings[after])
    return _complexity(old, new) + found


def declared(root: Path, *revisions: str) -> dict[tuple[str, str | None], dict]:
    """Exceptions of the developer handoffs added since the reference. The last one of a target holds.

    Revisions is the reference, followed by the commit of the delivery when the tree holds nothing else.
    """
    names = git(root, "diff", "--name-only", "--diff-filter=A", "--no-renames", "-z", *revisions, "--",
                HANDOFFS).split("\0")
    handoffs = sorted((match[1], int(match[2]), match[0]) for name in [*names, *_untracked(root, HANDOFFS)]
                      if (match := DEVELOPER_HANDOFF.fullmatch(name)))
    found = {}
    for task, _, name in handoffs:
        try:
            handoff = read_handoff((root / name).read_text(encoding="utf-8"), DEVELOPER, task, name)
        except (ConfigError, OSError, ValueError):
            continue
        for item in handoff.get("limit_exceptions", ()):
            found[item["path"], item.get("function")] = {**item, "handoff": name}
    return found


def _line(item: dict) -> str:
    return (f"Exceção de limite: {item['path']} · {item.get('function') or 'arquivo'} · valor {item['value']} · "
            f"{item['reason']} · {item['handoff']}")


def claims(root: Path, base: str, head: str) -> list[str]:
    """One line for each exception, for the review to judge."""
    return [_line(item) for item in declared(root, base, head).values()]


def check(context, output: IO[bytes] | None = None) -> str | None:
    """The verifier of the gate. The reference is the initial commit of the task, or the base without one."""
    reference = context.initial or context.base
    changes = changed_code(context.root, reference)
    violations = [item for change in changes for item in _size(change)] + _python(changes)
    exceptions = declared(context.root, reference) if violations else {}
    failed, lines = [], []
    for violation in violations:
        exception = exceptions.get((violation.path, violation.function))
        if violation.value is not None and exception and violation.value <= exception["value"]:
            lines += [violation.text, _line(exception)]
        else:
            failed.append(violation.text)
    if output is not None:
        output.write("".join(f"{line}\n" for line in [*failed, *lines]).encode("utf-8", errors="replace"))
    if not failed:
        return None
    rest = f"; e mais {len(failed) - NAMED}" if len(failed) > NAMED else ""
    return f"reprovou o código alterado: {'; '.join(failed[:NAMED])}{rest}"
