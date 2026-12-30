"""Code that nobody uses, excepts that swallow any error and imports across a declared boundary (T119).

Only what the task introduced is judged. The project declares, in quality-gates/code-rules.json, the names used from
outside and the boundaries. Names are compared without types: a namesake in use hides an unused one.
"""
from __future__ import annotations

import ast
from collections import Counter
import json
from pathlib import Path, PurePosixPath

from jsonschema import Draft202012Validator

from flexus_config.configuration import ConfigError, unique_json_object, validate
from runner.changed_code import (Change, Violation, current, current_sources, only, reference_files,
                                 reference_sources)

RULES = "quality-gates/code-rules.json"
SCHEMA = Path(__file__).resolve().parents[1] / "schemas/code-rules-0.1.0.schema.json"
BROAD = ("Exception", "BaseException")


def _parse(source: bytes | None) -> ast.Module | None:
    """A source with a syntax error is left to the rule of syntax."""
    try:
        return None if source is None else ast.parse(source)
    except (SyntaxError, ValueError):
        return None


def _rules(data: bytes | None) -> dict:
    empty = {"used": [], "boundaries": []}
    if data is None:
        return empty
    document = json.loads(data, object_pairs_hook=unique_json_object)
    validate(document, Draft202012Validator(json.loads(SCHEMA.read_text(encoding="utf-8"))), RULES)
    return document


def load(root: Path, revision: str | None = None) -> tuple[dict, str | None]:
    """The rules of a commit, or of the tree without one, with the reason when the file is not valid."""
    if revision is None:
        data = current(root, RULES)
    else:
        data = reference_sources(root, revision, RULES).get(RULES)
    try:
        return _rules(data), None
    except (ConfigError, ValueError) as exc:
        return _rules(None), str(exc)


def declared_used(root: Path) -> set[tuple[str, str]]:
    return {(item["path"], item["name"]) for item in load(root)[0]["used"]}


class _Names(ast.NodeVisitor):
    """The definitions of a project and the places that read each name.

    A place is the set of definitions around it, so that a use inside the body of a definition does not count for it.
    """

    def __init__(self):
        self.definitions: list[tuple[str, str, str, int, int]] = []  # path, qualified name, name, line, number
        self.uses: dict[str, set[frozenset[int]]] = {}
        self.path, self.number = "", 0
        self.owners: frozenset[int] = frozenset()
        self.prefix, self.inherited = "", False

    def read(self, path: str, tree: ast.Module) -> None:
        self.path = path
        self.visit(tree)

    def _use(self, name: str) -> None:
        self.uses.setdefault(name, set()).add(self.owners)

    def _define(self, name: str, line: int, judged: bool) -> int:
        self.number += 1
        if judged and not name.startswith("__"):
            self.definitions.append((self.path, self.prefix + name, name, line, self.number))
        return self.number

    def _enter(self, node: ast.AST, judged: bool, inherited: bool) -> None:
        number = self._define(node.name, node.lineno, judged)
        before = self.owners, self.prefix, self.inherited
        self.owners, self.prefix = self.owners | {number}, f"{self.prefix}{node.name}."
        self.inherited = inherited
        self.generic_visit(node)
        self.owners, self.prefix, self.inherited = before

    def visit_FunctionDef(self, node) -> None:
        # A test is run by its framework, and so may be a method of a class that inherits from another.
        self._enter(node, not (node.name.startswith("test") or self.inherited), False)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, node) -> None:
        inherits = any(not (isinstance(base, ast.Name) and base.id == "object") for base in node.bases)
        self._enter(node, not PurePosixPath(self.path).name.startswith("test"), inherits)

    def _assigned(self, targets: list[ast.expr], value: ast.expr | None) -> None:
        for target in targets:
            for item in ast.walk(target):
                if not (isinstance(item, ast.Name) and isinstance(item.ctx, ast.Store)):
                    continue
                if item.id == "__all__":
                    self._exported(value)
                elif not self.owners:
                    self._define(item.id, item.lineno, True)

    def _exported(self, value: ast.expr | None) -> None:
        for item in ast.walk(value) if value else ():
            if isinstance(item, ast.Constant) and isinstance(item.value, str):
                self._use(item.value)

    def visit_Assign(self, node) -> None:
        self._assigned(node.targets, node.value)
        self.generic_visit(node)

    def visit_AnnAssign(self, node) -> None:
        self._assigned([node.target], node.value)
        self.generic_visit(node)

    def visit_AugAssign(self, node) -> None:
        if isinstance(node.target, ast.Name) and node.target.id == "__all__":
            self._exported(node.value)
        self.generic_visit(node)

    def visit_Name(self, node) -> None:
        if isinstance(node.ctx, ast.Load):
            self._use(node.id)

    def visit_Attribute(self, node) -> None:
        self._use(node.attr)
        self.generic_visit(node)

    def visit_keyword(self, node) -> None:
        if node.arg:
            self._use(node.arg)
        self.generic_visit(node)

    def visit_alias(self, node) -> None:
        for part in node.name.split("."):
            self._use(part)


def _unused(sources: dict[str, bytes]) -> list[tuple[str, str, str, int]]:
    """Path, qualified name, name and line of each definition that nothing reads outside its own body."""
    names = _Names()
    for path, source in sorted(sources.items()):
        tree = _parse(source)
        if tree:
            names.read(path, tree)
    return [(path, qualified, name, line) for path, qualified, name, line, number in names.definitions
            if all(number in owners for owners in names.uses.get(name, ()))]


def _introduced_unused(root: Path, reference: str, used: set[tuple[str, str]]) -> list[Violation]:
    """What is unused now and, at the reference, did not exist or had a use. A moved definition is the same."""
    pending = [item for item in _unused(current_sources(root, ".py"))
               if not {(item[0], item[1]), (item[0], item[2])} & used]
    if not pending:
        return []
    old = _unused(reference_sources(root, reference, ".py"))
    for key in (lambda item: (item[0], item[1]), lambda item: item[1]):
        known = Counter(map(key, old))
        kept = []
        for item in pending:
            if known[key(item)]:
                known[key(item)] -= 1
                old.remove(next(earlier for earlier in old if key(earlier) == key(item)))
            else:
                kept.append(item)
        pending = kept
    return [Violation(f"{path}:{line} {qualified} sem uso", path) for path, qualified, _, line in pending]


def _swallows(handler: ast.ExceptHandler) -> bool:
    """A handler of any error that neither raises nor reads what it caught."""
    kind = handler.type
    kinds = kind.elts if isinstance(kind, ast.Tuple) else [kind]
    if not (kind is None or any(isinstance(item, ast.Name) and item.id in BROAD for item in kinds)):
        return False
    return not any(isinstance(node, ast.Raise) or (isinstance(node, ast.Name) and node.id == handler.name)
                   for statement in handler.body for node in ast.walk(statement))


def _handlers(path: str, tree: ast.Module):
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler) and _swallows(node):
            yield (ast.dump(node), Violation(
                f"{path}:{node.lineno} except engole qualquer erro: nomeie os tipos, relance ou use o erro", path))


def _crossings(boundaries: list[dict]):
    """Finder of the imports of a source that cross a boundary."""
    # Imported here, since runtime_files imports runner.gates, which imports this module.
    from runner.runtime_files import imported

    def within(module: str, package: str) -> bool:
        return module == package or module.startswith(f"{package}.")

    def found(path: str, tree: ast.Module):
        module = path[:-3].replace("/", ".")
        crossed = [item for item in boundaries if within(module, item["from"])]
        for node in ast.walk(tree) if crossed else ():
            if not isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            options = imported(path, node)
            for item in crossed:
                target = next((names[-1] for names in options
                               if any(within(name, item["to"]) for name in names)), None)
                if target:
                    yield ((item["from"], item["to"], target), Violation(
                        f"{path}:{node.lineno} importa {target}: a fronteira impede {item['from']} de importar "
                        f"{item['to']} ({item['reason']})", path))

    return found


def _new(changes: list[Change], find) -> list[Violation]:
    """What find gives for the current sides and not, as often, for the earlier ones."""
    known: Counter = Counter()
    for change in changes:
        tree = _parse(change.before)
        if tree:
            known.update(key for key, _ in find(change.former, tree))
    found = []
    for change in changes:
        tree = _parse(change.after)
        for key, violation in find(change.path, tree) if tree else ():
            if known[key]:
                known[key] -= 1
            else:
                found.append(violation)
    return found


def judge(root: Path, reference: str, changes: list[Change]) -> list[Violation]:
    rules, error = load(root)
    found = [Violation(f"{RULES}: {error}", RULES)] if error else []
    code = only(changes, ".py")
    if not code:
        return found
    # A boundary of the reference still holds in the delivery that removes it.
    boundaries = {(item["from"], item["to"]): item
                  for item in [*rules["boundaries"], *load(root, reference)[0]["boundaries"]]}
    used = {(item["path"], item["name"]) for item in rules["used"]}
    return [*found, *_introduced_unused(root, reference, used), *_new(code, _handlers),
            *_new(code, _crossings(list(boundaries.values())))]


def claims(root: Path, base: str, head: str) -> list[str]:
    """One line for each name that the delivery declares as used, for the review to judge."""
    if RULES not in reference_files(root, head):
        return []
    known = {(item["path"], item["name"]) for item in load(root, base)[0]["used"]}
    return [f"Uso declarado: {item['path']} · {item['name']} · {item['reason']} · {RULES}"
            for item in load(root, head)[0]["used"] if (item["path"], item["name"]) not in known]
