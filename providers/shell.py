"""Read a shell command without running it: its simple commands, and what each program does with its arguments.

Only syntax: nothing here touches the file system. What cannot be read is unknown.
"""
from __future__ import annotations

from pathlib import Path
import re
import shlex
from typing import NamedTuple

PUNCTUATION = "();<>|&\n"
# Any other run with < or > glues a separator to a redirection, which would join two commands.
REDIRECTIONS = frozenset({">", ">>", "<", ">&", "<&", ">>&", "&>", "&>>", ">|", "<>"})
BLANKS = " \t\n;&|()<>"
# Quoted or escaped punctuation is text. It goes through the lexer as private characters, so no word made of it is taken
# for a separator.
QUOTED = {ord(char): chr(0xE000 + index) for index, char in enumerate(PUNCTUATION)}
PLAIN = {ord(quoted): chr(char) for char, quoted in QUOTED.items()}
ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\+?=")
# The delimiter ends there: <<'E'F would end at EF.
QUOTED_HEREDOC = re.compile(r"<<(-?)[ \t]*(['\"])([A-Za-z_]\w*)\2(?![^ \t\n;&|()<>])")
NETWORK = frozenset({"gh", "curl", "wget", "nc", "rsync", "pip", "pip3", "npm", "npx", "yarn", "pnpm", "brew", "apt",
                     "apt-get"})
CREDENTIAL_PROGRAMS = frozenset({"ssh", "scp", "sftp", "ssh-add", "ssh-keygen", "security", "gpg"})
AGENTS = frozenset({"claude", "codex"})
GIT_REMOTE = frozenset({"fetch", "pull", "clone", "ls-remote", "remote", "submodule"})


class Options(NamedTuple):
    """The options that a program may take and still be read. Any other one makes the command unknown."""
    flags: str = ""
    # Letters and names with a value that is not a path, attached to them.
    values: str = ""
    long: str = ""
    # Letters and names with a path as value, attached or in the next word.
    files: str = ""
    long_files: str = ""
    # Letters and names whose next word is free text.
    text: str = ""
    # Letters and names, among those with a value, whose value selects the files that a search reads.
    filters: str = ""
    long_filters: str = ""


DIFF = "stat numstat shortstat name-only name-status cached staged check no-renames no-color color exit-code quiet " \
       "patch word-diff unified diff-filter summary find-renames relative"
LOG = DIFF + " oneline format pretty graph all decorate grep author since until max-count reverse first-parent " \
             "follow date abbrev-commit no-patch"
GIT = {
    "add": Options("Aunfv", long="all update force dry-run verbose intent-to-add"),
    "commit": Options("aqsvS", long="all amend no-edit quiet signoff gpg-sign allow-empty only include verbose message",
                      files="F", long_files="file", text="m message"),
    "status": Options("sbvz", values="u", long="short branch porcelain untracked-files ignored"),
    "diff": Options("pwbRMC", values="U", long=DIFF),
    "log": Options("pwbRMCi", values="nSGU", long=LOG),
    "show": Options("pwbRMCs", values="U", long=LOG),
    "ls-files": Options("comdsz", long="others cached modified deleted exclude-standard stage error-unmatch"),
    "rev-parse": Options("q", long="short show-toplevel abbrev-ref verify git-dir is-inside-work-tree"),
    "grep": Options("nilIwEFochqvP", values="eABC", files="f", long="cached untracked name-only line-number count"),
    "rm": Options("rfqn", long="cached force quiet dry-run ignore-unmatch"),
    "mv": Options("fnkv", long="force dry-run verbose"),
    "restore": Options("SWq", values="s", long="staged worktree source quiet"),
}
COPY = Options("rRafpnvliHLP", long="recursive force archive verbose", files="t", long_files="target-directory")
PROGRAMS = {
    "cat": Options("nbsAevt"),
    "head": Options("qv", values="nc", long="lines bytes quiet"),
    "tail": Options("qvrf", values="nc", long="lines bytes quiet follow"),
    "wc": Options("lwcmL", long="lines words bytes chars"),
    "nl": Options("p", values="bnwsv"),
    "ls": Options("1aAlrRtShdFGiopsT@e", long="all almost-all color"),
    "grep": Options("rRniIlLwxvcEFPohHqsazT", values="emABC", files="f", long_files="file",
                    long="include exclude exclude-dir color line-number recursive count files-with-matches "
                         "no-messages ignore-case", long_filters="include"),
    "rg": Options("niIlLwxvcFPoHqsSN", values="emABCgtTM", files="f", long_files="file",
                  long="files glob type type-not line-number no-heading count files-with-matches ignore-case "
                       "max-count fixed-strings context sort", filters="g", long_filters="glob"),
    "pwd": Options("LP"),
    "true": Options(),
    "rm": Options("rRfdvi", long="recursive force verbose"),
    "mkdir": Options("pv", values="m", long="parents"),
    "touch": Options("acm", values="dt", files="r", long_files="reference"),
    "cp": COPY,
    "mv": COPY,
}
TESTS = Options("vqxbf", values="k", long="tb maxfail failfast buffer verbose quiet", files="stp")
WRITERS = frozenset({"mkdir", "touch", "cp", "mv"})


def _skipped(command: str, index: int, heredocs: list[tuple[str, bool]]) -> int:
    """The position after the bodies of the heredocs, which begin at index."""
    for tag, tabs in heredocs:
        while True:
            if index >= len(command):
                raise ValueError("heredoc sem fim")
            end = command.find("\n", index)
            end = len(command) if end < 0 else end
            line, index = command[index:end], end + 1
            if (line.lstrip("\t") if tabs else line) == tag:
                break
    return index


def _clean(command: str) -> str:
    """The command without comments, line continuations and the body of quoted heredocs, which run nothing, and with the
    quoted punctuation replaced as in QUOTED.

    Raises ValueError for what cannot be read: process substitution, an unquoted heredoc and an open quote."""
    kept, heredocs, quote, start, index = [], [], "", True, 0
    while index < len(command):
        char = command[index]
        if char == "\\" and quote != "'":
            if command[index + 1:index + 2] != "\n":
                kept.append(command[index:index + 2].translate(QUOTED))
                start = False
            index += 2
            continue
        if quote:
            quote = "" if char == quote else quote
        elif char in "'\"":
            quote = char
        elif char == "#" and start:
            end = command.find("\n", index)
            index = len(command) if end < 0 else end
            continue
        elif command.startswith(("<(", ">(", "=("), index):
            raise ValueError("substituição de processo")
        elif command.startswith("<<", index):
            found = QUOTED_HEREDOC.match(command, index)
            if not found:
                raise ValueError("heredoc sem aspas")
            heredocs.append((found[3], bool(found[1])))
            kept.append(" ")
            start, index = True, found.end()
            continue
        kept.append(char.translate(QUOTED) if quote else char)
        start = not quote and char in BLANKS
        index += 1
        if char == "\n" and not quote:
            index, heredocs = _skipped(command, index, heredocs), []
    if quote or heredocs:
        raise ValueError("aspas ou heredoc sem fim")
    return "".join(kept)


class Script(NamedTuple):
    # Each simple command, with its words and the files of its redirections.
    commands: list[tuple[list[str], list[tuple[str, str]]]]
    # Whether the shell expands anything.
    expands: bool
    # Whether each command runs only after the one before it succeeded, in the same shell.
    chained: bool
    # Commands, by position, whose output goes to a pipe or a file.
    hidden: frozenset[int] = frozenset()
    # Whether some word is only quoted or escaped punctuation, such as ';'.
    quoted: bool = False


# A pipe, and not ||.
PIPE = re.compile(r"(?<!\|)\|(?!\|)")
# Words that close a group of commands, whose output the redirection after them takes.
CLOSERS = frozenset({"done", "fi", "esac", "}"})


class _Reader:
    """The simple commands found so far, from the tokens of one command."""

    def __init__(self):
        self.segments, self.words, self.redirects, self.pending, self.fd = [], [], [], None, ""
        # What separates the last command read from the next one.
        self.between, self.chained, self.hidden = "", True, set()

    def redirection(self, token: str) -> None:
        if token not in REDIRECTIONS:
            raise ValueError("separador junto de redirecionamento")
        self.pending = token
        self.fd = self.words.pop() if self.words and self.words[-1].isdigit() else ""

    def separator(self, token: str) -> None:
        if self.words or self.redirects:
            self._close()
            self.between = ""
        self.between += token.replace("\n", "") or ("" if self.between else "\n")
        self.words, self.redirects, self.pending = [], [], None
        if PIPE.search(token) and self.segments:
            last = len(self.segments) - 1
            grouped = ")" in self.between or CLOSERS.intersection(self.segments[last][0][:1])
            self.hidden.update(range(last + 1) if grouped else [last])

    def word(self, token: str) -> None:
        segments = self.segments
        if not (self.words or self.redirects) and self.between != ("&&" if segments else "") and (
                segments or self.between.strip()):
            self.chained = False
        if self.pending is None:
            self.words.append(token)
        else:
            self._target(token)

    def _target(self, token: str) -> None:
        # zsh reads >! as a redirection that overwrites, not as a file named "!".
        if ">" in self.pending and token.startswith("!"):
            raise ValueError("redirecionamento do zsh")
        duplicated = self.pending.endswith("&") and (token.isdigit() or token == "-")
        # Only the standard error may go elsewhere without taking the output away.
        if ">" in self.pending and self.fd != "2" and not duplicated:
            self._hide()
        if not duplicated and token != "/dev/null":
            self.redirects.append(("write" if ">" in self.pending else "read", token))
        self.pending = None

    def _hide(self) -> None:
        current = len(self.segments)
        grouped = CLOSERS.intersection(self.words[:1]) if self.words else ")" in self.between
        self.hidden.update(range(current + 1) if grouped else [current])

    def _close(self) -> None:
        self.segments.append((self.words, self.redirects))


def read(command: str) -> Script:
    """The simple commands of a shell command. Raises ValueError for what cannot be read."""
    command = _clean(command)
    lexer = shlex.shlex(command, posix=True, punctuation_chars=PUNCTUATION)
    lexer.whitespace, lexer.whitespace_split, lexer.commenters = " \t\r", True, ""
    found, quoted = _Reader(), False
    for token in lexer:
        if token and set(token) <= set(PUNCTUATION):
            if "<<" in token:
                raise ValueError("here-string")
            if "<" in token or ">" in token:
                found.redirection(token)
            else:
                found.separator(token)
        else:
            quoted = quoted or bool(token) and set(token) <= set(QUOTED.values())
            found.word(token.translate(PLAIN))
    if found.words or found.redirects:
        found.segments.append((found.words, found.redirects))
    return Script(found.segments, "$" in command or "`" in command, found.chained, frozenset(found.hidden),
                  quoted)


def _arguments(words: list[str], options: Options) -> tuple[list[str], list[str], list[str]] | None:
    """Words that may be paths, values of options that are paths and values that filter files, or None for an option
    outside the list."""
    paths, files, filters, remaining = [], [], [], iter(words)
    long_filters = options.long_filters.split()
    long, long_files, text = options.long.split(), options.long_files.split(), options.text.split()
    for word in remaining:
        if word == "--":
            paths.extend(remaining)
        elif word.startswith("--"):
            name, equals, value = word[2:].partition("=")
            if name in long_filters:
                filters.append(value if equals else next(remaining, ""))
            elif name in long_files:
                files.append(value if equals else next(remaining, ""))
            elif name not in long:
                return None
            elif name in text and not equals:
                next(remaining, None)
        elif word.startswith("-") and len(word) > 1:
            if word[1:].isdigit():
                continue
            for position, letter in enumerate(word[1:], 2):
                attached = word[position:]
                if letter in options.filters:
                    filters.append(attached or next(remaining, ""))
                elif letter in options.files:
                    files.append(attached or next(remaining, ""))
                elif letter in text:
                    if not attached:
                        next(remaining, None)
                elif letter not in options.values:
                    if letter in options.flags:
                        continue
                    return None
                break
        else:
            paths.append(word)
    return paths, [path for path in files if path not in ("", "-")], [value for value in filters if value]


class Program(NamedTuple):
    action: str
    verb: str
    # The paths it acts on.
    paths: list[str] = []
    # The other paths it names.
    named: list[str] = []
    # The file filters of a search.
    filters: list[str] = []


UNKNOWN_PROGRAM = Program("unknown", "unknown")


def program(words: list[str]) -> Program:
    """What one simple command does."""
    name, rest = Path(words[0]).name, words[1:]
    if ASSIGNMENT.match(words[0]):
        return UNKNOWN_PROGRAM
    if name.startswith("python"):
        module = rest[1:] if rest[:1] == ["-B"] else rest
        if module[:2] == ["-m", "pip"]:
            return Program("network", "network")
        if module[:1] != ["-m"] or module[1:2] not in (["unittest"], ["pytest"]):
            return UNKNOWN_PROGRAM
        return _test(module[2:])
    for names, action in ((AGENTS, "cost"), (CREDENTIAL_PROGRAMS, "credential"), (NETWORK, "network")):
        if name in names:
            return Program(action, action)
    # Another file with the name of a known program could do anything.
    if words[0] not in (name, f"/bin/{name}", f"/usr/bin/{name}"):
        return _test(rest) if name == "pytest" else UNKNOWN_PROGRAM
    if name == "pytest":
        return _test(rest)
    if name == "git":
        return _git(rest)
    if name == "echo":
        return Program("read", "read")
    if name == "printf":
        # -v assigns a variable, such as PATH.
        return UNKNOWN_PROGRAM if rest[:1] and rest[0].startswith("-v") else Program("read", "read")
    found = _arguments(rest, PROGRAMS[name]) if name in PROGRAMS else None
    if found is None:
        return UNKNOWN_PROGRAM
    action = "delete" if name == "rm" else "write" if name in WRITERS else "read"
    return Program(action, action, [*found[0], *found[1]], filters=found[2])


def _test(words: list[str]) -> Program:
    # The paths of a test are only checked: they are not what it acts on.
    found = _arguments(words, TESTS)
    return UNKNOWN_PROGRAM if found is None else Program("test", "test", named=[*found[0], *found[1]])


def _git(words: list[str]) -> Program:
    if "push" in words:
        return Program("push", "push")
    subcommand = words[0] if words else ""
    if subcommand in GIT_REMOTE:
        return Program("network", "network")
    found = _arguments(words[1:], GIT[subcommand]) if subcommand in GIT else None
    if found is None:
        return UNKNOWN_PROGRAM
    paths, files, _ = found
    # HEAD:.env reads the file named after the colon.
    named = [path.rsplit(":", 1)[1] for path in paths if ":" in path]
    if subcommand == "rm":
        return Program("delete", "delete", paths, [*files, *named])
    if subcommand in ("mv", "restore"):
        return Program("write", "write", paths, [*files, *named])
    if subcommand == "commit":
        return Program("git", "git commit", named=[*files, *paths])
    return Program("git", f"git {subcommand}", paths, [*files, *named])
