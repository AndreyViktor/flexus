"""Select backlog tasks, hand each one to its delivery and verify the result.

Selection and Git checks come from the phase A script, which stays frozen for the pilot.
"""
from __future__ import annotations

from pathlib import Path
import shutil
from typing import Callable, Protocol

from providers import HarnessError
from providers.contract import CONFIGURATION, PERMISSION, QUOTA, cause_of
from runner.backlog import BASELINE, Task, effective
from runner.cycle_backlog import backlog_at, interrupted_execution, opening_backlog, read_backlog, unmet
from runner.cycle_closing import Closing, Pending, pending_entries, recommendation
from runner.cycle_preview import preview_cycle, preview_resumption
from runner.cycle_profiles import CycleProfiles
from runner.executions import PRINCIPAL
from runner.delivery import BACKLOG, discard_confirmations, task_base_ref
from runner.integration import Integration
from runner.refs import cycle_ref
from flexus_config import workflows as profiles
from runner import state
from runner.state import DONE, ENDED, HUMAN_WAIT, WAITING, Execution
from runner import telemetry
from runner.reading import git
from runner.telemetry import Events

eligible_task = BASELINE["eligible_task"]
check_pending_tasks = BASELINE["check_pending_tasks"]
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
        left = int((state.parse_moment(resumes_at) - state.parse_moment(state.now())).total_seconds())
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
    if state.parse_moment(moment) < state.parse_moment(due):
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
        event = scheduled_event(document, state.now())
        if event and event["event"] == RESUME:
            self.pending = event
        elif event:
            self._record(event)
        return event

    def _record(self, event: dict) -> None:
        if self.events.append(event, state.now()) and self.notify:
            self.notify(event)

    def adopt(self) -> None:
        event, self.pending = self.pending, None
        self.events.append(event, state.now())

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


def earlier_entries(initial: list[Task], current: list[Task], resumed: str | None) -> list[str]:
    """Rebuild what an interrupted cycle had to report, from the backlog of its initial commit."""
    states = {task.id: task.state for task in initial}
    return [entry for task in current
            if task.id != resumed and task.state in ("DONE", "BLOCKED") and task.state != states.get(task.id)
            for entry in pending_entries(task)]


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

    def candidates(tasks: list[Task], queue: list[str] | None) -> list[Task]:
        return [task for task in tasks if (task.state == "TODO" if queue is None else task.id in queue)]

    record = resume["task"] if resume else None
    role = None
    preview = []
    approved = None
    if resume:
        initial = backlog_at(root, record["base"])
        resumed = next((task for task in initial if task.id == record["id"]), None)
        if resumed is None:
            raise RuntimeError(f"Retomada recusada: {record['id']} não existe no backlog do commit inicial da tarefa.")
        concluded = record["stage"] in (DONE, HUMAN_WAIT) and delivery.confirm(resumed, resume)
        if integration:
            approved = delivery.integration_pending(resumed, resume)
        if prepare_resume is not None:
            committed = backlog_at(root, "HEAD")
            check_pending_tasks([task for task in committed if task.id != resumed.id])
            current = {task.id: task for task in effective(committed)}
            if resumed.id not in current or unmet(current[resumed.id], current):
                raise RuntimeError(f"Retomada recusada: {resumed.id} não está elegível no HEAD.")
        if not concluded and not approved and (prepare_resume is not None or dry_run):
            role, preview = delivery.preview(resumed, resume)

    if dry_run:
        if prepare_resume is not None:
            prepare_resume(role)
        if resume:
            preview_resumption(resumed, resume, maximum, concluded, approved, preview)
        else:
            preview_cycle(root, maximum, selected, parallel, execution, cycle_profiles)
        return 0
    if delivery is None:
        raise HarnessError("A execução exige agentes resolvidos.", CONFIGURATION)
    if not shutil.which("git"):
        raise RuntimeError("Git não encontrado no PATH.")
    delivery.check()
    if resume and resume["cycle"]["started"] < maximum:
        # Before the checkout changes. Flow checks the resumed task itself.
        cycle_profiles.check([task for task in candidates(backlog_at(root, "HEAD"), resume["cycle"]["queue"])
                              if task.id != resumed.id])
    if prepare_resume is not None:
        prepare_resume(role)

    tasks = read_backlog(root, record["id"]) if resume else opening_backlog(root, execution)
    existing_wait = [task.id for task in tasks if task.awaits_person]
    if existing_wait:
        print(f"Aguardando intervenção humana: {', '.join(existing_wait)}.", flush=True)
    queue = list(selected or ())
    pending = Pending()
    closing = Closing(root, delivery, check_clean_git, execution, records, integration, pending)
    index = 0

    concluded_head = None
    if resume:
        cycle = resume["cycle"]
        index, queue = cycle["started"], list(cycle["queue"] or ())
        cycle_backlog = backlog_at(root, cycle["base"])
        # A worktree also reads what other executions brought to the source branch, which is not of this cycle.
        own = [task for task in tasks if not integration or task.id == resumed.id]
        if not approved:
            pending.waiting.extend(earlier_entries(cycle_backlog, own, None if concluded else resumed.id))
        # The recommendations of the tasks that the interrupted cycle ended, rebuilt from Git like the waits.
        states = {task.id: task.state for task in cycle_backlog}
        for task in own:
            if (task.id != resumed.id or concluded) and task.state in ("DONE", "BLOCKED") \
                    and task.state != states.get(task.id):
                pending.recommended.extend(recommendation(root, task.id, cycle["base"], git(root, "rev-parse", "HEAD")))
        by_id = {task.id: task for task in effective(tasks)}
        # Selected tasks that left the queue without being done were skipped for their dependencies.
        for task_id in (selected or [])[:len(selected or []) - len(queue)]:
            item = by_id.get(task_id)
            if task_id != resumed.id and item and item.state == "TODO":
                pending.skipped.append(f"{task_id} (depende de {', '.join(unmet(item, by_id))})")
        if concluded:
            if record["stage"] == HUMAN_WAIT:
                known = closing.received(resumed.id, initial, resume)
                _, concluded_head = closing.verified_result(resumed.id, known, record["base"])
            else:
                concluded_head = git(root, "rev-parse", "HEAD")
            print(f"{resumed.id}: encerrada antes da interrupção.", flush=True)
        elif approved:
            print(f"\n[{index}/{maximum}] {resumed.id} · integração pendente", flush=True)
            execution.adopt(resume)
            records.begin(resumed.id, execution.document, resume)
            current = next(task for task in backlog_at(root, approved) if task.id == resumed.id)
            closing.finish(resumed, initial, record["base"], resume, (current, approved))
        else:
            print(f"\n[{index}/{maximum}] {resumed.id} · retomada", flush=True)
            delivery.resume(resumed, resume)
            closing.finish(resumed, initial, record["base"], resume)
    elif selected is not None:
        validate_selection(effective(tasks), selected)
        execution.require_free(selected)
    if not resume:
        cycle_profiles.check(candidates(tasks, selected))
        # A dirty tree is refused before the record of the cycle, which every refusal above also precedes.
        BASELINE["check_clean_git"](root)
        ready = effective(tasks)
        by_id = {task.id: task for task in ready}
        following = (eligible_task(ready) if selected is None
                     else next((by_id[name] for name in selected if not unmet(by_id[name], by_id)), None))
        records.start(execution.cycle.get("purpose", telemetry.PURPOSE),
                      getattr(execution.claims, "own", None) or PRINCIPAL, state.current_process(),
                      None if selected is None else list(selected), following and following.id, maximum)
    if check_base and not resume:
        check_base()
    while index < maximum:
        check_clean_git(root)
        tasks = read_backlog(root)
        ready = effective(tasks)
        if selected is None:
            task = eligible_task(ready)
            if task is None:
                break
            execution.require_free([task.id])
        else:
            if not queue:
                break
            task_id = queue.pop(0)
            by_id = {item.id: item for item in ready}
            task = by_id.get(task_id)
            if task is None or task.state != "TODO":
                raise RuntimeError(f"{task_id}: estado alterado inesperadamente durante o ciclo.")
            missing = unmet(task, by_id)
            if missing:
                pending.skipped.append(f"{task.id} (depende de {', '.join(missing)})")
                print(f"{task.id}: aguardando dependências {', '.join(missing)}.", flush=True)
                execution.advance(queue)
                continue
        index += 1
        print(f"\n[{index}/{maximum}] {task.id}", flush=True)
        before = git(root, "rev-parse", "HEAD")
        if execution.directory:
            # Written before the state, so a record of this task finds here the commits that it cannot choose.
            if index == 1:
                git(root, "update-ref", cycle_ref(execution.refs), before)
            git(root, "update-ref", task_base_ref(task.id, execution.refs), before)
            discard_confirmations(root, task.id, execution.refs)
        name, origin, reason = profiles.selected(task)
        profile = cycle_profiles.workflows[name]
        workflow = profiles.record(name, profile, origin, reason)
        if hasattr(delivery, "check_profile"):
            delivery.check_profile(workflow)
        agents = ({role: agent.described() for role, agent in cycle_profiles.agents_of(name).items()}
                  if cycle_profiles.agents_of else None)
        execution.begin(task.id, before, profile["roles"][0], selection=selected,
                        queue=None if selected is None else list(queue), limit=maximum, started=index,
                        corrections=profile["corrections"], workflow=workflow, agents=agents)
        records.begin(task.id, execution.document, workflow=workflow)
        delivery(task)
        closing.finish(task, tasks, before)
    if concluded_head is not None:
        execution.finish_concluded(resume, concluded_head)
    code = pending.report()
    records.finish(code)
    return code
