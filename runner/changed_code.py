"""What the rules of the code-limits verifier share: the difference from the reference and the files of both sides."""
from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
import subprocess

from runner.reading import git


@dataclass(frozen=True)
class Change:
    """A changed regular file. A side is None when there is no regular file there."""
    path: str
    former: str
    before: bytes | None
    after: bytes | None


@dataclass(frozen=True)
class Violation:
    """Value is None for what no exception can accept."""
    text: str
    path: str
    function: str | None = None
    value: int | None = None


def listed_paths(root: Path, *args: str) -> list[str]:
    return [path for path in git(root, *args).split("\0") if path]


def untracked(root: Path, *paths: str) -> list[str]:
    return listed_paths(root, "ls-files", "--others", "--exclude-standard", "-z", "--", *paths)


def _blob(root: Path, mode: str, name: str) -> bytes | None:
    """A regular file at the reference. A link or a submodule has no content to judge."""
    if not mode.startswith("100"):
        return None
    return subprocess.run(["git", "cat-file", "blob", name], cwd=root, capture_output=True, check=True).stdout


def current(root: Path, path: str) -> bytes | None:
    target = root / path
    if target.is_symlink() or not target.is_file():
        return None
    return target.read_bytes()


def changed_files(root: Path, base: str) -> list[Change]:
    """What differs between the reference and the tree, with a renamed file compared with its former path."""
    fields = iter(git(root, "diff", "--raw", "--no-abbrev", "-M", "-z", base, "--").split("\0"))
    found = []
    for header in fields:
        if not header:
            continue
        mode, _, name, _, status = header.lstrip(":").split()
        former = next(fields)
        path = next(fields) if status.startswith("R") else former
        found.append(Change(path, former, _blob(root, mode, name), current(root, path)))
    found += [Change(path, path, None, current(root, path)) for path in untracked(root)]
    return [change for change in found if change.before is not None or change.after is not None]


def only(changes: list[Change], *suffixes: str) -> list[Change]:
    """The changes of files with these suffixes. A side with another suffix counts as absent."""
    found = [replace(change, before=change.before if change.former.endswith(suffixes) else None,
                     after=change.after if change.path.endswith(suffixes) else None) for change in changes]
    return [change for change in found if change.before is not None or change.after is not None]


def project_files(root: Path) -> list[str]:
    """Tracked and new files of the tree, without the ignored ones and the ones already removed."""
    paths = listed_paths(root, "ls-files", "--cached", "--others", "--exclude-standard", "-z")
    return sorted(path for path in set(paths) if (root / path).is_file() and not (root / path).is_symlink())


def current_sources(root: Path, suffix: str) -> dict[str, bytes]:
    return {path: (root / path).read_bytes() for path in project_files(root) if path.endswith(suffix)}


def reference_files(root: Path, revision: str) -> dict[str, str]:
    """Object by path of every regular file of a commit."""
    found = {}
    for record in listed_paths(root, "ls-tree", "-r", "-z", "--full-tree", revision):
        meta, path = record.split("\t", 1)
        if meta.startswith("100"):
            found[path] = meta.split()[2]
    return found


def reference_sources(root: Path, revision: str, suffix: str) -> dict[str, bytes]:
    """The files of a commit with this suffix, read by one process."""
    files = {path: name for path, name in reference_files(root, revision).items() if path.endswith(suffix)}
    output = subprocess.run(["git", "cat-file", "--batch"], cwd=root, capture_output=True, check=True,
                            input="".join(f"{name}\n" for name in files.values()).encode()).stdout
    found, position = {}, 0
    for path in files:
        start = output.index(b"\n", position) + 1
        size = int(output[position:start].split()[2])
        found[path] = output[start:start + size]
        position = start + size + 1
    return found
