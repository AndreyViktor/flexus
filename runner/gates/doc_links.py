"""Broken links and cited paths of the Markdown documents (T119).

A link is judged in every document, since renaming a file breaks documents that the task did not touch. A path between
backticks is judged only in the changed documents: evidences and ADRs cite what existed then. What was already broken at
the reference passes.
"""
from __future__ import annotations

from pathlib import Path, PurePosixPath
import posixpath
import re
from urllib.parse import unquote

from runner.gates.changed_code import Change, Violation, project_files, reference_files, reference_sources
from runner.records import telemetry

# Their text is moved or copied from other documents without change, and their relative links with it.
EXCLUDED = ("docs/history/progress/", "docs/FINDINGS.md")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
CODE = re.compile(r"(`+)(.+?)\1")
LINK = re.compile(r"\]\(\s*(<[^<>]*>|(?:[^()\s]|\([^()\s]*\))+)(?:\s+(?:\"[^\"]*\"|'[^']*'))?\s*\)")
DEFINITION = re.compile(r"^ {0,3}\[[^\]^]+\]:\s*(<[^<>]*>|\S+)")
EXTERNAL = re.compile(r"^(?:[a-zA-Z][\w+.-]*:|//)")
HEADING = re.compile(r"^ {0,3}#{1,6}\s+(.*?)(?:\s+#+)?\s*$")
ANCHOR = re.compile(r"<a\s+(?:id|name)=[\"']([^\"']+)")
# A path with an extension, maybe followed by a line or an anchor. Templates and globs are not paths.
CITED = re.compile(r"(?![^\s]*[*?<>{}\[\]$…])([\w.@-]+(?:/[\w.@-]+)*/[\w.@-]*\.[a-z0-9]{1,8})(?:[:#][\w.:-]*)?")


def _lines(text: str):
    """Number and text of each line outside a block of code or a comment."""
    text = re.sub(r"<!--.*?-->", lambda match: "\n" * match[0].count("\n"), text, flags=re.S)
    fence = None
    for number, line in enumerate(text.split("\n"), 1):
        marker = FENCE.match(line)
        if fence:
            fence = None if marker and marker[1].startswith(fence) else fence
        elif marker:
            fence = marker[1]
        else:
            yield number, line


def _links(text: str):
    """Number and destination of each link to the project."""
    for number, line in _lines(text):
        plain = CODE.sub("``", line)
        for match in [*LINK.finditer(plain), *DEFINITION.finditer(plain)]:
            destination = match[1].strip("<>")
            if destination and not EXTERNAL.match(destination):
                yield number, destination


def _citations(text: str):
    for number, line in _lines(text):
        for match in CODE.finditer(line):
            path = CITED.fullmatch(match[2])
            if path:
                yield number, path[1]


def _anchors(text: str) -> set[str]:
    """The anchors that GitHub gives to the headings, with the repeated ones numbered."""
    found: set[str] = set()
    for _, line in _lines(text):
        found.update(ANCHOR.findall(line))
        heading = HEADING.match(line)
        if not heading:
            continue
        title = re.sub(r"!?\[([^\]]*)\](?:\([^()]*\)|\[[^\]]*\])", r"\1", heading[1])
        title = re.sub(r"<[^>]+>|(?<!\w)_+|_+(?!\w)", "", title)
        slug = re.sub(r"[^\w\- ]", "", title.strip().lower()).replace(" ", "-")
        number, name = 0, slug
        while name in found:
            number += 1
            name = f"{slug}-{number}"
        found.add(name)
    return found


class _Side:
    """The documents and paths of the tree or of the reference."""

    def __init__(self, paths, documents: dict[str, bytes]):
        self.paths = set(paths)
        self.directories = {str(parent) for path in self.paths for parent in PurePosixPath(path).parents}
        self.roots = {path.split("/")[0] for path in self.paths if "/" in path}
        self.documents = {path: data.decode("utf-8", errors="replace") for path, data in documents.items()}
        self.anchors: dict[str, set[str]] = {}

    def exists(self, path: str) -> bool:
        return path in self.paths or path in self.directories

    def target(self, document: str, destination: str) -> tuple[str, str] | None:
        """The path and anchor that a link names, when it is broken."""
        path, _, anchor = destination.partition("#")
        path, anchor = unquote(path.split("?")[0]), unquote(anchor)
        if not path:
            path = document
        else:
            base = "" if path.startswith("/") else posixpath.dirname(document)
            path = posixpath.normpath(posixpath.join(base, path.lstrip("/")))
        # A link that leaves the project points to the site that shows it.
        if path == ".." or path.startswith("../"):
            return None
        if not self.exists(path):
            return path, anchor
        if anchor and path in self.documents:
            if path not in self.anchors:
                self.anchors[path] = _anchors(self.documents[path])
            if anchor not in self.anchors[path]:
                return path, anchor
        return None

    def judged(self):
        return [(path, text) for path, text in sorted(self.documents.items()) if not path.startswith(EXCLUDED)]


def _tree(root: Path) -> _Side:
    paths = project_files(root)
    return _Side(paths, {path: (root / path).read_bytes() for path in paths if path.endswith(".md")})


def _reference(root: Path, revision: str) -> _Side:
    return _Side(reference_files(root, revision), reference_sources(root, revision, ".md"))


def _broken_links(side: _Side):
    for document, text in side.judged():
        for number, destination in _links(text):
            target = side.target(document, destination)
            if target:
                yield target, Violation(telemetry.mask(f"{document}:{number} link quebrado: {destination}"), document)


def _cited(side: _Side, roots: set[str], documents: set[str]):
    """The paths that the documents cite under a directory of the project."""
    for document, text in side.judged():
        if document in documents:
            for number, path in _citations(text):
                if path.split("/")[0] in roots:
                    yield document, number, path


def judge(root: Path, reference: str, changes: list[Change]) -> list[Violation]:
    if not changes:
        return []
    now = _tree(root)
    links = list(_broken_links(now))
    changed = {change.path for change in changes if change.after is not None and change.path.endswith(".md")}
    before = _reference(root, reference) if links or changed else None
    if before is None:
        return []
    known = {target for target, _ in _broken_links(before)}
    found = [violation for target, violation in links if target not in known]
    roots = now.roots | before.roots
    stale = {path for _, _, path in _cited(before, roots, set(before.documents)) if not before.exists(path)}
    return found + [
        Violation(telemetry.mask(f"{document}:{number} caminho inexistente: {path}"), document)
        for document, number, path in _cited(now, roots, changed) if not (now.exists(path) or path in stale)]


def removed_citations(root: Path, reference: str, changes: list[Change]) -> list[str]:
    """Citations, in documents that the task did not change, of paths that it removed. They only warn."""
    removed = {change.former for change in changes if change.former != change.path or change.after is None}
    if not removed:
        return []
    now = _tree(root)
    unchanged = set(now.documents) - {change.path for change in changes}
    roots = now.roots | {path.split("/")[0] for path in removed if "/" in path}
    return [f"Caminho removido ainda citado: {document}:{number} · {path}"
            for document, number, path in _cited(now, roots, unchanged) if path in removed and not now.exists(path)]
