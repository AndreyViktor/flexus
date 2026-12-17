"""Context Builder: the initial package of each role, read from one Git commit, with a manifest (T035).

The mandatory rules stay whole in the prompt and outside the limit. The limit only turns role items into references.
Refused paths are never read: they appear as warnings, like missing files, absent symbols and non UTF-8 content.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path, PurePosixPath
from typing import Sequence

from runner import telemetry
from runner.prompt import linked_sections, section, task_row
from runner.roles import BACKLOG, DEVELOPER, PLANNER, REVIEWER, TEST_FILE, TESTER, TRACKING

# Bytes of UTF-8 content of the role items. Header, manifest, warnings and rules stay outside.
LIMIT = 40000
HEADER = "Contexto inicial do Runner"
RUNTIME, PROJECT, RUNNER = "runtime", "projeto", "Runner"
RULE = "regra obrigatória"
# The longest excerpt of a symbol, in lines.
SYMBOL_LINES = 120
REGULAR = ("100644", "100755")


@dataclass(frozen=True)
class Rule:
    """A mandatory rule already read by the Runner and kept whole in the prompt."""
    origin: str
    path: str
    commit: str
    text: str


@dataclass(frozen=True)
class Item:
    origin: str
    path: str
    reason: str
    content: bytes
    symbol: str | None = None
    lines: tuple[int, int] | None = None


def _git(root: Path, *args: str, accepted: tuple[int, ...] = (0,), literal: bool = True
         ) -> subprocess.CompletedProcess:
    # check-ignore does not accept literal pathspecs, and it receives one plain path.
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0", **({"GIT_LITERAL_PATHSPECS": "1"} if literal else {})}
    result = subprocess.run(["git", *args], cwd=root, env=env, capture_output=True)
    if result.returncode not in accepted:
        raise RuntimeError(f"git {args[0]}: {os.fsdecode(result.stderr).strip()}")
    return result


def refusal(root: Path, path: str) -> str | None:
    """Why a cited path is never read, or None when it may be read from the commit."""
    if not path or os.path.isabs(path) or PurePosixPath(path).is_absolute():
        return "caminho absoluto recusado"
    normal = os.path.normpath(path)
    parts = PurePosixPath(normal).parts
    if normal == ".." or (parts and parts[0] == ".."):
        return "caminho fora do projeto recusado"
    if ".git" in parts:
        return "caminho dentro de .git recusado"
    name = parts[-1] if parts else ""
    if name == ".env" or name.startswith(".env."):
        return "arquivo .env recusado"
    if _git(root, "check-ignore", "-q", "--no-index", "--", normal, accepted=(0, 1), literal=False).returncode == 0:
        return "arquivo ignorado pelo Git recusado"
    return None


def read(root: Path, commit: str, path: str) -> tuple[bytes | None, str | None]:
    """Content of a regular file of the commit, or the warning that replaces it."""
    reason = refusal(root, path)
    if reason:
        return None, reason
    path = os.path.normpath(path)
    entry = _git(root, "ls-tree", "-z", commit, "--", path).stdout.decode("utf-8", "replace").rstrip("\0")
    if not entry:
        return None, "ausente no commit"
    if entry.split(" ", 1)[0] not in REGULAR or entry.split()[1] != "blob":
        return None, "não é arquivo regular, recusado"
    return _git(root, "cat-file", "blob", entry.split()[2]).stdout, None


def excerpt(text: str, symbol: str) -> tuple[int, int] | None:
    """First and last line, from 1, of the excerpt of a symbol located by text."""
    name = symbol.rsplit(".", 1)[-1]
    lines = text.splitlines()
    word = re.compile(rf"(?<![\w$]){re.escape(name)}(?![\w$])")
    declared = re.compile(rf"^\s*(?:[A-Za-z_]+\s+)*{re.escape(name)}(?![\w$])")
    start = next((index for index, line in enumerate(lines) if declared.match(line)),
                 next((index for index, line in enumerate(lines) if word.search(line)), None))
    if start is None:
        return None
    indent = len(lines[start]) - len(lines[start].lstrip())
    end = start + 1
    while end < len(lines) and end - start < SYMBOL_LINES:
        line = lines[end]
        if line.strip() and len(line) - len(line.lstrip()) <= indent:
            break
        end += 1
    while end - 1 > start and not lines[end - 1].strip():
        end -= 1
    return start + 1, end


def _handoff(root: Path, commit: str, stages: Sequence[dict], role: str) -> tuple[str | None, dict | None]:
    """Path and content of the last accepted handoff of a role."""
    accepted = [stage for stage in stages if stage.get("role") == role and stage.get("commit")]
    if not accepted:
        return None, None
    path = accepted[-1]["handoff"]
    content, _ = read(root, commit, path)
    try:
        return path, json.loads(content) if content is not None else None
    except ValueError:
        return path, None


def _diff(root: Path, base: str, commit: str, package: "Package") -> bytes:
    """Diff of the task restricted to the changed paths that may be read; each refused one becomes a warning."""
    names = _git(root, "diff", "--no-renames", "--name-only", "-z", base, commit).stdout
    allowed = []
    for path in sorted({os.fsdecode(name) for name in names.split(b"\0") if name}):
        reason = refusal(root, path)
        if reason:
            package.warn(path, f"{reason}; fora do diff")
        else:
            allowed.append(path)
    if not allowed:
        return b""
    return _git(root, "diff", "--no-renames", "--no-ext-diff", "--no-color", base, commit, "--", *allowed).stdout


class Package:
    def __init__(self, root: Path, commit: str):
        self.root, self.commit = root, commit
        self.items: list[Item] = []
        self.warnings: list[str] = []
        self.seen: set[tuple[str, str | None]] = set()

    def warn(self, path: str, reason: str) -> None:
        self.warnings.append(f"{path}: {reason}")

    def add(self, origin: str, path: str, reason: str, symbols: Sequence[str] = (), content: bytes | None = None
            ) -> None:
        if content is None:
            content, problem = read(self.root, self.commit, path)
            if problem:
                self.warn(path, problem)
                return
            path = os.path.normpath(path)
        for symbol in symbols or (None,):
            if (path, symbol) in self.seen:
                continue
            self.seen.add((path, symbol))
            if symbol is None:
                self.items.append(Item(origin, path, reason, content))
                continue
            try:
                text = content.decode("utf-8")
            except UnicodeDecodeError:
                self.warn(f"{path}#{symbol}", "conteúdo não é UTF-8")
                continue
            span = excerpt(text, symbol)
            if span is None:
                self.warn(f"{path}#{symbol}", "símbolo não encontrado")
                continue
            lines = text.splitlines(keepends=True)[span[0] - 1:span[1]]
            self.items.append(Item(origin, path, reason, "".join(lines).encode("utf-8"), symbol, span))

    def files(self, entries: Sequence[dict], reason: str, only_tests: bool = False) -> None:
        for entry in entries:
            path = entry.get("path", "") if isinstance(entry, dict) else ""
            if only_tests and not TEST_FILE.search(path):
                continue
            self.add(PROJECT, path, reason, [symbol for symbol in entry.get("symbols") or [] if symbol])


def build(root: Path, commit: str, task_id: str, role: str, base: str, stages: Sequence[dict],
          rules: Sequence[Rule], limit: int = LIMIT) -> str:
    """Return the text of the package of a role: header, manifest, warnings and the included items."""
    root = Path(root)
    package = Package(root, commit)
    if role == PLANNER:
        backlog, problem = read(root, commit, BACKLOG)
        rows = backlog.decode("utf-8", "replace").splitlines() if backlog is not None else []
        row = task_row("\n".join(rows), task_id)
        if row is None:
            package.warn(BACKLOG, problem or "linha da tarefa inexistente")
        else:
            number = rows.index(row) + 1
            package.seen.add((BACKLOG, None))
            package.items.append(Item(PROJECT, BACKLOG, "linha da tarefa", f"{row}\n".encode("utf-8"),
                                      lines=(number, number)))
            # Each ADR link is relative to the file that holds it: docs/ for the row, the spec directory for a section.
            texts = [("docs", row)]
            for path, anchor in linked_sections(row):
                if (path, anchor) in package.seen:
                    continue
                package.seen.add((path, anchor))
                spec, problem = read(root, commit, path)
                whole = spec.decode("utf-8", "replace").splitlines() if spec is not None else []
                lines = section("\n".join(whole), anchor) if spec is not None else None
                if lines is None:
                    package.warn(f"{path}#{anchor}", problem or "seção inexistente")
                    continue
                texts.append((os.path.dirname(path), "\n".join(lines)))
                # section returns the first heading with the anchor, so the first equal slice is its position.
                start = next(index for index in range(len(whole)) if whole[index:index + len(lines)] == lines) + 1
                # The section is already the excerpt: the anchor names it, it is not searched as a symbol.
                package.items.append(Item(PROJECT, path, "seção da especificação",
                                          "".join(f"{line}\n" for line in lines).encode("utf-8"), anchor,
                                          (start, start + len(lines) - 1)))
            for folder, text in texts:
                for target in re.findall(r"\]\(([^)#\s:]*adr/[^)#\s:]+\.md)(?:#[^)\s]*)?\)", text):
                    package.add(PROJECT, target if os.path.isabs(target) else os.path.join(folder, target),
                                "ADR citado")
        package.add(PROJECT, TRACKING[1], "handoff do projeto")
    elif role in (TESTER, DEVELOPER):
        path, plan = _handoff(root, commit, stages, PLANNER)
        if path is None:
            package.warn("plano", "sem etapa aceita do planner")
        else:
            package.add(PROJECT, path, "handoff do plano aceito")
        tested = None
        if role == DEVELOPER:
            tested_path, tested = _handoff(root, commit, stages, TESTER)
            if tested_path is None:
                package.warn("teste", "sem etapa aceita do tester")
            else:
                package.add(PROJECT, tested_path, "handoff do tester com o RED")
        if plan is not None and not plan.get("files"):
            package.warn(path, "plano sem arquivos")
        package.files((plan or {}).get("files") or [], "arquivo do plano", only_tests=role == TESTER)
        if tested:
            package.files([*(tested.get("tests") or []), *(tested.get("fixtures") or [])], "teste ou fixture do tester")
    elif role == REVIEWER:
        diff = _diff(root, base, commit, package)
        package.add(RUNNER, f"git diff {base}..{commit}", "diferença da tarefa", content=diff)
        package.add(PROJECT, f"docs/evidence/{task_id}.md", "evidência da tarefa")
    return render(package, commit, rules, limit)


def render(package: Package, commit: str, rules: Sequence[Rule], limit: int) -> str:
    manifest = [f"- {rule.origin} · {rule.path} · {rule.commit} · sha256 "
                f"{hashlib.sha256(rule.text.encode('utf-8')).hexdigest()} · {len(rule.text.encode('utf-8'))} bytes · "
                f"{RULE}" for rule in rules]
    bodies = []
    remaining = limit
    for item in package.items:
        name = f"{item.path}#{item.symbol}" if item.symbol else item.path
        text = item.content.decode("utf-8", "replace")
        span = item.lines or (1, max(1, len(text.splitlines())))
        size = len(item.content)
        line = (f"- {item.origin} · {name} · {commit} · sha256 {hashlib.sha256(item.content).hexdigest()} · "
                f"{size} bytes · {item.reason}")
        try:
            item.content.decode("utf-8")
        except UnicodeDecodeError:
            package.warn(name, "conteúdo não é UTF-8; só referência")
            manifest.append(f"{line} · referência")
            continue
        if size <= remaining:
            remaining -= size
            manifest.append(line)
            bodies += [f"### {name} (linhas {span[0]}-{span[1]})", telemetry.mask(text).rstrip("\n")]
        else:
            manifest.append(f"{line} · referência")
            package.warn(name, f"referência: linhas {span[0]}-{span[1]}, {size} bytes acima do limite restante "
                               f"de {remaining} bytes")
    lines = [f"## {HEADER}",
             f"Commit: {commit}. O repositório continua disponível para ler o que faltar.",
             "### Manifesto", *manifest, "### Avisos", *([f"- {warning}" for warning in package.warnings] or ["- nenhum"]),
             *bodies]
    return "\n".join(lines) + "\n"
