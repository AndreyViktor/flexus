"""The code-limits verifier: limits of complexity, size and names of the code that a task changes, compared with a
reference commit, together with the other rules of the code.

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
from typing import IO, Callable

from flexus_config.configuration import ConfigError
from runner import code_rules, doc_links, duplicates, import_cycles, leaked_secrets, telemetry
from runner.changed_code import Change, Violation, changed_files, listed_paths, only, untracked
from runner.handoffs import read_handoff
from runner.roles import DEVELOPER, HANDOFFS

VERSION = "0.17.8"
COMPLEXITY = 10
LINES = 500
CLASS_LINES = 300
# A longer changed file only warns the review.
LARGE = 400
SUFFIXES = (".py", ".js")
# Violations named in the reason of the gate. The output holds all of them.
NAMED = 20
# A limit of 0 makes Ruff report the value of every function.
OPTIONS = ("check", "--isolated", "--no-cache", "--ignore-noqa", "--target-version", "py39", "--select",
           "C901,F401,F821,F841", "--config", "lint.mccabe.max-complexity=0", "--output-format", "json")
MEASURED = re.compile(r"\((\d+) > 0\)$")
DEVELOPER_HANDOFF = re.compile(rf"{HANDOFFS}/(T\d{{3}})/(\d+)-{DEVELOPER}\.json")
DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


# Limit of each kind of definition, how much one above it has to shrink when it changes, and how the value is told.
RULES = {"function": (COMPLEXITY, 1, "complexidade {}"), "class": (CLASS_LINES, 0, "{} linhas")}


@dataclass(frozen=True, eq=False)
class Definition:
    """A function, measured by its complexity, or a class, by its lines."""
    path: str
    name: str
    dump: str
    value: int
    line: int
    kind: str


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
            yield f"{prefix}{child.name}", child
        yield from _definitions(child, inner)


def _class(path: str, name: str, node: ast.ClassDef) -> Definition:
    """From the class line to the last one. The size is part of what changes, and the own name is not."""
    size = node.end_lineno - node.lineno + 1
    own, node.name = node.name, ""
    dump = f"{size} {ast.dump(node)}"
    node.name = own
    return Definition(path, name, dump, size, node.lineno, "class")


def _measured(path: str, source: bytes, findings: list[dict]) -> list[Definition]:
    """The functions and classes of a source. A source that does not parse has none."""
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
    definitions = list(_definitions(tree))
    functions = [Definition(path, name, ast.dump(node), measured[node.lineno], node.lineno, "function")
                 for name, node in definitions if node.lineno in measured]
    return functions + [_class(path, name, node) for name, node in definitions if isinstance(node, ast.ClassDef)]


def _pair(old: list[Definition], pending: list[Definition], key) -> list[tuple[Definition, Definition]]:
    """Consume one earlier function for each pending one with the same key."""
    found = []
    for item in list(pending):
        match = next((earlier for earlier in old if key(earlier) == key(item)), None)
        if match:
            old.remove(match)
            pending.remove(item)
            found.append((item, match))
    return found


def _altered(old: list[Definition], new: list[Definition]) -> list[tuple[Definition, int | None]]:
    """Each definition that the task created or altered, with its earlier value or None when it is new.

    One that stayed or only moved is left out.
    """
    old, pending = list(old), list(new)
    _pair(old, pending, lambda item: (item.path, item.name, item.dump))
    _pair(old, pending, lambda item: item.dump)
    found = [(item, earlier.value) for item, earlier in
             _pair(old, pending, lambda item: (item.path, item.name))]
    for item in pending:
        same = [earlier for earlier in old if earlier.name.split(".")[-1] == item.name.split(".")[-1]]
        if len(same) == 1:
            old.remove(same[0])
        found.append((item, same[0].value if len(same) == 1 else None))
    return found


def _over(old: list[Definition], new: list[Definition], kind: str) -> list[Violation]:
    cap, shrink, told = RULES[kind]
    found = []
    for item, before in _altered([item for item in old if item.kind == kind],
                                 [item for item in new if item.kind == kind]):
        limit = cap if before is None else max(cap, before - shrink)
        if item.value > limit:
            found.append(Violation(f"{item.path}:{item.line} {item.name}: {told.format(item.value)}, limite {limit}",
                                   item.path, item.name, item.value))
    return found


def _count(source: bytes | None) -> int:
    return 0 if not source else source.count(b"\n") + (not source.endswith(b"\n"))


def _size(change: Change) -> list[Violation]:
    lines, limit = _count(change.after), max(LINES, _count(change.before))
    if lines <= limit:
        return []
    return [Violation(f"{change.path}: {lines} linhas, limite {limit}", change.path, value=lines)]


def _exported(path: str, item: dict, used: set[tuple[str, str]]) -> bool:
    """An unused import that the project declares as used from outside."""
    if item["code"] != "F401":
        return False
    name = item["message"].split("`")[1]
    return bool({(path, name), (path, name.split(".")[-1])} & used)


def _introduced(path: str, before: list[dict], after: list[dict], used: set[tuple[str, str]]) -> list[Violation]:
    """Syntax errors of the current file and the names that it has more often than before."""
    syntax = [item for item in after if item["code"] in (None, "invalid-syntax")]
    if syntax:
        return [Violation(f"{path}:{syntax[0]['location']['row']} erro de sintaxe: {syntax[0]['message']}", path)]
    known = Counter((item["code"], item["message"]) for item in before)
    found = []
    for item in sorted(after, key=lambda entry: entry["location"]["row"]):
        key = item["code"], item["message"]
        if item["code"] == "C901" or _exported(path, item, used):
            continue
        if known[key]:
            known[key] -= 1
        else:
            found.append(Violation(f"{path}:{item['location']['row']} {item['code']} {item['message']}", path))
    return found


def _python(changes: list[Change], used: set[tuple[str, str]]) -> list[Violation]:
    sides = {f"{side}/{number}/{Path(change.path).name}": source
             for number, change in enumerate(changes) if change.path.endswith(".py")
             for side, source in (("old", change.before), ("new", change.after)) if source is not None}
    if not sides:
        return []
    findings = _ruff(sides)
    old: list[Definition] = []
    new: list[Definition] = []
    found = []
    for number, change in enumerate(changes):
        before, after = (f"{side}/{number}/{Path(change.path).name}" for side in ("old", "new"))
        if before in sides:
            old += _measured(change.path, sides[before], findings[before])
        if after in sides:
            new += _measured(change.path, sides[after], findings[after])
            found += _introduced(change.path, findings.get(before, []), findings[after], used)
    return [item for kind in RULES for item in _over(old, new, kind)] + found


def declared(root: Path, *revisions: str) -> dict[tuple[str, str | None], dict]:
    """Exceptions of the developer handoffs added since the reference. The last one of a target holds.

    Revisions is the reference, followed by the commit of the delivery when the tree holds nothing else.
    """
    names = listed_paths(root, "diff", "--name-only", "--diff-filter=A", "--no-renames", "-z", *revisions, "--",
                         HANDOFFS)
    handoffs = sorted((match[1], int(match[2]), match[0]) for name in [*names, *untracked(root, HANDOFFS)]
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
    """One line for each exception and each name declared as used, for the review to judge."""
    return [*(_line(item) for item in declared(root, base, head).values()), *code_rules.claims(root, base, head)]


def _large(changes: list[Change]) -> list[str]:
    return [f"Arquivo grande: {change.path} · de {_count(change.before)} para {_count(change.after)} linhas"
            for change in only(changes, ".py")
            if change.after != change.before and _count(change.after) > LARGE]


def notices(root: Path, reference: str) -> list[str]:
    """What only warns the review. A failure becomes a line, never an error."""
    try:
        changes = changed_files(root, reference)
        return [*duplicates.notices(root, changes), *leaked_secrets.suspects(changes),
                *doc_links.removed_citations(root, reference, changes), *_large(changes),
                *import_cycles.notices(root, reference, changes)]
    except Exception as exc:
        return [f"Avisos do código: a procura falhou · {telemetry.mask(f'{type(exc).__name__}: {exc}')}"]


def reviewed(root: Path, judged: bool, search: Callable[[str, str], list[str]] | None):
    """The lines for the review: the notices, when the project has the gate, and what the other search gives."""
    def lines(reference: str, commit: str) -> list[str]:
        return [*(notices(root, reference) if judged else []), *(search(reference, commit) if search else [])]

    return lines


def check(context, output: IO[bytes] | None = None) -> str | None:
    """The verifier of the gate. The reference is the initial commit of the task, or the base without one."""
    reference = context.initial or context.base
    changes = changed_files(context.root, reference)
    code = only(changes, *SUFFIXES)
    violations = [item for change in code for item in _size(change)]
    violations += _python(code, code_rules.declared_used(context.root))
    violations += [*code_rules.judge(context.root, reference, changes),
                   *import_cycles.judge(context.root, reference, changes),
                   *doc_links.judge(context.root, reference, changes), *leaked_secrets.judge(changes)]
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
