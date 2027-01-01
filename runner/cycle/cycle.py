"""Select backlog tasks, hand each one to its delivery and verify the result.

Selection and Git checks come from the phase A script, which stays frozen for the pilot.
"""
from __future__ import annotations

from pathlib import Path
import shutil
from typing import Callable, Protocol

from providers import HarnessError
from providers.contract import CONFIGURATION, PERMISSION, QUOTA, cause_of
from runner.cycle.backlog import BASELINE, Task, effective
from runner.cycle.cycle_backlog import backlog_at, interrupted_execution, opening_backlog, read_backlog, unmet
from runner.cycle.cycle_closing import Closing, Pending
from runner.cycle.cycle_continuation import Resumed, continue_task, read_resumed, restore_pending
from runner.cycle.cycle_preview import preview
from runner.cycle.cycle_profiles import CycleProfiles
from runner.cycle.cycle_sequence import Sequence
from runner.delivery.delivery import BACKLOG
from runner.executions import PRINCIPAL
from runner.machine import state
from runner.machine.integration import Integration
from runner.machine.state import ENDED, WAITING, Execution
from runner.records import moments, telemetry
from runner.records.telemetry import Events

eligible_task = BASELINE["eligible_task"]
validate_selection = BASELINE["validate_selection"]

MAX_AUTO_RESUMES = 20
# Minutes after a reported renewal of the quota.
RENEWAL_MARGIN = 2
# Minutes after each quota wait in a row without a reported renewal. The next one needs a person.
SILENT_WAITS = (15, 30, 60, 120, 240, 240)
# What a scheduled command concludes about the recorded execution.
WAIT, RESUME, LIMIT, REFUSED = "wait", "resume", "limit", "refused"


class Executor(Protocol):
    def check(self) -> None:
        """Refuse an unavailable harness before any session."""

    def __call__(self, task: Task) -> None:
        """Work on the task and leave its state committed."""

    def resume(self, task: Task, document: dict) -> None:
        """Continue the recorded work on the task."""

    def preview(self, task: Task, document: dict) -> tuple[str | None, list[str]]:
        """Describe what resume() would do, without doing it."""

    def confirm(self, task: Task, document: dict) -> bool:
        """Check whether a recorded conclusion can continue without another review."""


def recorded_execution(execution: Execution, *, early: bool = False) -> dict:
    """Read the execution that a resumption continues. Early allows an attempt before the end of a recorded wait."""
    document = execution.load()
    if document is None:
        raise RuntimeError("Retomada recusada: não há execução registrada neste projeto.")
    if document["state"] in ENDED:
        raise RuntimeError(f"Retomada recusada: a execução registrada está {document['state']}.")
    # A paused wait keeps its time.
    waiting = document["state"] in (*WAITING.values(), "paused") and document.get("wait")
    resumes_at = waiting["resumes_at"] if waiting else None
    if resumes_at:
        left = int((moments.parse_moment(resumes_at) - moments.parse_moment(moments.now())).total_seconds())
        if left > 0 and not early:
            raise RuntimeError(f"Retomada recusada: espera por {document['cause']} até {resumes_at}. Faltam "
                               f"{left // 3600}h{left // 60 % 60:02}min{left % 60:02}s. Use --now para tentar antes.")
    return document


def scheduled_event(document: dict | None, moment: str) -> dict | None:
    """Decide from the record and the time what a scheduled command does. None means that nothing is authorized."""
    if document is None or document["state"] in ENDED or "auto_resume" not in document["cycle"]:
        return None
    cycle, task, cause, wait = document["cycle"], document["task"], document["cause"], document.get("wait")
    used, limit = cycle["auto_resume"]["used"], cycle["auto_resume"]["limit"]

    def event(name: str, reason: str | None = cause, due: str | None = None) -> dict:
        return {"event": name, "task": task["id"], "attempt": task["attempt"], "stage": task["stage"],
                "state": document["state"], "cause": reason, "due": due, "used": used, "limit": limit}

    if WAITING.get(cause) != document["state"] or wait["cause"] != cause:
        return event(REFUSED)
    if cycle.get("overage"):
        return event(REFUSED, PERMISSION)
    if wait["resumes_at"]:
        due = state.later(RENEWAL_MARGIN if cause == QUOTA else 0, wait["resumes_at"])
    elif wait["count"] > len(SILENT_WAITS):
        return event(LIMIT)
    else:
        due = state.later(SILENT_WAITS[wait["count"] - 1], document["updated_at"])
    if moments.parse_moment(moment) < moments.parse_moment(due):
        return event(WAIT, due=due)
    if used >= limit:
        return event(LIMIT, due=due)
    used += 1
    return event(RESUME, due=due)


class Schedule:
    """One scheduled command. It records a resumption when the state is adopted, or why it was refused before that."""

    def __init__(self) -> None:
        self.events: Events | None = None
        self.pending: dict | None = None
        self.notify: Callable[[dict], None] | None = None
        self.spent = False

    def decide(self, document: dict | None, events: Events,
               notify: Callable[[dict], None] | None = None) -> dict | None:
        """Notify receives each decision of this command that is new in the log."""
        self.events, self.notify = events, notify
        event = scheduled_event(document, moments.now())
        if event and event["event"] == RESUME:
            self.pending = event
        elif event:
            self._record(event)
        return event

    def _record(self, event: dict) -> None:
        if self.events.append(event, moments.now()) and self.notify:
            self.notify(event)

    def adopt(self) -> None:
        event, self.pending = self.pending, None
        self.events.append(event, moments.now())

    def spend(self) -> None:
        """The unit of the pending resumption was recorded without an adoption."""
        self.spent = True

    def refuse(self, error: Exception) -> None:
        if self.pending:
            # Unless it was spent, the unit comes back, because nothing was adopted.
            used = self.pending["used"] - (0 if self.spent else 1)
            event = {**self.pending, "event": REFUSED, "cause": cause_of(error), "used": used}
            self.pending = None
            self._record(event)


def refuse_paused(execution: Execution) -> None:
    """Only a resumption continues a paused execution, even when its task is still TODO."""
    document = interrupted_execution(execution)
    if document and document["state"] == "paused":
        raise RuntimeError(f"A execução de {document['task']['id']} está pausada na etapa {document['task']['stage']}. "
                           "Continue com run --resume ou encerre com cancel.")


def run(root: Path, maximum: int, dry_run: bool, selected: list[str] | None, *,
        delivery: Executor | None, check_clean_git: Callable[[Path], None],
        execution: Execution | None = None, resume: dict | None = None,
        check_base: Callable[[], None] | None = None,
        prepare_resume: Callable[[str | None], None] | None = None,
        records: telemetry.Telemetry | None = None, workflows: dict | None = None,
        integration: Integration | None = None, parallel: int | None = None) -> int:
    """check_clean_git also applies the gates to a HEAD that has not passed them yet.

    Resume is the recorded execution to continue. Maximum and selected are then the ones that it recorded.
    Check_base judges the initial commit of a new cycle, after its backlog is accepted and before any session.
    Workflows are the effective profiles of the configuration, or the defaults when absent.
    Integration is that of an execution in a worktree, whose task enters the source branch before it is DONE.
    Parallel is the number of tasks of a preview of run --parallel, which shows groups instead of one sequence.
    """
    cycle_profiles = CycleProfiles(workflows, delivery)
    execution = execution or Execution()
    records = records or telemetry.Telemetry()
    if not resume and not (root / BACKLOG).is_file():
        raise RuntimeError(f"docs/TASKS.md não encontrado em {root}")
    resumed = read_resumed(root, resume, delivery, integrated=bool(integration), prepared=prepare_resume is not None,
                           dry_run=dry_run) if resume else None
    if not dry_run:
        _require_ready(root, maximum, delivery, resumed, cycle_profiles)
    if prepare_resume is not None:
        prepare_resume(resumed.role if resumed else None)
    if dry_run:
        preview(root, maximum, selected, parallel, resumed, execution, cycle_profiles)
        return 0

    tasks = read_backlog(root, resumed.task.id) if resumed else opening_backlog(root, execution)
    existing_wait = [task.id for task in tasks if task.awaits_person]
    if existing_wait:
        print(f"Aguardando intervenção humana: {', '.join(existing_wait)}.", flush=True)
    pending = Pending()
    closing = Closing(root, delivery, check_clean_git, execution, records, integration, pending)
    sequence = Sequence(root, maximum, selected, check_clean_git, execution, records, cycle_profiles, pending)
    concluded_head = None
    if resumed:
        sequence.restore(resumed.cycle)
        restore_pending(resumed, tasks, selected, closing)
        concluded_head = continue_task(resumed, maximum, closing)
    else:
        _start(root, maximum, selected, tasks, execution, records, cycle_profiles)
        if check_base:
            check_base()
    while following := sequence.next_task():
        task, known = following
        before = sequence.open_task(task)
        delivery(task)
        closing.finish(task, known, before)
    if concluded_head is not None:
        execution.finish_concluded(resume, concluded_head)
    code = pending.report()
    records.finish(code)
    return code


def _candidates(tasks: list[Task], queue: list[str] | None) -> list[Task]:
    return [task for task in tasks if (task.state == "TODO" if queue is None else task.id in queue)]


def _require_ready(root: Path, maximum: int, delivery: Executor | None, resumed: Resumed | None,
                   cycle_profiles: CycleProfiles) -> None:
    """Refuse a cycle whose tools, harness or profiles cannot work, before the checkout changes."""
    if delivery is None:
        raise HarnessError("A execução exige agentes resolvidos.", CONFIGURATION)
    if not shutil.which("git"):
        raise RuntimeError("Git não encontrado no PATH.")
    delivery.check()
    if resumed and resumed.cycle["started"] < maximum:
        # Flow checks the resumed task itself.
        cycle_profiles.check([task for task in _candidates(backlog_at(root, "HEAD"), resumed.cycle["queue"])
                              if task.id != resumed.task.id])


def _start(root: Path, maximum: int, selected: list[str] | None, tasks: list[Task], execution: Execution,
           records: telemetry.Telemetry, cycle_profiles: CycleProfiles) -> None:
    """Accept the tasks of a new cycle and record its start."""
    ready = effective(tasks)
    if selected is not None:
        validate_selection(ready, selected)
        execution.require_free(selected)
    cycle_profiles.check(_candidates(tasks, selected))
    # A dirty tree is refused before the record of the cycle, which every refusal above also precedes.
    BASELINE["check_clean_git"](root)
    by_id = {task.id: task for task in ready}
    following = (eligible_task(ready) if selected is None
                 else next((by_id[name] for name in selected if not unmet(by_id[name], by_id)), None))
    records.start(execution.cycle.get("purpose", telemetry.PURPOSE),
                  getattr(execution.claims, "own", None) or PRINCIPAL, state.current_process(),
                  None if selected is None else list(selected), following and following.id, maximum)
