"""Gates of a cycle: the rounds over each commit, the RED and the reuse of what already passed."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from runner.cycle import reading
from runner.cycle.checkouts import git, require_commit
from runner.cycle.refs import compared_base
from runner.gates import gates, reuse
from runner.machine import limits
from runner.machine.state import Execution
from runner.records.telemetry import Telemetry


def gate_context(root: Path, trusted: str | None, previous: str | None,
                 initial: str | None = None) -> gates.Context:
    """Compare the project with the previous commit. Trusted is the commit whose profiles remain applicable."""
    empty = git(root, "hash-object", "-t", "tree", "/dev/null")
    return gates.Context(root, previous or empty, gates.profiles_since(root, trusted or empty),
                         initial=initial)


def run_gates(root: Path, revision: str, stage: str, selected: gates.Catalog,
              *, trusted: str | None = None, previous: str | None = None,
              capture: gates.Capture | None = None, report: Callable | None = None,
              reuse: Callable | None = None, turn: gates.Turn | None = None,
              opened: Callable | None = None, ended: Callable | None = None,
              begun: Callable | None = None, repeat: bool = False, initial: str | None = None) -> None:
    require_commit(root, revision)
    context = gate_context(root, trusted, previous, initial)
    print(f"Gates da etapa {stage} em {revision[:12]}", flush=True)
    results = gates.execute(context, stage, selected, capture, report, reuse, turn, opened, ended, begun, repeat)
    gates.conclude(results, stage)
    require_commit(root, revision)


@dataclass
class CycleGates:
    """Worktrees and target are those of the script. Document is the recorded execution that a resumption continues.

    Refs is the prefix of the refs of an execution in a worktree. Experiment is a cycle in a disposable repository.
    """
    worktrees: object
    revision: str
    target: object
    pinned: gates.Catalog
    records: Telemetry
    execution: Execution
    document: dict | None = None
    refs: str | None = None
    dry_run: bool = False
    experiment: bool = False
    verified_head: str = field(init=False)
    verified_feature: str | None = field(init=False, default=None)

    def __post_init__(self) -> None:
        self.verified_head = self.target.base

    def gate_turn(self, stage: str, commit: str) -> gates.Turn | None:
        """The turn of a round of gates among the executions of the machine. A dry run takes none."""
        if self.dry_run:
            return None
        return lambda: limits.gate_turn(self.worktrees.common,
                                        lambda since, seconds: self.records.gate_wait(stage, commit, since, seconds),
                                        lambda: self.records.gates_waiting(stage, commit))

    def confirm_red(self, red: dict) -> None:
        self.worktrees.require_active(self.revision)
        root, records = self.target.root, self.records
        head = git(root, "rev-parse", "HEAD")

        def opened(names: list[str], reused: list[tuple[str, str]]) -> None:
            # The only gate of a RED starts as the round opens.
            records.gates_open("task", head, True, names, reused)
            records.gate_start("task", head, red["gate"])

        gates.confirm_failure(gate_context(root, self.target.base, self.verified_head), "task", self.pinned,
                              red["gate"], (red["test"], red["cause"]), records.log,
                              lambda result, confirmed: records.red("task", head, result, confirmed),
                              self.gate_turn("task", head), opened, repeat=self._before_session)
        self.worktrees.require_active(self.revision)

    def check_with_gates(self, root: Path) -> None:
        head = self._clean_head(root)
        if head != self.verified_head:
            # An update of the source branch joins two changes, so only a PASS of this same commit counts for it.
            merged = len(git(root, "rev-list", "--parents", "-n", "1", head).split()) > 2
            environment = reuse.environment()
            self._round(root, head, "task", environment,
                        lambda: self._reuse_pass(root, environment, head if merged else None),
                        previous=self.verified_head, repeat=self._before_session, initial=self._reference(root))
            self.worktrees.require_active(self.revision)
            self.verified_head = head

    def check_feature(self, root: Path) -> None:
        """The feature stage of a profile that requires it, on the commit that already passed the task stage."""
        head = self._clean_head(root)
        if head != self.verified_feature:
            environment, before = reuse.environment(), self._before_session
            self._round(root, head, "feature", environment,
                        (lambda: self._reuse_pass(root, environment, head)) if before else None,
                        previous=self.target.base, repeat=before)
            self.worktrees.require_active(self.revision)
            self.verified_feature = head

    def check_base(self) -> None:
        # A consumer commit is not validated by a promotion, so it must pass before any session starts.
        environment = reuse.environment()
        self._round(self.target.root, self.target.base, "task", environment,
                    lambda: self._reuse_pass(self.target.root, environment), previous=self.target.base, repeat=True)

    @property
    def _before_session(self) -> bool:
        """Whether this process has opened no session, so a round judges no delivery of its own."""
        return self.execution.document is None or not any(event["event"] == "session" for event in self.records.events)

    def _clean_head(self, root: Path) -> str:
        state = reading.clean_checkout(root)
        self.worktrees.require_active(self.revision)
        if state.branch == "HEAD":
            raise RuntimeError(f"Valide o HEAD de uma branch em {root}.")
        return state.head

    def _round(self, root: Path, commit: str, stage: str, environment: str, reusable: Callable | None, *,
               previous: str, repeat: bool, initial: str | None = None) -> None:
        """Run the gates of a stage on a commit, recording each of them while the round runs."""
        records = self.records
        run_gates(root, commit, stage, self.pinned, trusted=self.target.base, previous=previous,
                  capture=records.log, report=self._report(stage, commit, environment), reuse=reusable,
                  turn=self.gate_turn(stage, commit), repeat=repeat, initial=initial,
                  opened=lambda names, reused: records.gates_open(stage, commit, False, names, reused),
                  begun=lambda name: records.gate_start(stage, commit, name),
                  ended=lambda name, status, seconds, tests: records.gate_provisional(stage, commit, name, status,
                                                                                      seconds, tests))

    def _report(self, stage: str, commit: str, environment: str) -> Callable[[gates.Result], None]:
        return lambda result: self.records.gate(
            stage, commit, result, getattr(self.pinned.waivers.get(result.gate.id), "expires", None),
            reuse.definition(result.gate, self.revision, environment))

    def _task(self) -> dict:
        return (self.execution.document or self.document or {}).get("task") or {}

    def _reference(self, root: Path) -> str | None:
        """Commit that the limits of the code compare with, or None before the first task."""
        task = self._task()
        return compared_base(root, task["id"], task["base"], self.refs) if task else None

    def _reuse_pass(self, root: Path, environment: str, only: str | None = None) -> Callable | None:
        """Only restricts the wider list of the case to the passes of one commit."""
        before = self._before_session
        recorded = None
        if before:
            # An experiment measures its own runs. An unreadable record could hide the last result, so all run.
            if self.experiment or (recorded := reuse.recorded_gates(self.target.common, self.records.events)) is None:
                return None
        wider = self._wider_passes(root, recorded)
        if wider is None:
            return None
        events, changeable = wider
        if only:
            events = [event for event in events if event.get("commit") == only]

        def decide(gate: gates.Gate) -> str | None:
            signature = reuse.definition(gate, self.revision, environment)
            if before:
                return reuse.before_session(root, gate, signature, recorded, events, *changeable)
            return reuse.last_pass(root, gate, signature, events, *changeable)

        return decide

    def _wider_passes(self, root: Path, recorded: list[dict] | None) -> tuple[list[dict], tuple] | None:
        """The events of the case, with the files and directories that may change since a PASS. None reuses nothing.

        Recorded are the results of every cycle, read only before a session.
        """
        task = self._task()
        if task.get("id"):
            files, directories = reuse.tracking_files(task["id"])
            # Before a session of Flexus, any task or cycle counts, since its planning documents are known.
            if recorded is not None and not self.target.consumer:
                return reuse.in_history(root, recorded), (files | reuse.PLANNING_FILES,
                                                          (*directories, *reuse.PLANNING_DIRECTORIES))
            events = reuse.cycle_events(self.target.common, self.records.events, bool(self.document))
            return reuse.task_passes(events, task["id"], task.get("attempt")), (files, directories)
        if recorded is None:
            return None
        # Only a new cycle of Flexus may start from another commit, since its planning documents are known.
        events = [] if self.document or self.target.consumer else recorded
        return events, (reuse.PLANNING_FILES, reuse.PLANNING_DIRECTORIES)
