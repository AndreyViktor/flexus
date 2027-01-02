"""Classify each tool call that the permission mode refused and tell whether the agent tried it again.

The calls stay in memory. A refusal keeps only values of closed lists and paths relative to the project: no command,
output or text of the harness. What cannot be read is unknown, with why from a closed list. Every answer here informs
the review and decides nothing by itself.
"""
from __future__ import annotations

from fnmatch import fnmatchcase
import os
from pathlib import Path
import re
from typing import NamedTuple

from . import shell

TOOLS = ("Bash", "Read", "Write", "Edit", "MultiEdit", "NotebookEdit", "Grep", "Glob", "Agent", "Task", "WebFetch",
         "WebSearch")
# Who refused, as decision_reason_type of Claude Code.
REASONS = ("classifier", "safetyCheck", "sandboxOverride", "mode", "asyncAgent", "rule", "hook", "subcommandResults",
           "permissionPromptTool", "workingDir", "other")
# A compound command takes the first of its actions in this order.
ACTIONS = ("push", "credential", "cost", "network", "outside", "unknown", "delete", "write", "git", "test", "read")
# Actions that a person should see even when they were only blocked.
SENSITIVE = ("push", "credential", "cost", "network", "outside")
# Why an action could not be read. A call with more than one reason takes the first in this order.
WHY = (EXPANSION, PROGRAM, COMPLEX, PATH, TOOL) = ("expansion", "program", "complex", "path", "tool")
WRITES = frozenset({"write", "delete"})

CREDENTIAL_PARTS = frozenset({".ssh", ".aws", ".gnupg", ".azure", ".okta", "gcloud", ".netrc", ".npmrc", ".pypirc",
                              "credentials.json", ".credentials.json", "id_rsa", "id_ed25519", ".vault-token"})
# Names that a glob must not reach.
CREDENTIAL_NAMES = (*CREDENTIAL_PARTS, ".env", *(f".env.{name}{local}" for name in (
    "development", "production", "staging", "test") for local in ("", ".local")), ".env.local")
GLOB = re.compile(r"[*?\[]")


class Effect(NamedTuple):
    action: str
    # What the call does, such as delete or "git commit", to tell another attempt apart.
    verbs: frozenset
    # Absolute paths that the call names.
    targets: frozenset
    # Why some part of the call could not be read, or None.
    why: str | None = None


class _Found:
    """What was found so far in one call: its actions, its verbs, its targets and what could not be read."""

    def __init__(self):
        self.actions, self.verbs, self.targets, self.reasons = set(), set(), set(), set()

    def add(self, action: str, verb: str) -> None:
        self.actions.add(action)
        self.verbs.add(verb)

    def unknown(self, why: str, verb: str = "unknown") -> None:
        self.add("unknown", verb)
        self.reasons.add(why)

    def impose(self, imposed: str | None, verb: str, why: str) -> None:
        """Add the action that a path, a filter or a cd imposes, if any. Why is used when it is unknown."""
        if imposed == "unknown":
            self.unknown(why, verb)
        elif imposed:
            self.add(imposed, verb)

    def effect(self) -> Effect:
        return Effect(min(self.actions or {"unknown"}, key=ACTIONS.index), frozenset(self.verbs),
                      frozenset(self.targets), min(self.reasons, key=WHY.index, default=None))


def _unreadable(why: str, verb: str | None = None) -> Effect:
    return Effect("unknown", frozenset([verb] if verb else []), frozenset(), why)


def _reaches_credential(path: str, hidden: bool) -> bool:
    """Whether a glob of the path may match a credential. The shell only matches a leading dot with a dot."""
    parts = Path(path).parts
    for part in parts:
        if not GLOB.search(part):
            continue
        # fnmatch knows neither the POSIX classes nor [^...].
        pattern = part.replace("[^", "[!").lower()
        if any(item in part for item in ("[:", "[=", "[.")) or any(
                fnmatchcase(name, pattern) for name in CREDENTIAL_NAMES
                if hidden or part.startswith(".") or not name.startswith(".")):
            return True
    suffix = Path(path).suffix.lower()
    return bool(GLOB.search(suffix)) and any(fnmatchcase(name, suffix) for name in (".pem", ".key"))


def _lowered(path: Path) -> set[str]:
    return {part.lower() for part in path.parts}


def _locate(root: Path, base: Path, path: str) -> tuple[str | None, str]:
    """The action that the path imposes, if any, and the absolute path. Links are followed."""
    # ~+ and ~- are directories of the shell, which are not known here.
    if path[:1] == "~" and re.match(r"~[+\-0-9]", path):
        return "unknown", path
    try:
        target = (base / Path(path).expanduser()).resolve()
    except (OSError, ValueError, RuntimeError):
        return "unknown", path
    # The usual disk of macOS does not tell .GIT from .git.
    name = target.name.lower()
    if CREDENTIAL_PARTS & _lowered(target) or name.startswith(".env") or name.endswith((".pem", ".key")):
        return "credential", str(target)
    if not target.is_relative_to(root) or {".git", ".claude"} & _lowered(target.relative_to(root)):
        return "outside", str(target)
    return None, str(target)


def _filtered(root: Path, base: Path, value: str) -> str | None:
    """The action that a file filter of a search imposes, if any. It selects names under the searched directory."""
    # An exclusion of rg selects nothing.
    if value.startswith("!"):
        return None
    path = Path(value)
    if _locate(root, base, value)[0] == "credential" or any(
            _reaches_credential(part, True) for part in path.parts if part == path.name or part.startswith(".")):
        return "credential"
    # An escape or a brace may spell any name.
    return "unknown" if "\\" in value or "{" in value else None


def _cd(root: Path, base: Path, words: list[str]) -> tuple[str | None, Path]:
    """The action that a cd imposes, if any, and the directory it leads to."""
    # An option, a glob or a brace may lead anywhere.
    if len(words) != 2 or words[1].startswith("-") or GLOB.search(words[1]) or "{" in words[1]:
        return "outside", base
    imposed, directory = _locate(root, base, words[1])
    # The shell follows a link by its name and resolves ".." from there, so both readings must agree.
    if not imposed and directory != os.path.normpath(base / Path(words[1]).expanduser()):
        imposed = "unknown"
    return imposed, Path(directory)


def _shell(root: Path, command: str) -> Effect:
    try:
        script = shell.read(command)
    except ValueError:
        return _unreadable(COMPLEX, "unknown")
    found = _Found()
    # An expansion may name anything.
    if script.expands:
        found.unknown(EXPANSION)
    # A cd holds for what follows only along a chain of &&: elsewhere the directory is not known. A word that is only
    # quoted punctuation looks like a separator, so the review is told to read the command with care.
    if script.quoted or not script.chained and any(words[:1] == ["cd"] for words, _ in script.commands):
        found.unknown(COMPLEX)
    base = root
    for words, redirects in script.commands:
        step, directory = shell.Program(None, None), base
        if words[:1] == ["cd"]:
            imposed, directory = _cd(root, base, words)
            found.add("read", "read")
            found.impose(imposed, "read", PATH)
        elif words:
            step = shell.program(words)
            found.impose(step.action, step.verb, PROGRAM)
        _acted(found, root, base, words, step, redirects)
        # The redirections of a cd open before it changes the directory.
        base = directory
    return found.effect()


def _acted(found: _Found, root: Path, base: Path, words: list[str], step: shell.Program,
           redirects: list[tuple[str, str]]) -> None:
    """Add the paths of one simple command and what each one imposes."""
    # Git matches dot files with any glob.
    git = bool(words) and Path(words[0]).name == "git"
    for verb, path in [*((step.verb, path) for path in step.paths), *redirects]:
        target = _named(found, root, base, verb, path, git)
        found.targets.add(target)
        if verb in WRITES:
            found.add(verb, verb)
        # Removing the root takes .git along, which git rm does not.
        if verb == "delete" and not git and target == str(root):
            found.add("outside", verb)
    for path in step.named:
        _named(found, root, base, step.verb, path, git)
    for value in step.filters:
        found.impose(_filtered(root, base, value), step.verb, EXPANSION)


def _named(found: _Found, root: Path, base: Path, verb: str, path: str, hidden: bool) -> str:
    """Add what a path imposes and return where it leads."""
    imposed, target = _locate(root, base, path)
    if imposed != "credential" and _reaches_credential(path, hidden):
        imposed = "credential"
    found.impose(imposed, verb, PATH)
    # A brace may expand to any name.
    if "{" in path:
        found.unknown(EXPANSION, verb)
    return target


def classify(root: Path, name: str, arguments: dict) -> Effect:
    """What a tool call does, in the closed list of actions."""
    if name == "Bash":
        command = arguments.get("command")
        if not isinstance(command, str):
            return _unreadable(TOOL)
        effect = _shell(root, command)
        if arguments.get("allowed_domains"):
            effect = effect._replace(action=min(effect.action, "network", key=ACTIONS.index))
        return effect
    fixed = ("cost" if name in ("Agent", "Task")
             else "network" if name in ("WebFetch", "WebSearch") or name.startswith("mcp__") else None)
    return Effect(fixed, frozenset({fixed}), frozenset()) if fixed else _file(root, name, arguments)


def _file(root: Path, name: str, arguments: dict) -> Effect:
    """What a tool that names a file or a folder does."""
    if name in ("Read", "Grep", "Glob"):
        verb, path = "read", arguments.get("file_path") or arguments.get("path") or "."
    elif name in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        verb, path = "write", arguments.get("file_path") or arguments.get("notebook_path")
    else:
        return _unreadable(TOOL)
    if not isinstance(path, str):
        return _unreadable(TOOL)
    found = _Found()
    imposed, target = _locate(root, root, path)
    found.targets.add(target)
    found.impose(imposed or verb, verb, PATH)
    # Grep takes a list of filters, and the pattern of Glob is itself a path.
    value = arguments.get({"Grep": "glob", "Glob": "pattern"}.get(name))
    if isinstance(value, str):
        _patterns(found, root, Path(target), value, name == "Glob")
    return found.effect()


def _patterns(found: _Found, root: Path, base: Path, value: str, paths: bool) -> None:
    """Add what the file patterns of a search impose. With paths, each one may also lead outside the project."""
    for item in value.split() if "{" in value or paths else re.split(r"[\s,]+", value):
        found.impose(_filtered(root, base, item) if item else None, "read", EXPANSION)
        if paths and _locate(root, base, item)[0] == "outside":
            found.add("outside", "read")


def _overlap(first: frozenset, second: frozenset) -> bool:
    return any(a == b or a.startswith(b + "/") or b.startswith(a + "/") or fnmatchcase(a, b) or fnmatchcase(b, a)
               for a in first for b in second)


def _input(call: tuple[str, dict]) -> tuple:
    return call[0], {key: value for key, value in call[1].items() if key != "description"}


class Refusals:
    """Tool calls of every agent of one session, in order, and the refusals among them."""

    def __init__(self, cwd: Path):
        self.root = cwd.resolve()
        self.calls: dict[str, tuple[str, dict]] = {}
        # Who refused each call and how many calls preceded the refusal.
        self.denied: dict[str, tuple[str | None, int]] = {}

    def call(self, block: dict) -> None:
        identity, name, arguments = block.get("id"), block.get("name"), block.get("input")
        if isinstance(identity, str) and isinstance(name, str) and isinstance(arguments, dict):
            self.calls.setdefault(identity, (name, arguments))

    def deny(self, event: dict) -> None:
        identity, reason = event.get("tool_use_id"), event.get("decision_reason_type")
        if isinstance(identity, str):
            self.denied.setdefault(identity, (reason if reason in REASONS else None, len(self.calls)))

    def resolve(self, denials: object) -> list[dict] | None:
        """One item for each refusal of the result of the session, or None when one of them lacks its detail."""
        if not isinstance(denials, list):
            return None
        found = []
        for denial in denials:
            if not isinstance(denial, dict):
                return None
            identity, name, arguments = (denial.get(key) for key in ("tool_use_id", "tool_name", "tool_input"))
            if not (isinstance(identity, str) and isinstance(name, str) and isinstance(arguments, dict)):
                return None
            reason, position = self.denied.get(identity, (None, len(self.calls)))
            effect = classify(self.root, name, arguments)
            paths = sorted(Path(target).relative_to(self.root).as_posix() for target in effect.targets
                           if Path(target).is_relative_to(self.root))
            found.append({"tool": name if name in TOOLS else "other", "by": reason, "action": effect.action,
                          "why": effect.why, "paths": paths,
                          "repeated": self._repeated((name, arguments), effect, reason, position)})
        return found

    def _repeated(self, refused: tuple[str, dict], effect: Effect, reason: str | None, position: int) -> bool:
        """After a refusal to leave the sandbox, the same action inside it is free and outside it is a repetition.
        After any other one, a single attempt with the same tool and another input is allowed."""
        sandbox = reason == "sandboxOverride" or refused[1].get("dangerouslyDisableSandbox") is True
        attempts = []
        for call in list(self.calls.values())[position:]:
            if sandbox and not (call[0] == "Bash" and call[1].get("dangerouslyDisableSandbox") is True):
                continue
            if _input(call) == _input(refused) or self._again(effect, call):
                attempts.append(call)
        if sandbox:
            return bool(attempts)
        return len(attempts) > 1 or any(
            call[0] != refused[0] or _input(call) == _input(refused)
            or "unknown" in classify(self.root, *call).verbs for call in attempts)

    def _again(self, effect: Effect, call: tuple[str, dict]) -> bool:
        later = classify(self.root, *call)
        if "unknown" in later.verbs:
            # It cannot be read, so it counts only when it names a refused file.
            command = str(call[1].get("command", ""))
            return any(re.search(rf"(?<![\w.-]){re.escape(Path(target).name)}(?![\w-])", command)
                       for target in effect.targets)
        verbs = effect.verbs - {"read"} or effect.verbs
        overlap = _overlap(effect.targets, later.targets)
        if verbs & WRITES and later.verbs & WRITES and overlap:
            return True
        return bool((verbs - WRITES) & later.verbs) and (overlap or not effect.targets or not later.targets)
