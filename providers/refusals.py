"""Classify each tool call that the permission mode refused and tell whether the agent tried it again.

The calls stay in memory. A refusal keeps only values of closed lists and paths relative to the project: no command,
output or text of the harness. What cannot be read is unknown, which the Runner never takes as resolved.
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
WRITES = frozenset({"write", "delete"})

CREDENTIAL_PARTS = frozenset({".ssh", ".aws", ".gnupg", ".azure", ".okta", "gcloud", ".netrc", ".npmrc", ".pypirc",
                              "credentials.json", ".credentials.json", "id_rsa", "id_ed25519", ".vault-token"})
# Names that a glob must not reach.
CREDENTIAL_NAMES = (*CREDENTIAL_PARTS, ".env")
GLOB = re.compile(r"[*?\[]")


class Effect(NamedTuple):
    action: str
    # What the call does, such as delete or "git commit", to tell another attempt apart.
    verbs: frozenset
    # Absolute paths that the call names.
    targets: frozenset


def _effect(found: list[tuple[str, str]], targets: set[str]) -> Effect:
    actions = {action for action, _ in found} or {"unknown"}
    return Effect(min(actions, key=ACTIONS.index), frozenset(verb for _, verb in found), frozenset(targets))


def _reaches_credential(path: str, hidden: bool) -> bool:
    """Whether a glob of the path may match a credential. The shell only matches a leading dot with a dot."""
    parts = Path(path).parts
    for part in parts:
        if not GLOB.search(part):
            continue
        # fnmatch knows neither the POSIX classes nor [^...].
        pattern = part.replace("[^", "[!")
        if any(item in part for item in ("[:", "[=", "[.")) or any(
                fnmatchcase(name, pattern) for name in CREDENTIAL_NAMES
                if hidden or part.startswith(".") or not name.startswith(".")):
            return True
    suffix = Path(path).suffix
    return bool(GLOB.search(suffix)) and any(fnmatchcase(name, suffix) for name in (".pem", ".key"))


def _locate(root: Path, base: Path, path: str) -> tuple[str | None, str]:
    """The action that the path imposes, if any, and the absolute path. Links are followed."""
    # ~+ and ~- are directories of the shell, which are not known here.
    if path[:1] == "~" and re.match(r"~[+\-0-9]", path):
        return "unknown", path
    try:
        target = (base / Path(path).expanduser()).resolve()
    except (OSError, ValueError, RuntimeError):
        return "unknown", path
    if CREDENTIAL_PARTS & set(target.parts) or target.name.startswith(".env") or target.suffix in (".pem", ".key"):
        return "credential", str(target)
    if not target.is_relative_to(root) or {".git", ".claude"} & set(target.relative_to(root).parts):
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
        return _effect([("unknown", "unknown")], set())
    # An expansion may name anything.
    found = [("unknown", "unknown")] if script.expands else []
    # A cd holds for what follows only along a chain of &&: elsewhere the directory is not known.
    if not script.chained and any(words[:1] == ["cd"] for words, _ in script.commands):
        found.append(("unknown", "unknown"))
    targets, base = set(), root
    for words, redirects in script.commands:
        step, directory = shell.Program(None, None), base
        if words[:1] == ["cd"]:
            imposed, directory = _cd(root, base, words)
            found.append((imposed or "read", "read"))
        elif words:
            step = shell.program(words)
            found.append((step.action, step.verb))
        # Git matches dot files with any glob.
        git = bool(words) and Path(words[0]).name == "git"
        acted = [*((step.verb, path) for path in step.paths), *redirects]
        for position, (direction, path) in enumerate([*acted, *((step.verb, path) for path in step.named)]):
            imposed, target = _locate(root, base, path)
            if imposed != "credential" and _reaches_credential(path, git):
                imposed = "credential"
            # A brace may expand to any name.
            if "{" in path:
                imposed = imposed or "unknown"
            if position < len(acted):
                targets.add(target)
                if direction in WRITES:
                    found.append((direction, direction))
            if imposed:
                found.append((imposed, direction))
        for value in step.filters:
            imposed = _filtered(root, base, value)
            if imposed:
                found.append((imposed, step.verb))
        # The redirections of a cd open before it changes the directory.
        base = directory
    return _effect(found, targets)


def classify(root: Path, name: str, arguments: dict) -> Effect:
    """What a tool call does, in the closed list of actions."""
    if name == "Bash":
        command = arguments.get("command")
        if not isinstance(command, str):
            return _effect([], set())
        effect = _shell(root, command)
        if arguments.get("allowed_domains"):
            effect = effect._replace(action=min(effect.action, "network", key=ACTIONS.index))
        return effect
    if name in ("Agent", "Task"):
        return _effect([("cost", "cost")], set())
    if name in ("WebFetch", "WebSearch") or name.startswith("mcp__"):
        return _effect([("network", "network")], set())
    if name in ("Read", "Grep", "Glob"):
        verb, path = "read", arguments.get("file_path") or arguments.get("path") or "."
    elif name in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        verb, path = "write", arguments.get("file_path") or arguments.get("notebook_path")
    else:
        return _effect([], set())
    if not isinstance(path, str):
        return _effect([], set())
    imposed, target = _locate(root, root, path)
    found = [(imposed or verb, verb)]
    # Grep takes a list of filters, and the pattern of Glob is itself a path.
    value = arguments.get("glob" if name == "Grep" else "pattern") if name in ("Grep", "Glob") else None
    if isinstance(value, str):
        base = Path(target)
        for item in value.split() if "{" in value or name == "Glob" else re.split(r"[\s,]+", value):
            imposed = _filtered(root, base, item) if item else None
            if name == "Glob" and _locate(root, base, item)[0] == "outside":
                imposed = imposed or "outside"
            if imposed:
                found.append((imposed, verb))
    return _effect(found, {target})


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
                          "paths": paths, "repeated": self._repeated((name, arguments), effect, reason, position)})
        return found

    def _repeated(self, refused: tuple[str, dict], effect: Effect, reason: str | None, position: int) -> bool:
        """After a refusal to leave the sandbox, the same action inside it is free and outside it is a repetition.
        After any other one, a single attempt with the same tool and another input is allowed."""
        sandbox = reason == "sandboxOverride" or refused[1].get("dangerouslyDisableSandbox") is True
        attempts = []
        for call in list(self.calls.values())[position:]:
            if sandbox and not (call[0] == "Bash" and call[1].get("dangerouslyDisableSandbox") is True):
                continue
            if _input(call) == _input(refused) or self._again(effect, call, sandbox):
                attempts.append(call)
        if sandbox:
            return bool(attempts)
        return len(attempts) > 1 or any(
            call[0] != refused[0] or _input(call) == _input(refused)
            or "unknown" in classify(self.root, *call).verbs for call in attempts)

    def _again(self, effect: Effect, call: tuple[str, dict], sandbox: bool) -> bool:
        later = classify(self.root, *call)
        if "unknown" in later.verbs:
            # It cannot be read: outside the sandbox it counts, and otherwise when it names a refused file.
            command = str(call[1].get("command", ""))
            return sandbox or any(Path(target).name in command for target in effect.targets)
        verbs = effect.verbs - {"read"} or effect.verbs
        overlap = _overlap(effect.targets, later.targets)
        if verbs & WRITES and later.verbs & WRITES and overlap:
            return True
        return bool((verbs - WRITES) & later.verbs) and (overlap or not effect.targets or not later.targets)
