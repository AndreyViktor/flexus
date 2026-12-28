"""Select backlog tasks, hand each one to its delivery and verify the result.

Selection and Git checks come from the phase A script, which stays frozen for the pilot.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
from typing import Callable, Protocol

from providers import HarnessError
from providers.contract import CONFIGURATION, INTERRUPTED, PERMISSION, QUOTA, cause_of
from runner.backlog import (BASELINE, PENDING, Task, check_records, effective, parse_tasks, validate_acceptance,
                            validate_profiles, validate_separations, validate_trivial)
from runner.executions import PRINCIPAL
from runner.delivery import (BACKLOG, DEVELOPER, MAX_CORRECTIONS, PLANNER, DeliveryError, completed_ref,
                             NoProgress, discard_confirmations, ref_at, task_base_ref)
from runner.integration import Integration, Rejection
from runner import parallel as together
from runner.refs import cycle_ref, plan_update
from runner.roles import changes
from flexus_config import workflows as profiles
from runner import state
from runner.state import DONE, ENDED, HUMAN_WAIT, WAITING, Execution, StateError
from runner import telemetry
from runner.reading import git
from runner.telemetry import Events

eligible_task = BASELINE["eligible_task"]
check_pending_tasks = BASELINE["check_pending_tasks"]
validate_selection = BASELINE["validate_selection"]
validate_split = BASELINE["validate_split"]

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


def verify_delivery(root: Path, task_id: str, before: str, after: str) -> None:
    if before == after:
        raise DeliveryError(f"{task_id} marcada DONE sem commit. Parado.")
    messages = git(root, "log", "--format=%s", f"{before}..{after}").splitlines()
    if not any(task_id in message for message in messages):
        raise DeliveryError(f"{task_id} não aparece no título de commit. Parado.")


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


def interrupted_execution(execution: Execution) -> dict | None:
    """Return the record of a task that has not ended. The cycle refuses an unreadable state before writing over it."""
    try:
        document = execution.load()
    except StateError:
        return None
    if document and document["state"] not in ENDED and (document["state"] == "paused"
                                                        or document["task"]["stage"] != HUMAN_WAIT):
        return document
    return None


def refuse_paused(execution: Execution) -> None:
    """Only a resumption continues a paused execution, even when its task is still TODO."""
    document = interrupted_execution(execution)
    if document and document["state"] == "paused":
        raise RuntimeError(f"A execução de {document['task']['id']} está pausada na etapa {document['task']['stage']}. "
                           "Continue com run --resume ou encerre com cancel.")


def backlog_at(root: Path, revision: str) -> list[Task]:
    try:
        return parse_tasks(git(root, "show", f"{revision}:{BACKLOG}"))
    except RuntimeError as exc:
        raise RuntimeError(f"Retomada recusada: o backlog do commit {revision[:12]} não pode ser lido.") from exc


def unmet(task: Task, by_id: dict[str, Task]) -> list[str]:
    return [dep for dep in task.dependencies if dep not in by_id or by_id[dep].state != "DONE"]


def check_backlog(known: list[Task], updated: list[Task], task_id: str, done: bool) -> None:
    """Refuse what only a person changes in the backlog, comparing with the one that the change started from."""
    validate_acceptance(known, updated)
    validate_trivial(known, updated)
    validate_profiles(known, updated)
    validate_separations(known, updated)
    if done:
        validate_split(known, updated, task_id)


def pending_entries(task: Task) -> list[str]:
    """What the cycle reports about a task that it ended."""
    if task.state == "BLOCKED":
        return [task.id]
    found = [f"{task.id} → {task.continuation}"] if task.continuation else []
    return found + ([f"{task.id} (aceite manual)"] if task.awaits_person else [])


def recommendation(root: Path, task_id: str, before: str, after: str) -> list[str]:
    """The profile recommended by the last plan of the task committed between the two commits, with its handoff."""
    plan = re.compile(rf"docs/handoffs/{task_id}/(\d+)-{PLANNER}\.json")
    added = [(int(found.group(1)), path) for path, status in changes(root, before, after).items()
             if status == "A" and (found := plan.fullmatch(path))]
    if not added:
        return []
    path = max(added)[1]
    recommended = json.loads(git(root, "show", f"{after}:{path}")).get("profile_recommendation")
    return [f"{task_id} → {recommended['profile']} · {path}"] if recommended else []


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
    workflows = workflows if workflows is not None else profiles.defaults()
    for name, profile in workflows.items():
        profiles.check_floor(name, profile)
    execution = execution or Execution()
    records = records or telemetry.Telemetry()
    task_file = root / BACKLOG
    if not resume and not task_file.is_file():
        raise RuntimeError(f"docs/TASKS.md não encontrado em {root}")

    def backlog(resumed: str | None = None) -> list[Task]:
        """Only the task of a resumed cycle may be in progress."""
        tasks = parse_tasks(task_file.read_text(encoding="utf-8"))
        check_records(tasks, task_file.parent)
        check_pending_tasks([task for task in tasks if task.id != resumed])
        return tasks

    def opening_backlog() -> list[Task]:
        """The first read of a new cycle also says when an interrupted execution explains what it finds."""
        document = interrupted_execution(execution)
        task_id = document["task"]["id"] if document else None
        states = {task.id: task.state for task in parse_tasks(task_file.read_text(encoding="utf-8"))}
        try:
            tasks = backlog()
        except RuntimeError as exc:
            if states.get(task_id) != "IN_PROGRESS" or document["task"]["stage"] == DONE:
                raise
            raise RuntimeError(f"{exc} Há execução retomável: {task_id}, etapa {document['task']['stage']}, causa "
                               f"{document['cause'] or INTERRUPTED}. Continue com run --resume.") from exc
        if states.get(task_id) == "DONE":
            recorded = document["task"]
            if recorded["stage"] != DONE or not ref_at(root, completed_ref(task_id, execution.refs), recorded["approved_commit"]):
                print(f"Aviso: {task_id} está DONE no backlog sem revisão aceita pelo Runner: o ciclo parou na etapa "
                      f"{recorded['stage']}. run --resume abre outra revisão.", flush=True)
        return tasks

    # Only a delivery that resolves the agents of each profile has it.
    agents_of = getattr(delivery, "agents_of", None)

    def described(task: Task) -> list[str]:
        name, _, _ = profiles.selected(task)
        lines = profiles.describe(task.id, name, workflows[name])
        if agents_of:
            resolved = agents_of(name)
            roles = workflows[name]["roles"]
            if any(resolved[role] != delivery.agents[role] for role in roles):
                # The cycle already shows agents resolved, so only a profile that differs repeats its roles.
                lines += [f"{task.id}: agente resolvido de {role}: {resolved[role]}" for role in roles]
        return lines

    def check_profiles(tasks: list[Task]) -> None:
        """Refuse, before the first session, a profile of a task that the cycle may run."""
        if hasattr(delivery, "check_profiles"):
            names = dict.fromkeys(profiles.selected(task)[0] for task in tasks)
            delivery.check_profiles([profiles.record(name, workflows[name]) for name in names])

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
        if resume and concluded:
            queue = resume["cycle"]["queue"]
            print(f"{resumed.id}: encerrada antes da interrupção. A retomada segue a fila "
                  f"({'pela ordem do backlog' if queue is None else ', '.join(queue) or 'vazia'}), com "
                  f"{resume['cycle']['started']} de {maximum} tarefa(s) do limite já abertas.")
            return 0
        if approved:
            print(f"{resumed.id}: aprovada em {approved[:8]}, com a integração pendente. Nenhuma sessão nova.")
            return 0
        if resume:
            print("\n".join(preview))
            return 0
        known = opening_backlog()
        tasks = effective(known)
        if parallel:
            if selected is not None:
                validate_selection(tasks, selected)
                execution.require_free(selected[:maximum])
            print("\n".join(together.describe(known, selected, maximum, parallel, workflows)))
            return 0
        if selected is not None:
            validate_selection(tasks, selected)
            execution.require_free(selected[:maximum])
            print(f"Sequência selecionada: {', '.join(selected[:maximum])}")
            by_id = {task.id: task for task in tasks}
            for task_id in selected[:maximum]:
                print("\n".join(described(by_id[task_id])))
            return 0
        task = eligible_task(tasks)
        execution.require_free([task.id] if task else [])
        print(f"Próxima tarefa elegível: {task.id}" if task else "Nenhuma tarefa elegível.")
        if task:
            print("\n".join(described(task)))
        return 0
    if delivery is None:
        raise HarnessError("A execução exige agentes resolvidos.", CONFIGURATION)
    if not shutil.which("git"):
        raise RuntimeError("Git não encontrado no PATH.")
    delivery.check()
    if resume and resume["cycle"]["started"] < maximum:
        # Before the checkout changes. Flow checks the resumed task itself.
        check_profiles([task for task in candidates(backlog_at(root, "HEAD"), resume["cycle"]["queue"])
                        if task.id != resumed.id])
    if prepare_resume is not None:
        prepare_resume(role)

    tasks = backlog(record["id"]) if resume else opening_backlog()
    existing_wait = [task.id for task in tasks if task.awaits_person]
    if existing_wait:
        print(f"Aguardando intervenção humana: {', '.join(existing_wait)}.", flush=True)
    queue = list(selected or ())
    waiting: list[str] = []
    skipped: list[str] = []
    recommended: list[str] = []
    index = 0

    def verified_result(task_id: str, known: list[Task], before: str) -> tuple[Task, str]:
        """Verify the delivery against the backlog of its initial commit."""
        updated = backlog()
        current = next((item for item in updated if item.id == task_id), None)
        if current is None or current.state not in {"DONE", "BLOCKED"}:
            state = current.state if current else None
            raise DeliveryError(f"{task_id} terminou como {state!r}; corrigir ou tratar bloqueio. Parado.")
        after = git(root, "rev-parse", "HEAD")
        verify_delivery(root, task_id, before, after)
        check_clean_git(root)
        check_backlog(known, updated, task_id, current.state == "DONE")
        return current, after

    def received(task_id: str, known: list[Task], document: dict | None) -> list[Task]:
        """The backlog of the source that entered after the plan, when there is one, or else the known one."""
        recorded = (execution.document or document or {}).get("task", {})
        stages = recorded.get("roles") if recorded.get("id") == task_id else None
        if stages and stages[0]["role"] == PLANNER and stages[0]["handoff"]:
            if found := plan_update(root, task_id, stages[0]["handoff"], execution.refs):
                return backlog_at(root, found[1])
        return known

    def finish(task: Task, known: list[Task], before: str, document: dict | None = None,
               verified: tuple[Task, str] | None = None) -> None:
        """Verify and, in a worktree, integrate. A rejected integration delivers a correction and verifies it again."""
        task_id = task.id
        known = received(task_id, known, document)
        current, after = verified or verified_result(task_id, known, before)
        while True:
            if current.state == "BLOCKED":
                waiting.extend(pending_entries(current))
                recommended.extend(recommendation(root, task_id, before, after))
                if document and not execution.document:
                    execution.adopt(document)
                    records.begin(task_id, execution.document, document)
                    execution.wait()
                execution.conclude(HUMAN_WAIT, after)
                records.task_end(telemetry.HUMAN_WAIT, after)
                print(f"{task_id}: aguardando intervenção humana; commit {after[:8]} verificado.", flush=True)
                return
            if execution.document:
                git(root, "update-ref", completed_ref(task_id, execution.refs), after)
            final = after
            if not integration or not execution.document:
                break
            result = integrate(task_id)
            if not isinstance(result, Rejection):
                final = result
                break
            correct(task, result)
            # The update brought what a person changed in the source, so the correction is judged against it.
            current, after = verified_result(task_id, backlog_at(root, result.source), before)
        waiting.extend(pending_entries(current))
        recommended.extend(recommendation(root, task_id, before, after))
        execution.conclude(DONE, final)
        records.task_end(telemetry.DONE, final, acceptance_pending=current.acceptance == PENDING)
        entered = f" e integrado em {integration.source}" if integration else ""
        print(f"{task_id}: DONE, commit local {final[:8]} verificado{entered}. Contexto encerrado.", flush=True)

    def integrate(task_id: str) -> str | Rejection:
        def verify(source: str, head: str) -> None:
            updated = parse_tasks(git(root, "show", f"{head}:{BACKLOG}"))
            check_records(updated, task_file.parent)
            check_backlog(backlog_at(root, source), updated, task_id, True)

        stages = execution.document["task"]["roles"]
        used = together.borrowed(integration.common, integration.record, stages)
        for other, paths in used.items():
            print(f"{task_id}: arquivos fora do plano em uso por {other}: {', '.join(paths)}.", flush=True)
        result = integration.integrate(stages[-1]["handoff"], verify)
        rejected = isinstance(result, Rejection)
        records.integration(("conflict" if result.conflicts else "gates") if rejected else "entered",
                            list(result.conflicts) if rejected else [],
                            sorted({path for paths in used.values() for path in paths}))
        return result

    def correct(task: Task, rejection: Rejection) -> None:
        """Spend a correction on a rejected integration and reopen the delivery from the record of the execution."""
        recorded = execution.document["task"]
        left = recorded["corrections_left"]
        if not left:
            cause = f"conflitos em {', '.join(rejection.conflicts)}" if rejection.conflicts else "gates reprovados"
            raise NoProgress(f"{task.id}: integração recusada ({cause}) sem correção disponível. A branch "
                             f"{integration.source} não mudou. Parado.")
        total = recorded.get("workflow", {}).get("corrections", MAX_CORRECTIONS)
        integration.reject(rejection)
        records.correction(total - left + 1, 0, rejection.review)
        delivery.failed_tests = rejection.failed
        print(f"{task.id}: integração recusada; correção dirigida ao developer.", flush=True)
        delivery.resume(task, execution.load())

    concluded_head = None
    if resume:
        cycle = resume["cycle"]
        index, queue = cycle["started"], list(cycle["queue"] or ())
        cycle_backlog = backlog_at(root, cycle["base"])
        # A worktree also reads what other executions brought to the source branch, which is not of this cycle.
        own = [task for task in tasks if not integration or task.id == resumed.id]
        waiting = [] if approved else earlier_entries(cycle_backlog, own, None if concluded else resumed.id)
        # The recommendations of the tasks that the interrupted cycle ended, rebuilt from Git like the waits.
        states = {task.id: task.state for task in cycle_backlog}
        for task in own:
            if (task.id != resumed.id or concluded) and task.state in ("DONE", "BLOCKED") \
                    and task.state != states.get(task.id):
                recommended.extend(recommendation(root, task.id, cycle["base"], git(root, "rev-parse", "HEAD")))
        by_id = {task.id: task for task in effective(tasks)}
        # Selected tasks that left the queue without being done were skipped for their dependencies.
        for task_id in (selected or [])[:len(selected or []) - len(queue)]:
            item = by_id.get(task_id)
            if task_id != resumed.id and item and item.state == "TODO":
                skipped.append(f"{task_id} (depende de {', '.join(unmet(item, by_id))})")
        if concluded:
            if record["stage"] == HUMAN_WAIT:
                _, concluded_head = verified_result(resumed.id, received(resumed.id, initial, resume), record["base"])
            else:
                concluded_head = git(root, "rev-parse", "HEAD")
            print(f"{resumed.id}: encerrada antes da interrupção.", flush=True)
        elif approved:
            print(f"\n[{index}/{maximum}] {resumed.id} · integração pendente", flush=True)
            execution.adopt(resume)
            records.begin(resumed.id, execution.document, resume)
            current = next(task for task in backlog_at(root, approved) if task.id == resumed.id)
            finish(resumed, initial, record["base"], resume, (current, approved))
        else:
            print(f"\n[{index}/{maximum}] {resumed.id} · retomada", flush=True)
            delivery.resume(resumed, resume)
            finish(resumed, initial, record["base"], resume)
    elif selected is not None:
        validate_selection(effective(tasks), selected)
        execution.require_free(selected)
    if not resume:
        check_profiles(candidates(tasks, selected))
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
        tasks = backlog()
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
                skipped.append(f"{task.id} (depende de {', '.join(missing)})")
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
        profile = workflows[name]
        workflow = profiles.record(name, profile, origin, reason)
        if hasattr(delivery, "check_profile"):
            delivery.check_profile(workflow)
        agents = ({role: agent.described() for role, agent in agents_of(name).items()}
                  if agents_of else None)
        execution.begin(task.id, before, profile["roles"][0], selection=selected,
                        queue=None if selected is None else list(queue), limit=maximum, started=index,
                        corrections=profile["corrections"], workflow=workflow, agents=agents)
        records.begin(task.id, execution.document, workflow=workflow)
        delivery(task)
        finish(task, tasks, before)
    if concluded_head is not None:
        execution.finish_concluded(resume, concluded_head)
    if waiting or skipped or recommended:
        clause = f"; perfis recomendados: {', '.join(recommended)}" if recommended else ""
        print(f"Pendências: aguardam ação humana: {', '.join(waiting) or 'nenhuma'}; "
              f"dependências: {', '.join(skipped) or 'nenhuma'}{clause}.")
        records.finish(2)
        return 2
    print("Ciclo concluído. Revise os commits antes de continuar.")
    records.finish(0)
    return 0
