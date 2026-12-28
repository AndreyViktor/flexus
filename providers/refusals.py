"""Classify each tool call that the permission mode refused and tell whether the agent tried it again.

The calls stay in memory. A refusal keeps only values of closed lists and paths relative to the project: no command,
output or text of the harness. What cannot be read is unknown, which the Runner never takes as resolved.
"""
from __future__ import annotations

from fnmatch import fnmatchcase
from pathlib import Path
import re
import shlex
from typing import NamedTuple

TOOLS = ("Bash", "Read", "Write", "Edit", "MultiEdit", "NotebookEdit", "Grep", "Glob", "Agent", "Task", "WebFetch",
         "WebSearch")
# Who refused, as decision_reason_type of Claude Code.
REASONS = ("classifier", "safetyCheck", "sandboxOverride", "mode", "asyncAgent", "rule", "hook", "subcommandResults",
           "permissionPromptTool", "workingDir", "other")
# A compound command takes the first of its actions in this order.
ACTIONS = ("push", "credential", "cost", "network", "outside", "unknown", "delete", "write", "git", "test", "read")
WRITES = frozenset({"write", "delete"})

PUNCTUATION = "();<>|&\n"
ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\+?=")
QUOTED_HEREDOC = re.compile(r"<<(-?)[ \t]*(['\"])([A-Za-z_]\w*)\2")
READERS = frozenset({"cat", "head", "tail", "nl", "wc", "ls", "grep", "rg", "echo", "printf", "pwd", "true"})
WRITERS = frozenset({"mkdir", "touch", "cp", "mv"})
GIT_LOCAL = frozenset({"add", "commit", "status", "diff", "log", "show", "ls-files", "rev-parse", "grep", "rm", "mv",
                       "restore"})
GIT_REMOTE = frozenset({"fetch", "pull", "clone", "ls-remote", "remote", "submodule"})
# Options that make a reader or git write a file or run another program.
UNSAFE_OPTIONS = ("--output", "--pre", "-O", "--open-files-in-pager", "--ext-diff")
NETWORK = frozenset({"gh", "curl", "wget", "nc", "rsync", "pip", "pip3", "npm", "npx", "yarn", "pnpm", "brew", "apt",
                     "apt-get"})
CREDENTIAL_PROGRAMS = frozenset({"ssh", "scp", "sftp", "ssh-add", "ssh-keygen", "security", "gpg"})
AGENTS = frozenset({"claude", "codex"})
CREDENTIAL_PARTS = frozenset({".ssh", ".aws", ".gnupg", ".azure", ".okta", "gcloud", ".netrc", ".npmrc", ".pypirc",
                              "credentials.json", ".credentials.json", "id_rsa", "id_ed25519", ".vault-token"})


class Effect(NamedTuple):
    action: str
    # What the call does, such as delete or "git commit", to tell another attempt apart.
    verbs: frozenset
    # Absolute paths that the call names.
    targets: frozenset


def _effect(found: list[tuple[str, str]], targets: set[str]) -> Effect:
    actions = {action for action, _ in found} or {"unknown"}
    return Effect(min(actions, key=ACTIONS.index), frozenset(verb for _, verb in found), frozenset(targets))


def _locate(root: Path, base: Path, path: str) -> tuple[str | None, str]:
    """The action that the path imposes, if any, and the absolute path. Links are followed."""
    try:
        target = (base / Path(path).expanduser()).resolve()
    except (OSError, ValueError, RuntimeError):
        return "unknown", path
    if CREDENTIAL_PARTS & set(target.parts) or target.name.startswith(".env") or target.suffix in (".pem", ".key"):
        return "credential", str(target)
    if not target.is_relative_to(root) or {".git", ".claude"} & set(target.relative_to(root).parts):
        return "outside", str(target)
    return None, str(target)


def _without_heredocs(command: str) -> str:
    """Drop the body of each quoted heredoc, which the shell does not expand."""
    kept, ends = [], []
    for line in command.replace("\\\n", "").split("\n"):
        if ends:
            tag, tabs = ends[0]
            if (line.lstrip("\t") if tabs else line) == tag:
                ends.pop(0)
            continue
        ends = [(match[3], bool(match[1])) for match in QUOTED_HEREDOC.finditer(line)]
        kept.append(QUOTED_HEREDOC.sub("", line))
    if ends:
        raise ValueError("heredoc sem fim")
    return "\n".join(kept)


def _segments(command: str) -> list[tuple[list[str], list[tuple[str, str]]]]:
    """Each simple command, with its words and the files of its redirections."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=PUNCTUATION)
    lexer.whitespace, lexer.whitespace_split, lexer.commenters = " \t\r", True, ""
    segments, words, redirects, pending = [], [], [], None
    for token in lexer:
        if token and set(token) <= set(PUNCTUATION):
            if "<<" in token:
                raise ValueError("heredoc sem aspas")
            if "<" in token or ">" in token:
                pending = token
                if words and words[-1].isdigit():
                    words.pop()
            else:
                segments.append((words, redirects))
                words, redirects, pending = [], [], None
        elif pending is None:
            words.append(token)
        else:
            duplicated = pending.endswith("&") and (token.isdigit() or token == "-")
            if not duplicated and token != "/dev/null":
                redirects.append(("write" if ">" in pending else "read", token))
            pending = None
    segments.append((words, redirects))
    return [(words, redirects) for words, redirects in segments
            if (words or redirects) and not (words and words[0].startswith("#"))]


def _program(words: list[str]) -> tuple[str, str, list[str]]:
    """Action, verb and path arguments of one simple command."""
    program, rest = words[0], words[1:]
    name = Path(program).name
    if name.startswith("python"):
        module = rest[1:] if rest[:1] == ["-B"] else rest
        if module[:1] == ["-m"] and module[1:2] in (["unittest"], ["pytest"]):
            return "test", "test", []
        if module[:2] == ["-m", "pip"]:
            return "network", "network", []
        return "unknown", "unknown", []
    if name in AGENTS:
        return "cost", "cost", []
    if name in CREDENTIAL_PROGRAMS:
        return "credential", "credential", []
    if name in NETWORK:
        return "network", "network", []
    # Another file with the name of a known program could do anything.
    if program not in (name, f"/bin/{name}", f"/usr/bin/{name}"):
        return "unknown", "unknown", []
    if name == "pytest":
        return "test", "test", []
    arguments = [word for word in rest if not word.startswith("-")]
    unsafe = any(word.startswith(UNSAFE_OPTIONS) for word in rest)
    if name == "git":
        if "push" in rest:
            return "push", "push", []
        subcommand = rest[0] if rest else ""
        if subcommand in GIT_REMOTE:
            return "network", "network", []
        if subcommand not in GIT_LOCAL or unsafe:
            return "unknown", "unknown", []
        paths = arguments[1:]
        if subcommand == "rm":
            return "delete", "delete", paths
        if subcommand in ("mv", "restore"):
            return "write", "write", paths
        # The message of a commit is not a path.
        return "git", f"git {subcommand}", [] if subcommand == "commit" else paths
    if name == "rm":
        return "delete", "delete", arguments
    if name in WRITERS:
        return "write", "write", arguments
    if name in READERS and not unsafe:
        return "read", "read", [] if name in ("echo", "printf") else arguments
    return "unknown", "unknown", []


def _shell(root: Path, command: str) -> Effect:
    try:
        segments = _segments(_without_heredocs(command))
    except ValueError:
        return _effect([("unknown", "unknown")], set())
    # An expansion may name anything.
    found = [("unknown", "unknown")] if "$" in _without_heredocs(command) or "`" in _without_heredocs(command) else []
    targets, base = set(), root
    for words, redirects in segments:
        if words and words[0] == "cd":
            imposed, directory = _locate(root, base, words[1]) if len(words) == 2 else ("outside", str(base))
            base = Path(directory)
            found.append((imposed or "read", "read"))
            continue
        action, verb, paths = None, None, []
        if words:
            action, verb, paths = (("unknown", "unknown", []) if ASSIGNMENT.match(words[0]) else _program(words))
            found.append((action, verb))
        for direction, path in [*((verb, path) for path in paths), *redirects]:
            imposed, target = _locate(root, base, path)
            targets.add(target)
            if direction in WRITES:
                found.append((direction, direction))
            if imposed:
                found.append((imposed, direction))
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
    return _effect([(imposed or verb, verb)], {target})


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
