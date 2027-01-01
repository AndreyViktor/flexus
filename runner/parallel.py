"""Choose what run --parallel executes together and keep the files that the plan of each execution reserved.

Two moments decide. Before a task opens: dependencies, separations of a person and profiles without a plan. After the
plan: files in common, kept in files.json of each execution. Null means planning, which blocks nobody, a list means in
use until the execution ends, and no file means an execution without this proof, which blocks everybody.
"""
from __future__ import annotations

from dataclasses import replace
import json
import time
from pathlib import PurePosixPath

from providers.contract import Waiting
from runner import executions
from runner.cycle.backlog import BASELINE, Task, effective
from runner.delivery.outcomes import DeliveryError
from runner.delivery.roles import DEVELOPER, HANDOFFS, PLANNER, changes
from runner.machine import state, tracking
from runner.machine.limits import POLL
from runner.records import moments
from flexus_config import workflows as profiles


def linked(tasks: list[Task], first: str, second: str) -> bool:
    """Whether one task depends on the other, directly or not, also through tasks already DONE."""
    by_id = {task.id: task for task in tasks}

    def reaches(start: str, goal: str) -> bool:
        pending, seen = [start], set()
        while pending:
            task = by_id.get(pending.pop())
            for dependency in task.dependencies if task else ():
                if dependency == goal:
                    return True
                if dependency not in seen:
                    seen.add(dependency)
                    pending.append(dependency)
        return False

    return reaches(first, second) or reaches(second, first)


def obstacle(tasks: list[Task], task_id: str, other_id: str, workflows: dict) -> str | None:
    """Why the two tasks cannot be open together, as far as the backlog and the profiles tell."""
    by_id = {task.id: task for task in tasks}
    if linked(tasks, task_id, other_id):
        return f"ligada por dependência a {other_id}"
    for one, two in ((task_id, other_id), (other_id, task_id)):
        for target, reason in by_id[one].separations if one in by_id else ():
            if target == two:
                return f"separada de {other_id} · {reason}"
    for one in (task_id, other_id):
        if one in by_id and PLANNER not in workflows[profiles.selected(by_id[one])[0]]["roles"]:
            return f"{one} tem um perfil sem {PLANNER} e executa sozinha"
    return None


def _eligible(ready: list[Task], task_id: str) -> bool:
    """The rule of the phase A selection, applied to one task."""
    alone = [item if item.id == task_id or item.state != "TODO" else replace(item, state="DEFERRED") for item in ready]
    return BASELINE["eligible_task"](alone) is not None


def candidates(tasks: list[Task], selected: list[str] | None, tried: set[str]) -> list[str]:
    """Eligible tasks not opened yet, in the order of the selection or of the backlog."""
    ready = effective(tasks)
    known = {task.id for task in ready}
    order = selected if selected is not None else [task.id for task in ready]
    return [task_id for task_id in order if task_id in known and task_id not in tried and _eligible(ready, task_id)]


def following(tasks: list[Task], selected: list[str] | None, tried: set[str], running: list[str],
              workflows: dict) -> str | None:
    """The next task that can open beside the running ones."""
    return next((task_id for task_id in candidates(tasks, selected, tried)
                 if not any(obstacle(tasks, task_id, other, workflows) for other in running)), None)


def describe(tasks: list[Task], selected: list[str] | None, maximum: int, limit: int, workflows: dict) -> list[str]:
    """The groups that a run is expected to open, assuming that every task ends DONE, and why the others wait."""
    current, tried, groups, reasons = list(tasks), set(), [], {}
    while len(tried) < maximum:
        group: list[str] = []
        while len(group) < limit and len(tried) < maximum:
            task_id = following(current, selected, tried, group, workflows)
            if task_id is None:
                break
            group.append(task_id)
            tried.add(task_id)
        if not group:
            break
        for task_id in candidates(current, selected, tried):
            found = (obstacle(current, task_id, other, workflows) for other in group)
            reasons.setdefault(task_id, next(filter(None, found), f"limite de {limit} tarefa(s) ao mesmo tempo"))
        groups.append(group)
        current = [replace(task, state="DONE") if task.id in group else task for task in current]
    by_id = {task.id: task for task in tasks}
    earlier: set[str] = set()
    for group in groups:
        for task_id in group:
            waited = [dependency for dependency in by_id[task_id].dependencies if dependency in earlier]
            if waited:
                reasons[task_id] = f"depende de {', '.join(waited)}"
        earlier.update(group)
    return [*(f"Grupo {number}: {', '.join(group)}" for number, group in enumerate(groups, 1)),
            *(f"{task_id} em série: {reasons[task_id]}" for group in groups for task_id in group if task_id in reasons),
            "Arquivos em comum só são conhecidos depois dos planos, e quem os divide executa em série."]


def overlap(own: list[str], other: list[str]) -> list[str]:
    """Own paths that the other list also uses: the same path, or a folder of one that holds the other."""
    def parts(path: str) -> tuple[str, ...]:
        return PurePosixPath(path).parts

    used = [parts(path) for path in other if path not in tracking.DOCUMENTS]
    return sorted(path for path in own if path not in tracking.DOCUMENTS
                  and any(parts(path)[:len(item)] == item[:len(parts(path))] for item in used))


def others(common, own: str) -> list[tuple]:
    """The other executions in worktrees that have not ended, each with its list, null or no file at all."""
    found = []
    for record in executions.records(common):
        if record.id == own or record.closed:
            continue
        try:
            if not executions._open(record.directory):
                continue
        except state.StateError:
            pass
        found.append((record, *_read(record.directory)))
    return found


def _read(directory) -> tuple[bool, list[str] | None]:
    """Whether the execution has files.json and its list."""
    try:
        return True, json.loads((directory / executions.FILES).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False, None


def require_compatible(common) -> None:
    """Refuse to start beside an execution whose files are unknown: it would block every task after its plan."""
    unknown = [record.id for record, known, _ in others(common, "") if not known]
    if executions._open(common):
        unknown.insert(0, executions.PRINCIPAL)
    if unknown:
        raise RuntimeError(f"--parallel não começa com execução não encerrada e sem arquivos reservados: "
                           f"{', '.join(unknown)}. Continue ou cancele antes.")


class Files:
    """The reservation of the files of one execution of run --parallel."""

    def __init__(self, common, record: executions.Record):
        self.common = common
        self.record = record

    @property
    def reserved(self) -> bool:
        return _read(self.record.directory)[0]

    def _blocking(self, files: list[str]) -> list[tuple[executions.Record, list[str]]]:
        """The executions that use one of the files, or whose files are unknown. It runs with the mutex."""
        found = []
        for other, known, used in others(self.common, self.record.id):
            common_files = files if not known else overlap(files, used or [])
            if not known or common_files:
                found.append((other, common_files))
        return found

    def wait(self, planned: set[str], attend, record_wait, waiting=None) -> None:
        """Reserve the planned files, after waiting for every execution that uses one of them.

        An execution with a recorded list never waits again, so no wait is circular. Waiting is called once, when a wait
        begins, with the executions and the files that hold it.
        """
        if _read(self.record.directory)[1] is not None:
            return
        files = sorted(path for path in planned if path not in tracking.DOCUMENTS)
        task = self.record.task
        since, seen, holders, paths = None, None, set(), set()
        while True:
            with executions._mutex(self.common):
                blocking = self._blocking(files)
                if not blocking:
                    executions.keep_files(self.record.directory, files)
                    break
            for other, _ in blocking:
                self._require_running(other)
            names = ", ".join(f"{other.task} ({other.id})" for other, _ in blocking)
            holders.update(other.id for other, _ in blocking)
            paths.update(path for _, found in blocking for path in found)
            if names != seen:
                seen = names
                print(f"{task}: aguardando {names} por arquivos em comum: "
                      f"{', '.join(sorted(paths)) or 'arquivos desconhecidos'}.", flush=True)
            if since is None:
                since = moments.now(), time.monotonic()
                if waiting:
                    waiting(sorted(holders), sorted(paths))
            attend()
            time.sleep(POLL)
        if since:
            record_wait(sorted(holders), sorted(paths), since[0], time.monotonic() - since[1])

    def _require_running(self, other: executions.Record) -> None:
        """Stop, resumable, instead of waiting for an execution that no process runs."""
        if executions._locked(other.directory):
            return
        document = executions._load(other.directory)
        if not document or document["state"] in state.ENDED:
            return
        message = (f"{self.record.task}: espera por arquivos em comum: a execução {other.id}, de {other.task}, está "
                   f"parada ({document['state']}).")
        if document["state"] in state.WAITING.values():
            wait = document["wait"]
            raise Waiting(f"{message} As duas continuam depois dessa espera.", wait["cause"], wait["provider"],
                          wait["resumes_at"], wait["count"])
        raise DeliveryError(f"{message} Continue com run --resume --execution {other.id} ou encerre com cancel "
                            "--execution, e depois retome esta.")


def borrowed(common, record: executions.Record, stages: list[dict]) -> dict[str, list[str]]:
    """Files that the developer changed outside the plan and that another open execution reserved, by execution."""
    root = record.worktree
    if not stages or stages[0]["role"] != PLANNER:
        return {}
    plan = json.loads((root / stages[0]["handoff"]).read_text(encoding="utf-8"))
    planned = [item["path"] for item in plan.get("files", ())]
    changed = {path for stage in stages if stage["role"] == DEVELOPER and stage["commit"]
               for path in changes(root, stage["base"], stage["commit"])}
    outside = sorted(path for path in changed - set(overlap(list(changed), planned))
                     if not path.startswith(f"{HANDOFFS}/"))
    found = {}
    for other, _, used in others(common, record.id):
        if shared := overlap(outside, used or []):
            found[f"{other.task} ({other.id})"] = shared
    return found
