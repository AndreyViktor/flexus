"""Tell a person about the events that they chose, through a local command of their own.

The policy lives in the HOME of the person, outside every repository, so that a delivery cannot define or change the
command. It is read once, when the cycle starts. A failure of the command never changes the result of the cycle.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
from typing import Sequence

from providers.contract import INTERRUPTED, QUOTA
from runner.cycle.cycle import LIMIT, REFUSED
from runner.gates.gates import stop
from runner.machine import state
from runner.machine.scheduler import SYSTEM_PATH
from runner.records import moments
from runner.records.telemetry import FINISHED, HUMAN_WAIT, PROVIDER_WAITS, Events, mask

# Relative to the HOME of the person.
CONFIG = ".config/flexus/notifications.json"
VERSION = "0.1.0"
# Version of the notice that the command receives and of each line of the log.
NOTICE_VERSION = "0.1.0"
LOG = "notifications.ndjson"
EVENTS = ("stop", "human", "quota", "resume", "end")
# Seconds that the command may take.
TIMEOUT = 10
SENT, FAILED, TIMED_OUT = "sent", "failed", "timeout"


@dataclass(frozen=True)
class Policy:
    command: tuple[str, ...]
    events: tuple[str, ...]

    def __str__(self) -> str:
        return f"{', '.join(self.events)} · comando {shlex.join(self.command)}"


def _inside(path: Path, roots: Sequence[Path]) -> bool:
    """Whether the path, after its links, is one of the roots or is under one. The file system decides what is equal."""
    # An argument is not always a path, such as the script of sh -c. These calls accept a name that is too long.
    resolved = Path(os.path.realpath(path))
    for candidate in (resolved, *resolved.parents):
        for root in roots:
            if candidate == root.resolve() or (os.path.exists(candidate) and root.exists() and candidate.samefile(root)):
                return True
    return False


def _read(path: Path, protected: Sequence[Path]) -> Policy | None:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    if _inside(path, protected):
        raise ValueError("o arquivo resolve para dentro do projeto, do Git comum ou do Flexus")
    document = json.loads(text)
    if not isinstance(document, dict) or set(document) != {"version", "command", "events"}:
        raise ValueError("os campos precisam ser version, command e events")
    if document["version"] != VERSION:
        raise ValueError(f"a versão precisa ser {VERSION}")
    events, command = document["events"], document["command"]
    if not isinstance(events, list) or not all(event in EVENTS for event in events):
        raise ValueError(f"events precisa ser uma lista com {', '.join(EVENTS)}")
    if not events:
        return None
    if not isinstance(command, list) or not command or not all(isinstance(item, str) and "\0" not in item
                                                              for item in command):
        raise ValueError("command precisa ser uma lista de textos")
    if not os.path.isabs(command[0]):
        raise ValueError("o executável precisa ter caminho absoluto")
    # The command runs in the root directory, so a relative argument is relative to it.
    if any(_inside(Path("/", item), protected) for item in command):
        raise ValueError("o comando aponta para dentro do projeto, do Git comum ou do Flexus")
    return Policy(tuple(command), tuple(dict.fromkeys(events)))


def load(protected: Sequence[Path]) -> Policy | None:
    """Read the policy of the person. None turns the notices off, with a warning when the file cannot be used.

    Protected are the directories that a delivery can write, where neither the policy nor its command may be.
    """
    path = Path.home() / CONFIG
    try:
        return _read(path, protected)
    except (OSError, ValueError, TypeError, RuntimeError, RecursionError) as exc:
        print(f"AVISO: notificações desligadas, {path} não pode ser usado: {exc}.", file=sys.stderr, flush=True)
        return None


def _for_a_person(event: dict) -> str | None:
    """Why the event asks for a person, or None."""
    if event["event"] == "review":
        # A refused action that happened anyway and cannot be undone. The cycle goes on.
        return "irreversible" if event["irreversible"] else None
    if event["event"] != "task_end":
        return None
    return "human_wait" if event["result"] == HUMAN_WAIT else "acceptance" if event["acceptance_pending"] else None


class Notices:
    """The notices of one command. Directory holds the log, next to the records of the cycle."""

    def __init__(self, policy: Policy, directory: Path, project: str, *, scheduled: bool = False):
        self.policy = policy
        self.log = Events(directory, LOG, repeats=True)
        self.project = project
        # Only a resumption of tick is an event. A person who resumes already knows.
        self.scheduled = scheduled
        self._requested = False
        self._resumes_at: str | None = None

    def observe(self, event: dict) -> None:
        """An event of the telemetry, already written."""
        name = event["event"]
        if name in ("pause", "cancel"):
            self._requested = True
        elif name == "wait":
            # The notice leaves with the end of the cycle, so that the end is written while the command runs.
            self._resumes_at = event["resumes_at"]
        elif name == "resume" and self.scheduled:
            self._send("resume", event, cause=event["cause"])
        elif reason := _for_a_person(event):
            self._send("human", event, reason=reason)
        # A cycle that opened no task ends without a notice.
        elif name == "cycle_end" and event["task"]:
            cause = event["cause"]
            if event["result"] == FINISHED:
                self._send("end", event, code=event["code"])
            elif cause == QUOTA:
                self._send("quota", event, cause=cause, resumes_at=self._resumes_at)
            elif cause not in (*PROVIDER_WAITS, INTERRUPTED) and not self._requested:
                self._send("stop", event, cause=cause)

    def runbook(self, name: str) -> None:
        """The end, the stop or the wait for a person of a runbook."""
        self._send(name, {}, reason="runbook")

    def decided(self, decision: dict) -> None:
        """A new decision of tick, which opens no cycle."""
        name, recorded = decision["event"], decision["state"]
        # The other stops of a refusal were already announced or asked for by the person.
        announce = name == LIMIT or (name == REFUSED and (recorded == "running" or recorded in state.WAITING.values()))
        if not announce:
            return
        stage = decision["stage"]
        self._send("human", {"task": decision["task"],
                             "role": None if stage in (state.DONE, state.HUMAN_WAIT, state.VERIFICATION) else stage},
                   reason="limit" if name == LIMIT else "refused", cause=decision["cause"])

    def _send(self, name: str, source: dict, **values) -> None:
        if name not in self.policy.events:
            return
        notice = {"version": NOTICE_VERSION, "event": name, "reason": None, "at": moments.now(), "project": self.project,
                  "cycle": source.get("cycle"), "task": source.get("task"), "role": source.get("role"),
                  "cause": None, "resumes_at": None, "code": None, **values}
        notice = {key: mask(value) if isinstance(value, str) else value for key, value in notice.items()}
        try:
            result, code = self._run(json.dumps(notice) + "\n")
            if result != SENT:
                detail = f"código {code}" if code is not None else result
                print(f"AVISO: a notificação {name} falhou: {detail}.", file=sys.stderr, flush=True)
            self.log.append({"version": NOTICE_VERSION, "event": name, "cycle": notice["cycle"],
                             "task": notice["task"], "result": result, "code": code}, notice["at"])
        except Exception as exc:
            print(f"AVISO: a notificação {name} falhou: {exc}", file=sys.stderr, flush=True)

    def _run(self, text: str) -> tuple[str, int | None]:
        """Run the command without a shell, without the locks of the cycle and with its output discarded."""
        try:
            process = subprocess.Popen(self.policy.command, cwd="/",
                                       env={"HOME": str(Path.home()), "PATH": os.pathsep.join(SYSTEM_PATH)},
                                       stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                       start_new_session=True)
        except OSError:
            return FAILED, None
        try:
            # A command that does not read its input breaks the pipe, which communicate ignores.
            process.communicate(text.encode(), timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            stop(process)
            return TIMED_OUT, None
        except BaseException:
            stop(process)
            raise
        return SENT if process.returncode == 0 else FAILED, process.returncode
