"""Cycles of imports among the modules of the project that a task creates, and the modules that each one imports more.

A group is a set of modules that reach one another. One that does not fit in a group of the reference fails, since no
exception accepts a cycle. A cycle closed only by imports for annotations, and a longer list of imports, only warn.
It imports nothing of the gates, so that it does not take part in their cycle.
"""
from __future__ import annotations

import ast
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

from runner.gates.changed_code import Change, Violation, current_sources, only, reference_sources
from runner.gates.module_imports import imported, parse, resolve

# (importer, imported) of two modules, with the file and the line of the first such import.
Edges = dict


class Graph(NamedTuple):
    paths: dict[str, str]
    runtime: Edges
    every: Edges


def _module(path: str) -> str:
    return path[:-3].replace("/", ".").removesuffix(".__init__")


@lru_cache(maxsize=4096)
def _statements(path: str, source: bytes) -> tuple[tuple[int, list[str], bool], ...]:
    """Line, possible names and whether it is only for annotations, of each import of a source, by line.

    Kept by content, so that a file without a difference is read once for both sides.
    """
    tree = parse(source)
    if tree is None:
        return ()
    annotations, statements = set(), []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            statements.append(node)
        elif isinstance(node, ast.If):
            # The body of an `if TYPE_CHECKING`. Its else runs.
            if getattr(node.test, "id", getattr(node.test, "attr", None)) == "TYPE_CHECKING":
                annotations.update(id(inner) for statement in node.body for inner in ast.walk(statement))
    return tuple((node.lineno, options, id(node) in annotations)
                 for node in sorted(statements, key=lambda item: item.lineno) for options in imported(path, node))


def _graph(sources: dict[str, bytes]) -> Graph:
    graph = Graph({_module(path): path for path in sources}, {}, {})
    tracked = set(sources)
    for path, source in sorted(sources.items()):
        for line, options, annotation in _statements(path, source):
            found = next(filter(None, (resolve(name, tracked) for name in options)), None)
            edge = _module(path), _module(found) if found else ""
            if not found or edge[0] == edge[1]:
                continue
            graph.every.setdefault(edge, (path, line))
            if not annotation:
                graph.runtime.setdefault(edge, (path, line))
    graph.every.update(graph.runtime)
    return graph


def _successors(edges: Edges) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for source, target in sorted(edges):
        found.setdefault(source, []).append(target)
    return found


def _ways(successors: dict[str, list[str]], start: str) -> dict[str, list[str]]:
    """The shortest way from start to every module that it reaches."""
    ways = {start: [start]}
    pending = [start]
    for module in pending:
        for target in successors.get(module, ()):
            if target not in ways:
                ways[target] = [*ways[module], target]
                pending.append(target)
    return ways


def _groups(edges: Edges) -> list[frozenset[str]]:
    successors = _successors(edges)
    reached = {module: set(_ways(successors, module)) for module in successors}
    groups = {frozenset(other for other in reached[module] if module in reached.get(other, ()))
              for module in successors}
    return sorted((group for group in groups if len(group) > 1), key=sorted)


def _new_cycles(before: Edges, after: Edges, former: dict[str, str]) -> list[tuple[list[str], tuple[str, int]]]:
    """For each group that is new or larger, the ways through the imports that closed it, with their place.

    Former gives the earlier name of a renamed module, so that the rename does not make its cycle new.
    """
    old_groups = _groups(before)
    successors = _successors(after)
    found, cited = [], set()

    def known(edge: tuple[str, str]) -> bool:
        earlier = tuple(former.get(module, module) for module in edge)
        return earlier in before or any(set(earlier) <= group for group in old_groups)

    for group in _groups(after):
        if any({former.get(module, module) for module in group} <= old for old in old_groups):
            continue
        for edge in sorted(after):
            if set(edge) <= group and edge not in cited and not known(edge):
                way = [edge[0], *_ways(successors, edge[1])[edge[0]]]
                cited.update(zip(way, way[1:]))
                found.append((way, after[edge]))
    return found


def _sides(root: Path, reference: str, changes: list[Change]) -> tuple[Graph, Graph, dict[str, str]] | None:
    """The graphs of the reference and of the tree, and the renamed modules. None without a change of Python."""
    code = only(changes, ".py")
    if not code:
        return None
    former = {_module(change.path): _module(change.former) for change in code
              if change.before is not None and change.after is not None}
    return _graph(reference_sources(root, reference, ".py")), _graph(current_sources(root, ".py")), former


def judge(root: Path, reference: str, changes: list[Change]) -> list[Violation]:
    sides = _sides(root, reference, changes)
    if sides is None:
        return []
    old, new, former = sides
    return [Violation(f"{path}:{line} ciclo novo ou ampliado de imports: {' → '.join(way)}", path)
            for way, (path, line) in _new_cycles(old.runtime, new.runtime, former)]


def notices(root: Path, reference: str, changes: list[Change]) -> list[str]:
    """The new cycles closed by annotations and the modules that import more modules of the project than before."""
    sides = _sides(root, reference, changes)
    if sides is None:
        return []
    old, new, former = sides
    found = [f"Ciclo só de anotação: {path}:{line} · {' → '.join(way)}"
             for way, (path, line) in _new_cycles(old.every, new.every, former)
             if any(edge not in new.runtime for edge in zip(way, way[1:]))]
    earlier, current = (Counter(source for source, _ in graph.every) for graph in (old, new))
    for module, path in sorted(new.paths.items()):
        name = former.get(module, module)
        if name in old.paths and current[module] > earlier[name]:
            found.append(f"Mais imports: {path} · de {earlier[name]} para {current[module]} módulos do projeto")
    return found
