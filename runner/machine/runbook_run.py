"""Run the current step of a runbook and decide whether it ended, waits or stops.

One process performs one step, records it and replaces itself, so that the step after a promotion runs on the new
version. Git says that a step ended. The recorded execution of the cycle says why it did not.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from runner.cycle.backlog import parse_tasks
from runner.cycle.checkouts import git
from runner.cycle.cycle import LIMIT, RESUME, WAIT as NOT_DUE, scheduled_event
from runner.cycle.refs import ancestor, completed_ref, task_base_ref
from runner.executions import PRINCIPAL
from runner.machine import limits, runbook, state
from runner.machine.locks import Busy, exclusive
from runner.records import moments

# Exit codes of a cycle that ran to the end of what it could do.
EXPECTED_CODES = (0, 2, 3)
INTERRUPTED_CODE = 130
# The reason of the stop for each state of an execution that no clock continues.
STATE_REASONS = {"stopped": "failed", "interrupted": "interrupted", "paused": "paused", "cancelled": "cancelled",
                 "running": "dead"}


@dataclass(frozen=True)
class Done:
    commit: str
    overage: bool = False


@dataclass(frozen=True)
class Halt:
    reason: str
    code: int = 1


@dataclass(frozen=True)
class Pause:
    """The step stays as it is. Resumes_at is the end of a wait for quota or provider."""
    code: int = 0
    resumes_at: str | None = None


class Executor:
    """Launch runs run or tick and returns its exit code, promote activates a commit, replace starts the next
    process, notify sends a notice and active tells the version in use."""

    def __init__(self, root: Path, *, promote: Callable[[str], object], launch: Callable[[list[str]], int],
                 replace: Callable[[], None], notify: Callable[[str], None],
                 active: Callable[[], str | None] = lambda: None):
        self.root = root
        self.common = Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir"))
        self.book = runbook.Runbook(self.common)
        self.promote, self.launch, self.replace = promote, launch, replace
        self.notify, self.active = notify, active

    def run(self, *, person: bool = False) -> int:
        """Person is a resume asked for now, which may continue a cycle that stopped."""
        if not self.book.take():
            print("Já há um executor neste roteiro. A lista autorizada vale do próximo passo em diante.", flush=True)
            return 0
        try:
            return self._advance(person)
        finally:
            self.book.release()

    def _advance(self, person: bool) -> int:
        authorized = self.book.authorized()
        if not authorized or authorized["state"] != runbook.OPEN:
            return 0
        steps = authorized["steps"]
        index = next((number for number, step in enumerate(steps) if step["state"] != runbook.DONE), None)
        if index is None:
            return self._finish()
        if authorized["stop_after"] and steps[index]["state"] == runbook.PENDING:
            return self._stop_requested()
        perform = {runbook.CYCLE: self._cycle, runbook.PROMOTE: self._promotion, runbook.WAIT: self._wait}
        print(f"Passo {index + 1}: {runbook.describe(steps[index])}.", flush=True)
        try:
            outcome = perform[steps[index]["kind"]](authorized, index, person)
        except KeyboardInterrupt:
            outcome = Halt("interrupted", INTERRUPTED_CODE)
        if outcome is None:
            # A stop or a close arrived before the step began.
            return self._advance(person)
        return self._conclude(index, outcome)

    def _conclude(self, index: int, outcome: Done | Halt | Pause) -> int:
        if isinstance(outcome, Halt):
            return self._halt(index, outcome)
        if isinstance(outcome, Pause):
            with self.book.change() as document:
                document["authorized"]["waiting"] = outcome.resumes_at
            if outcome.resumes_at:
                print(f"Passo {index + 1}: em espera até {outcome.resumes_at}. Tick continua.", flush=True)
            return outcome.code
        return self._completed(index, outcome)

    def _completed(self, index: int, outcome: Done) -> int:
        with self.book.change() as document:
            authorized = document["authorized"]
            authorized["steps"][index].update(state=runbook.DONE, commit=outcome.commit)
            authorized["waiting"] = None
            current = authorized["state"]
            last = all(step["state"] == runbook.DONE for step in authorized["steps"])
            reason = "overage" if outcome.overage else "stop_requested" if authorized["stop_after"] else None
            if current == runbook.OPEN and (last or reason):
                authorized.update(state=runbook.FINISHED if last else runbook.STOPPED,
                                  reason=None if last else reason, stop_after=False)
        print(f"Passo {index + 1}: concluído.", flush=True)
        if current != runbook.OPEN:
            return 0
        if last or reason:
            print("Roteiro concluído." if last else f"Roteiro parado: {runbook.REASONS[reason]}.", flush=True)
            self.notify("end" if last else "stop")
            return 0
        self.replace()
        return 0

    def _halt(self, index: int, halt: Halt) -> int:
        with self.book.change() as document:
            authorized = document["authorized"]
            if authorized["state"] != runbook.OPEN:
                return halt.code
            authorized.update(state=runbook.STOPPED, reason=halt.reason, stopped=index + 1, waiting=None,
                              stop_after=False)
        print(f"Roteiro parado no passo {index + 1}: {runbook.REASONS[halt.reason]}. Continue com runbook resume "
              "ou encerre com runbook close.", flush=True)
        self.notify("stop")
        return halt.code

    def _finish(self) -> int:
        with self.book.change() as document:
            document["authorized"]["state"] = runbook.FINISHED
        print("Roteiro concluído.", flush=True)
        self.notify("end")
        return 0

    def _stop_requested(self) -> int:
        with self.book.change() as document:
            document["authorized"].update(state=runbook.STOPPED, reason="stop_requested", stop_after=False)
        print(f"Roteiro parado: {runbook.REASONS['stop_requested']}.", flush=True)
        self.notify("stop")
        return 0

    def _begin(self, index: int) -> bool:
        """Mark a pending step as running, unless a stop or a close arrived."""
        with self.book.change() as document:
            authorized = document["authorized"]
            step = authorized["steps"][index]
            if step["state"] == runbook.PENDING:
                if authorized["state"] != runbook.OPEN or authorized["stop_after"]:
                    return False
                step["state"] = runbook.RUNNING
            return authorized["state"] == runbook.OPEN

    def _wait(self, _authorized: dict, index: int, _person: bool) -> Pause | None:
        if not self._begin(index):
            return None
        with self.book.change() as document:
            document["authorized"].update(state=runbook.WAITING, reason="wait", stopped=index + 1)
        print("O roteiro espera uma pessoa. Continue com runbook resume.", flush=True)
        self.notify("human")
        return Pause(2)

    def _cycle(self, authorized: dict, index: int, person: bool) -> Done | Halt | Pause | None:
        step = authorized["steps"][index]
        if step["state"] == runbook.PENDING:
            return self._new_cycle(authorized["harness"], index, step) if self._begin(index) else None
        document = self._own(step)
        if done := self._done(step["tasks"], document):
            return done
        if self._busy():
            return Pause()
        # Without an execution of its own, the cycle of the step never opened a task.
        if document is None or person and document["state"] in state.ENDED:
            return self._new_cycle(authorized["harness"], index, step)
        if person:
            return self._drive(["run", "--resume", "--execution", PRINCIPAL], index, step)
        return self._judge(index, step, document)

    def _new_cycle(self, harness: str, index: int, step: dict) -> Done | Halt | Pause:
        step = {**step, "before": self._attempt()}
        with self.book.change() as document:
            document["authorized"]["steps"][index]["before"] = step["before"]
        return self._drive(["run", "--harness", harness, "--tasks", *self._unapproved(step["tasks"])], index, step)

    def _drive(self, arguments: list[str], index: int, step: dict) -> Done | Halt | Pause:
        """Launch run or tick for the step and judge what it left."""
        try:
            code = self.launch(arguments)
        except (Busy, limits.Full) as exc:
            print(exc, flush=True)
            return self._postpone(index, step)
        except (RuntimeError, OSError, ValueError, ImportError) as exc:
            print(f"ERRO: {exc}", flush=True)
            return Halt("refused")
        document = self._own(step)
        done = self._done(step["tasks"], document)
        if code == INTERRUPTED_CODE and (done or document is None):
            return Halt("interrupted", code)
        if done or document is None:
            return done or Halt("refused")
        return self._judge(index, step, document, code)

    def _judge(self, index: int, step: dict, document: dict, code: int | None = None) -> Done | Halt | Pause:
        """Why the execution of the step did not deliver it. Code is that of what was just launched."""
        if document["cycle"].get("overage"):
            return Halt("overage")
        if document["state"] in state.WAITING.values():
            return self._waiting(index, step, document, code)
        if document["state"] == "finished":
            blocked = any(task.state == "BLOCKED" for task in self._backlog() if task.id in step["tasks"])
            return Halt("blocked" if blocked else "not_approved")
        return Halt(STATE_REASONS[document["state"]], INTERRUPTED_CODE if code == INTERRUPTED_CODE else 1)

    def _waiting(self, index: int, step: dict, document: dict, code: int | None) -> Done | Halt | Pause:
        event = scheduled_event(document, moments.now())
        if event is None:
            return Halt("not_authorized")
        if event["event"] == NOT_DUE:
            return Pause(3, event["due"])
        if event["event"] != RESUME:
            return Halt("limit" if event["event"] == LIMIT else "refused")
        if code is None:
            return self._drive(["tick", "--execution", PRINCIPAL], index, step)
        return Pause(3, event["due"]) if code in EXPECTED_CODES else Halt("refused")

    def _postpone(self, index: int, step: dict) -> Pause:
        """A step that did not start returns to pending, and the next tick tries it again."""
        if self._own(step) is None and self._unapproved(step["tasks"]) == step["tasks"]:
            with self.book.change() as document:
                document["authorized"]["steps"][index].update(state=runbook.PENDING, before=None)
        return Pause()

    def _promotion(self, authorized: dict, index: int, _person: bool) -> Done | Halt | Pause | None:
        previous = authorized["steps"][:index]
        promoted = max((number for number, step in enumerate(previous) if step["kind"] == runbook.PROMOTE),
                       default=-1)
        if not any(step["kind"] == runbook.CYCLE for step in previous[promoted + 1:]):
            return Halt("no_cycle")
        cycles = [step for step in previous if step["kind"] == runbook.CYCLE]
        commit = cycles[-1]["commit"]
        # Activated already, when the executor died before recording it.
        if (active := self.active()) and ancestor(self.root, commit, active):
            return Done(commit)
        if reason := self._unready([task for step in cycles for task in step["tasks"]], commit):
            return Halt(reason)
        if not self._begin(index):
            return None
        try:
            self.promote(commit)
        except Busy as exc:
            print(exc, flush=True)
            return Pause()
        except (RuntimeError, OSError, ValueError, ImportError) as exc:
            print(f"ERRO: {exc}", flush=True)
            return Halt("promotion")
        return Done(commit)

    def _unready(self, tasks: list[str], commit: str) -> str | None:
        if self._unapproved(tasks):
            return "not_approved"
        if git(self.root, "rev-parse", "HEAD") != commit:
            return "moved"
        return "dirty" if git(self.root, "status", "--porcelain") else None

    def _backlog(self) -> list:
        return parse_tasks(git(self.root, "show", "HEAD:docs/TASKS.md"))

    def _unapproved(self, tasks: list[str]) -> list[str]:
        """The tasks that are not DONE at HEAD with the approval that the Runner recorded."""
        done = {task.id for task in self._backlog() if task.state == "DONE"}
        return [task for task in tasks if task not in done or not self._approved(task)]

    def _approved(self, task: str) -> bool:
        """The Runner keeps the ref of an earlier approval when a task reopens. Only one that descends from the
        initial commit of the current attempt counts."""
        approval = completed_ref(task)
        return ancestor(self.root, task_base_ref(task), approval) and ancestor(self.root, approval, "HEAD")

    def _done(self, tasks: list[str], document: dict | None) -> Done | None:
        if self._unapproved(tasks):
            return None
        # Not HEAD: a commit made before the executor saw the end would pass as what the cycle delivered.
        # The ref that holds the others is where the cycle ended. Refs on separate branches leave HEAD apart from all.
        end = git(self.root, "merge-base", "--independent", *map(completed_ref, tasks)).splitlines()[0]
        return Done(end, bool(document and document["cycle"].get("overage")))

    def _execution(self) -> dict | None:
        return state.Execution(self.common / state.DIRECTORY).load()

    def _attempt(self) -> dict | None:
        document = self._execution()
        return {"task": document["task"]["id"], "attempt": document["task"]["attempt"]} if document else None

    def _own(self, step: dict) -> dict | None:
        """The recorded execution, when the cycle of this step opened it."""
        document = self._execution()
        if not document or step["before"] == {"task": document["task"]["id"], "attempt": document["task"]["attempt"]}:
            return None
        selection = document["cycle"]["selection"]
        return document if selection and set(selection) <= set(step["tasks"]) else None

    def _busy(self) -> bool:
        try:
            with exclusive(self.common, self.root):
                return False
        except Busy:
            return True
