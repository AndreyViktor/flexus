"""No test or product code reads a planning document of the real checkout (T101 C2).

A commit that only changes those documents does not run the command gates again, so no gate may depend on them.
The search is static, over the syntax tree: it follows the paths that start at a name defined with __file__ and the
relative paths opened directly, since the gates run at the root of the checkout.
"""
import ast
from pathlib import Path
import runpy
import unittest
from unittest import mock

from runner.gates import reuse

CHECKOUT = Path(__file__).resolve().parents[2]
FOLDERS = ("tests", "runner", "providers", "flexus_config", "panel", "scripts")
READS = ("read_text", "read_bytes", "open")


def planning(path):
    path = path.rsplit(":", 1)[-1].removeprefix("./")
    return (path in reuse.PLANNING_FILES or path.startswith(reuse.PLANNING_DIRECTORIES)
            or f"{path}/" in reuse.PLANNING_DIRECTORIES)


def names_in(node):
    return {item.id for item in ast.walk(node) if isinstance(item, ast.Name)}


def assignments(tree):
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            yield node.targets[0].id, node.value


def values(node, constants, loops):
    """Texts that an expression can stand for: literals, module constants, tuples of them and loop variables."""
    if isinstance(node, ast.Constant):
        return [node.value] if isinstance(node.value, str) else []
    if isinstance(node, ast.Name):
        if node.id in loops:
            # The loop variable hides a constant of the same name, and is not looked up again.
            rest = {name: bound for name, bound in loops.items() if name != node.id}
            return values(loops[node.id], constants, rest)
        return constants.get(node.id, [])
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return [text for item in node.elts for text in values(item, constants, loops)]
    if isinstance(node, ast.Starred):
        return values(node.value, constants, loops)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "Path":
        return [text for item in node.args for text in values(item, constants, loops)]
    return []


def chain(node):
    """Base and right operands of a chain of path divisions."""
    parts = []
    while isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        parts.insert(0, node.right)
        node = node.left
    return node, parts


def reads(sources):
    """Return (file, path) of each planning document that the sources reach in the real checkout."""
    trees = {name: ast.parse(text) for name, text in sources.items()}
    # Names of the real root and of paths below it, such as ROOT and SUITE, shared because they are imported.
    roots = {"__file__": ""}
    constants = {}
    for tree in trees.values():
        for name, value in assignments(tree):
            base, parts = chain(value)
            known = names_in(base) & roots.keys()
            if known:
                prefix = [roots[item] for item in known]
                prefix += [text for part in parts for text in values(part, constants, {})]
                roots[name] = "/".join(filter(None, prefix))
            elif found := values(value, constants, {}):
                constants.setdefault(name, []).extend(found)
    found = set()
    for file, tree in trees.items():
        local = dict(constants)
        for name, value in assignments(tree):
            if own := values(value, constants, {}):
                local[name] = own
        for path in paths_of(tree, roots, local, {}):
            if planning(path):
                found.add((file, path.rsplit(":", 1)[-1]))
    return found


def paths_of(node, roots, constants, loops):
    """Paths reached below a node, with the loop variables that are bound there."""
    if isinstance(node, (ast.For, ast.AsyncFor)) and isinstance(node.target, ast.Name):
        loops = {**loops, node.target.id: node.iter}
    elif isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
        loops = {**loops, **{item.target.id: item.iter for item in node.generators
                             if isinstance(item.target, ast.Name)}}
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        base, parts = chain(node)
        if names_in(base) & roots.keys():
            found = [roots[name] for name in names_in(base) & roots.keys() if roots[name]] or [""]
            for part in parts:
                options = values(part, constants, loops) or [None]
                found = ["/".join(filter(None, (path, text))) for path in found for text in options]
            yield from found
    elif isinstance(node, ast.Call):
        function = node.func
        arguments = [*node.args, *(item.value for item in node.keywords)]
        owner = function.value if isinstance(function, ast.Attribute) else None
        rooted = any(names_in(item) & roots.keys() for item in (*arguments, *([owner] if owner else [])))
        texts = [text for item in arguments for text in values(item, constants, loops)]
        if rooted:
            yield from texts
            yield "/".join(texts)
        if isinstance(function, ast.Name) and function.id == "open" and node.args:
            yield from values(node.args[0], constants, loops)
        if isinstance(function, ast.Attribute) and function.attr in READS:
            yield from values(function.value, constants, loops)
    for child in ast.iter_child_nodes(node):
        yield from paths_of(child, roots, constants, loops)


def checkout_sources():
    return {path.relative_to(CHECKOUT).as_posix(): path.read_text(encoding="utf-8")
            for folder in FOLDERS for path in sorted((CHECKOUT / folder).rglob("*.py"))}


class PlanningDocumentTests(unittest.TestCase):
    def test_no_code_reads_a_planning_document_of_the_checkout(self):
        self.assertEqual(reads(checkout_sources()), set())

    def test_the_runtime_copies_no_planning_document(self):
        # The fixture of tests/worktrees reads these from the checkout through names that the search cannot follow.
        script = runpy.run_path(str(CHECKOUT / "scripts/flexus-worktree.py"))
        listed = [*script["INSTRUCTIONS"], *script["ROLE_INSTRUCTIONS"].values()]
        self.assertEqual([path for path in listed if planning(path)], [])

    def test_the_search_finds_each_way_of_reading(self):
        source = """
ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
BACKLOG = Path("docs/TASKS.md")
NAMES = ("docs/ROADMAP.md",)
def read():
    (ROOT / BACKLOG).read_text()
    (DOCS / "PROGRESS.md").read_text()
    for path in (*NAMES, "docs/specs/a.md"):
        (ROOT / path).read_text()
    ROOT.joinpath("docs", "FINDINGS.md")
    git(ROOT, "show", "HEAD:docs/design/a.md")
    open("docs/specs/b.md")
    (temporary / "docs/design/c.md").read_text()
"""
        self.assertEqual({path for _, path in reads({"code.py": source})},
                         {"docs/TASKS.md", "docs/PROGRESS.md", "docs/ROADMAP.md", "docs/specs/a.md",
                          "docs/FINDINGS.md", "docs/design/a.md", "docs/specs/b.md"})

    def test_the_search_finds_the_readings_that_exist(self):
        # The same search, with these two documents listed, has to report where the checkout already reads them.
        listed = reuse.PLANNING_FILES | {"docs/PILOT.md", "docs/WORKFLOW.md"}
        with mock.patch.object(reuse, "PLANNING_FILES", listed):
            found = reads(checkout_sources())
        self.assertLessEqual({("tests/config/test_pilot_proposal.py", "docs/PILOT.md"),
                              ("tests/runner/test_facts.py", "docs/WORKFLOW.md")}, found)


if __name__ == "__main__":
    unittest.main()
