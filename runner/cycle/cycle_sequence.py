"""Order of the tasks of a cycle: which one is next and what is recorded when it opens."""
from __future__ import annotations

from pathlib import Path
from typing import Callable

from runner.cycle.backlog import BASELINE, Task, effective
from runner.cycle.cycle_backlog import read_backlog, unmet
from runner.cycle.cycle_closing import Pending
from runner.cycle.cycle_profiles import CycleProfiles
from runner.cycle.reading import git
from runner.cycle.refs import cycle_ref
from runner.delivery.delivery import discard_confirmations, task_base_ref
from runner.machine.state import Execution
from runner.records.telemetry import Telemetry

eligible_task = BASELINE["eligible_task"]


class Sequence:
    """The tasks that a cycle opens, up to the maximum. Without selected ones, the order is that of the backlog."""

    def __init__(self, root: Path, maximum: int, selected: list[str] | None,
                 check_clean_git: Callable[[Path], None], execution: Execution, records: Telemetry,
                 profiles: CycleProfiles, pending: Pending):
        self.root = root
        self.maximum = maximum
        self.selected = selected
        self.check_clean_git = check_clean_git
        self.execution = execution
        self.records = records
        self.profiles = profiles
        self.pending = pending
        self.started = 0
        self.queue = list(selected or ())

    def restore(self, cycle: dict) -> None:
        """Continue from where the recorded cycle stopped."""
        self.started, self.queue = cycle["started"], list(cycle["queue"] or ())

    def next_task(self) -> tuple[Task, list[Task]] | None:
        """The task to open and the backlog that it starts from, or None at the end of the cycle."""
        while self.started < self.maximum:
            self.check_clean_git(self.root)
            tasks = read_backlog(self.root)
            ready = effective(tasks)
            if self.selected is None:
                task = eligible_task(ready)
                if task is None:
                    return None
                self.execution.require_free([task.id])
                return task, tasks
            if not self.queue:
                return None
            if task := self._take(ready):
                return task, tasks
        return None

    def _take(self, ready: list[Task]) -> Task | None:
        """Take the first task out of the queue. One with an unmet dependency is skipped."""
        task_id = self.queue.pop(0)
        by_id = {item.id: item for item in ready}
        task = by_id.get(task_id)
        if task is None or task.state != "TODO":
            raise RuntimeError(f"{task_id}: estado alterado inesperadamente durante o ciclo.")
        missing = unmet(task, by_id)
        if not missing:
            return task
        self.pending.skipped.append(f"{task.id} (depende de {', '.join(missing)})")
        print(f"{task.id}: aguardando dependências {', '.join(missing)}.", flush=True)
        self.execution.advance(self.queue)
        return None

    def open_task(self, task: Task) -> str:
        """Record the start of a task, in Git and then in the state. Return its initial commit."""
        execution = self.execution
        self.started += 1
        print(f"\n[{self.started}/{self.maximum}] {task.id}", flush=True)
        before = git(self.root, "rev-parse", "HEAD")
        if execution.directory:
            # Written before the state, so a record of this task finds here the commits that it cannot choose.
            if self.started == 1:
                git(self.root, "update-ref", cycle_ref(execution.refs), before)
            git(self.root, "update-ref", task_base_ref(task.id, execution.refs), before)
            discard_confirmations(self.root, task.id, execution.refs)
        workflow, agents = self.profiles.opened(task)
        execution.begin(task.id, before, workflow["roles"][0], selection=self.selected,
                        queue=None if self.selected is None else list(self.queue), limit=self.maximum,
                        started=self.started, corrections=workflow["corrections"], workflow=workflow, agents=agents)
        self.records.begin(task.id, execution.document, workflow=workflow)
        return before
