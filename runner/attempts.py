"""Preserve the index and local files of a stopped execution before restoring HEAD."""
from __future__ import annotations

from datetime import datetime, timezone
import os
import re
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile

from runner.state import Execution

PREFIX = "refs/flexus/attempts"


def git(root: Path, *args: str, index: Path | None = None, data: bytes | None = None) -> bytes:
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_LITERAL_PATHSPECS": "1"}
    if index is not None:
        env["GIT_INDEX_FILE"] = str(index)
    result = subprocess.run(["git", *args], cwd=root, env=env, input=data, capture_output=True)
    if result.returncode:
        raise RuntimeError(f"git {args[0]}: {os.fsdecode(result.stderr).strip()}")
    return result.stdout


def object_id(content: bytes) -> str:
    return content.decode("ascii").strip()


def paths(content: bytes) -> set[bytes]:
    return set(content.split(b"\0")) - {b""}


def local_paths(root: Path) -> tuple[set[bytes], set[bytes]]:
    tracked = paths(git(root, "diff", "HEAD", "--name-only", "--no-renames", "--ignore-submodules=none", "-z"))
    staged = paths(git(root, "diff", "--cached", "HEAD", "--name-only", "--no-renames", "-z"))
    new = paths(git(root, "ls-files", "--others", "--exclude-standard", "-z"))
    return tracked | staged, new


def fingerprint(root: Path, changed: set[bytes]) -> dict[bytes, tuple | None]:
    result = {}
    for name in changed:
        try:
            path = Path(os.fsdecode(name))
            if any((root / parent).is_symlink() for parent in path.parents):
                raise NotADirectoryError
            info = (root / path).lstat()
        except (FileNotFoundError, NotADirectoryError):
            result[name] = None
        else:
            if not (stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode) or stat.S_ISDIR(info.st_mode)):
                raise RuntimeError(f"Retomada recusada: tipo de arquivo não preservável em {os.fsdecode(name)!r}.")
            result[name] = (info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_ino, info.st_dev)
    return result


def index_path(root: Path) -> Path:
    return Path(os.fsdecode(git(root, "rev-parse", "--path-format=absolute", "--git-path", "index")).rstrip("\n"))


def trees(root: Path, temporary: Path, head: str, changed: set[bytes],
          details: dict[bytes, tuple | None]) -> tuple[str, str]:
    index = temporary / "index"
    original = index_path(root)
    if original.exists():
        shutil.copyfile(original, index)
    else:
        git(root, "read-tree", head, index=index)
    staged = object_id(git(root, "write-tree", index=index))

    # Build the worktree tree with the bytes on disk, including symlink targets and executable bits.
    git(root, "read-tree", head, index=index)
    for tree in (head, staged):
        for entry in paths(git(root, "ls-tree", "-r", "-z", tree)):
            metadata, name = entry.split(b"\t", 1)
            if metadata.startswith(b"160000 ") and any(
                    path == name or path.startswith(name + b"/") for path in changed):
                raise RuntimeError(f"Retomada recusada: submódulo alterado em {os.fsdecode(name)!r}.")
    removed = b"".join(b"0 " + b"0" * len(head) + b"\t" + name + b"\0" for name in sorted(changed))
    git(root, "update-index", "-z", "--index-info", index=index, data=removed)
    added = []
    for name, info in sorted(details.items()):
        path = root / os.fsdecode(name)
        if info is None or stat.S_ISDIR(info[0]):
            if name.endswith(b"/"):
                raise RuntimeError(f"Retomada recusada: repositório Git aninhado em {os.fsdecode(name)!r}.")
            continue
        mode = b"120000" if stat.S_ISLNK(info[0]) else (b"100755" if info[0] & stat.S_IXUSR else b"100644")
        content = os.fsencode(os.readlink(path)) if mode == b"120000" else path.read_bytes()
        blob = git(root, "hash-object", "-w", "--stdin", data=content).strip()
        added.append(mode + b" " + blob + b"\t" + name + b"\0")
    git(root, "update-index", "-z", "--index-info", index=index, data=b"".join(added))
    return object_id(git(root, "write-tree", index=index)), staged


def preserve(root: Path, head: str, document: dict, execution: Execution, *,
             confirmed: bool, dry_run: bool) -> None:
    tracked, new = local_paths(root)
    changed = tracked | new
    record = document["task"]
    previous = record.get("snapshot")
    base = f"{PREFIX}/{record['id']}-{record['attempt']}"
    if previous:
        if (not re.fullmatch(re.escape(base) + r"(?:-[0-9]+)?", previous["ref"])
                or object_id(git(root, "rev-parse", "--verify", f"{previous['ref']}^{{commit}}")) != previous["commit"]):
            raise RuntimeError("Retomada recusada: a ref de trabalho parcial diverge do registro.")
    if not changed:
        return
    detail = fingerprint(root, changed)
    stopped = datetime.strptime(document["updated_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    stopped_ns = int(stopped.timestamp()) * 1_000_000_000
    uncertain = document["state"] not in ("interrupted", "stopped") or any(
        info is None or stat.S_ISDIR(info[0]) or max(info[2:4]) >= stopped_ns
        for info in detail.values())
    if git(root, "diff", "--cached", "--name-only", "-z", head):
        uncertain |= index_path(root).stat().st_mtime_ns >= stopped_ns
    names = ", ".join(repr(os.fsdecode(name)) for name in sorted(changed))
    if dry_run:
        print(f"Alterações locais a preservar: {names}. Confirmação exigida: {'sim' if uncertain else 'não'}.")
        return
    if uncertain and not confirmed:
        raise RuntimeError(f"Retomada recusada: alterações locais posteriores à parada ou sem horário comprovado: "
                           f"{names}. Confira os caminhos e repita com --confirm-partial.")
    ignored = paths(git(root, "ls-files", "--others", "--ignored", "--exclude-standard", "-z"))
    original_paths = paths(git(root, "ls-tree", "-r", "--name-only", "-z", head))
    for name in ignored:
        name = name.rstrip(b"/")
        if any(path == name or path.startswith(name + b"/") or name.startswith(path + b"/")
               for path in original_paths & tracked):
            raise RuntimeError(f"Retomada recusada: restaurar HEAD afetaria o arquivo ignorado {os.fsdecode(name)!r}.")

    with tempfile.TemporaryDirectory(prefix="flexus-index-") as directory:
        temporary = Path(directory)
        worktree, staged = trees(root, temporary, head, changed, detail)
        head_tree = object_id(git(root, "rev-parse", f"{head}^{{tree}}"))
        previous_parents = (git(root, "rev-list", "--parents", "-n", "1", previous["commit"]).split()[1:]
                            if previous else [])
        previous_index = (object_id(git(root, "rev-parse", f"{previous['ref']}^2^{{tree}}"))
                          if len(previous_parents) == 2 else head_tree)
        if (previous and previous_parents[:1] == [head.encode()] and previous_index == staged
                and object_id(git(root, "rev-parse", f"{previous['ref']}^{{tree}}")) == worktree):
            ref, commit = previous["ref"], previous["commit"]
        else:
            parents = ["-p", head]
            if staged != head_tree:
                index_commit = object_id(git(root, "-c", "commit.gpgSign=false", "commit-tree", staged,
                                             "-p", head, "-m", "Índice da tentativa interrompida"))
                parents += ["-p", index_commit]
            commit = object_id(git(root, "-c", "commit.gpgSign=false", "commit-tree", worktree, *parents,
                                   "-m", "Trabalho parcial da tentativa interrompida"))
            ref = base
            suffix = 1
            existing = set(git(root, "for-each-ref", "--format=%(refname)", PREFIX).decode().splitlines())
            while ref in existing:
                suffix += 1
                ref = f"{base}-{suffix}"
            git(root, "update-ref", ref, commit, "0" * len(commit))
        if (object_id(git(root, "rev-parse", "--verify", f"{ref}^{{tree}}")) != worktree
                or object_id(git(root, "rev-parse", "--verify", ref)) != commit
                or (staged != head_tree and object_id(git(root, "rev-parse", f"{ref}^2^{{tree}}")) != staged)):
            raise RuntimeError(f"Retomada recusada: conteúdo divergente em {ref}.")
        if record["stage"] not in ("done", "human_wait"):
            role = record["stage"]
            if role == "verification":
                role = record["roles"][-1]["role"]
            execution.remember(document, ref=ref, commit=commit, role=role)
        if (object_id(git(root, "rev-parse", "HEAD")) != head or local_paths(root) != (tracked, new)
                or fingerprint(root, changed) != detail
                or trees(root, temporary, head, changed, detail) != (worktree, staged)
                or fingerprint(root, changed) != detail):
            raise RuntimeError(f"Retomada recusada: as alterações locais mudaram durante a preservação em {ref}.")

    print(f"Trabalho parcial preservado em {ref}.", flush=True)
    for name in sorted(new):
        (root / os.fsdecode(name)).unlink()
    if tracked:
        git(root, "restore", f"--source={head}", "--staged", "--worktree",
            "--pathspec-from-file=-", "--pathspec-file-nul", data=b"\0".join(sorted(tracked)) + b"\0")
    if any(local_paths(root)):
        raise RuntimeError(f"Retomada recusada: restaram alterações locais após preservar {ref}.")
