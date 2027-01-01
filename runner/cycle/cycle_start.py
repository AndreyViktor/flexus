"""Start of a cycle: its records, what the project must satisfy, the agents and the delivery that the cycle runs.

The commands call the steps in order, after checking the lock and the active version.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Callable

from flexus_config.configuration import resolve_config
from providers import resolve_agents
from runner import executions, parallel, unnoticed
from runner.context.pinned_prompt import Instructions, PinnedPrompt
from runner.cycle import cycle
from runner.cycle.checkouts import require_commit
from runner.cycle.cycle_agents import (accept_configuration, announced_agents, check_consumer, new_facts, read_settings,
                                       recorded_profile, resumed_facts)
from runner.cycle.cycle_gates import CycleGates
from runner.cycle.cycle_resume import Preparation, Stop, recorded_stop, resumed_target
from runner.cycle.options import (Choice, describe_package, describe_recoveries, package_choice, recovery_limit,
                                  resumption_limit)
from runner.delivery.delivery import Delivery
from runner.gates import code_limits, gates
from runner.install import data_folder
from runner.machine import integration, scheduler, state
from runner.records import notices, telemetry


@dataclass(frozen=True)
class Resolved:
    """The configuration of the cycle. Without agents, a preview only shows and checks the profiles."""
    settings: dict
    recoveries: int
    execution: state.Execution
    profile: str | None = None
    agents: dict | None = None


class CycleStart:
    """Entry is the script of the commands. An experiment runs in a disposable repository.

    The records go to the project, or to the development when the cycle is an experiment.
    """

    def __init__(self, worktrees, revision: str, args: argparse.Namespace, target, schedule: cycle.Schedule | None,
                 experiment: bool, entry: Path) -> None:
        self.worktrees, self.revision, self.args = worktrees, revision, args
        self.target, self.schedule, self.experiment, self.entry = target, schedule, experiment, entry
        # Read once, before any session, from a place that no delivery writes.
        policy = notices.load((target.root, target.project, target.common, worktrees.development, worktrees.common,
                               worktrees.runtime, entry.parents[1]))
        print(f"Notificações: {policy or 'desligadas'}.", flush=True)
        directory = (worktrees.common if experiment else target.common) / telemetry.DIRECTORY
        self.notifier = (notices.Notices(policy, directory, target.project.name, scheduled=schedule is not None)
                         if policy and not args.dry_run else None)
        # One per process, created before the pending request so that its application is recorded too.
        self.records = (telemetry.Telemetry(directory, observer=self.notifier and self.notifier.observe)
                        if not args.dry_run else telemetry.Telemetry())
        # A preview of --worktree belongs to no execution yet, so every one of them may keep its task.
        self.claims = executions.Claims(target.common, None if (args.worktree or args.parallel) and args.dry_run
                                        else target.execution or executions.PRINCIPAL)
        self.recorded = state.Execution(target.home / state.DIRECTORY, settled=self.records.request)
        # The execution in a worktree, the only one that integrates its task into the source branch.
        self.isolated: executions.Record | None = None
        self.stop: Stop | None = None

    @property
    def document(self) -> dict | None:
        """The recorded execution that a resumption continues."""
        return self.stop.document if self.stop else None

    def attend_request(self) -> None:
        if not self.args.dry_run:
            self.recorded.apply_request()
        elif request := self.recorded.requested():
            print(f"Pedido pendente: {request['action']}. A execução sem --dry-run o aplica primeiro.", flush=True)

    def decide(self) -> dict | None:
        """What the schedule does now. Only after the pending request. A later one is attended before the session."""
        return self.schedule.decide(self.recorded.load(),
                                    telemetry.Events(self.target.common / telemetry.DIRECTORY),
                                    self.notifier and self.notifier.decided)

    def require_ready(self) -> None:
        """Refuse a new cycle over a paused execution, an incompatible consumer or a commit that is not HEAD."""
        args, target = self.args, self.target
        if not args.resume:
            cycle.refuse_paused(self.recorded)
            if args.project_dir:
                check_consumer(self.worktrees, self.revision, resolve_config(target.root))
                if not args.dry_run:
                    require_commit(target.root, target.base)
        if self.experiment:
            require_commit(target.root, target.base)
        if target.execution and target.execution != executions.PRINCIPAL:
            integration.require_git()
            self.isolated = executions.find(target.common, target.execution)

    def locate_stop(self) -> None:
        """Read the execution that a resumption continues. Its consumer keeps the initial commit of the cycle."""
        if not self.args.resume:
            return
        document = cycle.recorded_execution(self.recorded, early=self.args.now)
        self.target = resumed_target(self.target, self.revision, document)
        state.require_idle(document, "Retomada recusada")
        if self.isolated and not self.args.dry_run:
            integration.complete(self.target.root, document, self.claims.refs)
        self.stop = recorded_stop(self.target, document, self.claims.refs, bool(self.isolated))

    def announce(self, choice: Choice) -> None:
        print(f"Runtime: {self.revision} · Desenvolvimento: {self.target.root}", flush=True)
        if self.stop:
            # These limits do come from the record, so the person who resumes sees them.
            print(f"Ciclo registrado: {', '.join(choice.selected) if choice.selected else 'ordem do backlog'} · "
                  f"limite {choice.maximum} · recuperações {choice.recoveries}", flush=True)

    def reserved_files(self) -> parallel.Files | None:
        """Only an execution of run --parallel waits for files and receives the source after its plan."""
        files = parallel.Files(self.target.common, self.isolated) if self.isolated else None
        return files if files and files.reserved else None

    def resolve(self, choice: Choice, observe: Callable[[str], None] | None) -> Resolved:
        """Resolved once, so a delivery cannot change the agents of the sessions that follow it."""
        args = self.args
        settings = read_settings(self.worktrees, self.revision, self.target, self.stop, self.experiment)
        recoveries, origin = recovery_limit(args, self.document, settings, self.target.root)
        automatic = resumption_limit(args, self.document, settings)
        package, package_origin = package_choice(args, self.document, settings, self.target.root)
        if choice.harness or self.stop or not args.dry_run:
            profile = recorded_profile(self.stop)
            agents = announced_agents(settings, choice.harness, profile)
            execution = self._execution(agents, choice.authorizations(recoveries), automatic, package)
            resolved = Resolved(settings, recoveries, execution, profile, agents)
            if not args.dry_run:
                self._open_records(choice, observe)
        else:
            resolved = Resolved(settings, recoveries,
                                state.Execution(self.target.home / state.DIRECTORY, claims=self.claims))
        print(describe_recoveries(recoveries, origin, settings["workflows"]), flush=True)
        print(describe_package(package, package_origin), flush=True)
        self._announce_automatic(automatic, choice.harness)
        return resolved

    def _execution(self, agents: dict, authorizations: dict, automatic: int, package: bool) -> state.Execution:
        """The execution that the cycle records, with the facts that stay the same until its end."""
        root, schedule = self.target.root, self.schedule
        described = {role: agent.described() for role, agent in agents.items()}
        if self.stop:
            accepted = accept_configuration(root, self.document, described, self.args.accept_config,
                                            self.claims.refs)
            if accepted:
                self.records.configuration(*accepted)
            facts = resumed_facts(self.document, authorizations, bool(schedule))
        else:
            facts = new_facts(root, self.revision, self.args, authorizations, automatic, package)
        return state.Execution(self.target.home / state.DIRECTORY, facts, described,
                               schedule.adopt if schedule else None, settled=self.records.request, claims=self.claims)

    def _open_records(self, choice: Choice, observe: Callable[[str], None] | None) -> None:
        if choice.logs:
            self.records.logging()
        if observe:
            observe(self.records.name)

    def _announce_automatic(self, automatic: int, harness: str | None) -> None:
        print(f"Retomadas automáticas: {f'até {automatic} no ciclo' if automatic else 'desligadas'}.", flush=True)
        if automatic and not self.schedule:
            worktrees = self.worktrees
            # The job belongs to the stable runtime. The worker of a consumer runs from the worktree of its version.
            stable = data_folder.stable(worktrees.development, worktrees.common)
            script = stable / self.entry.relative_to(self.entry.parents[1])
            for line in scheduler.advice(worktrees.development, script, harness):
                print(line, flush=True)

    def run(self, choice: Choice, resolved: Resolved, files: parallel.Files | None, pinned: gates.Catalog,
            instructions: Instructions) -> int:
        args, target, execution, records = self.args, self.target, resolved.execution, self.records
        checks = CycleGates(self.worktrees, self.revision, target, pinned, records, execution, self.document,
                            self.claims.refs, dry_run=args.dry_run, experiment=self.experiment)
        integrated = (integration.Integration(self.isolated, target.common, execution, checks.check_with_gates, records)
                      if self.isolated else None)
        delivery = prepare = None
        if resolved.agents is not None:
            delivery = self._delivery(choice, resolved, checks, instructions,
                                      after_plan(files, integrated, execution, records) if files else None)
            prepare = self._preparation(choice, resolved)
        with records, execution:
            try:
                return cycle.run(target.root, choice.maximum, args.dry_run, choice.selected, delivery=delivery,
                                 check_clean_git=checks.check_with_gates, execution=execution, resume=self.document,
                                 check_base=checks.check_base if target.consumer or self.experiment else None,
                                 prepare_resume=prepare, records=records, workflows=resolved.settings["workflows"],
                                 integration=integrated, parallel=None if args.resume else args.parallel)
            except gates.GateError as exc:
                self._keep_exceeded(exc, execution)
                raise

    def _delivery(self, choice: Choice, resolved: Resolved, checks: CycleGates, instructions: Instructions,
                  follow: Callable[[set[str], str], None] | None) -> Delivery:
        target, settings = self.target, resolved.settings
        required = ", ".join(gate.id for gate in checks.pinned.gates if gate.required and "task" in gate.stages)
        prompt = PinnedPrompt(self.worktrees, self.revision, target, self.entry, required, instructions,
                              resolved.execution, self.document)
        # Only Flexus: a consumer does not say how to run one test, and running its own otherwise may have effects.
        search = (None if target.consumer or self.experiment
                  else unnoticed.Finder(target.root, checks.gate_turn))
        judged = any(gate.verifier == "code-limits" for gate in checks.pinned.gates)
        return Delivery(target.root, resolved.agents, prompt, checks.check_with_gates, checks.confirm_red,
                        recoveries=resolved.recoveries, allow_overage=choice.overage, records=self.records,
                        execution=resolved.execution, lease=self.args.lease, workflows=settings["workflows"],
                        check_feature=checks.check_feature,
                        agents_of=cache(lambda name: resolve_agents(settings, choice.harness, name)),
                        after_plan=follow,
                        unnoticed=code_limits.reviewed(target.root, judged, search))

    def _preparation(self, choice: Choice, resolved: Resolved) -> Preparation | None:
        if not self.stop:
            return None
        return Preparation(self.target, self.revision, self.stop, resolved.execution, choice.harness,
                           resolved.profile, resolved.agents, self.args.confirm_partial, self.args.dry_run)

    def _keep_exceeded(self, error: gates.GateError, execution: state.Execution) -> None:
        """A second excess before a resumption adopts, as in a human wait, keeps its gates and spends a scheduled unit.

        So tick stops at the limit instead of repeating without end.
        """
        if error.exceeded and self.stop and execution.document is None and not self.args.dry_run:
            self.records.save(self.document["task"]["id"])
            if self.schedule:
                execution.spend()
                self.schedule.spend()


def after_plan(files: parallel.Files, integrated: integration.Integration, execution: state.Execution,
               records: telemetry.Telemetry) -> Callable[[set[str], str], None]:
    def follow(planned: set[str], plan: str) -> None:
        files.wait(planned, execution.attend, records.files_wait, records.files_waiting)
        integrated.refresh(plan)

    return follow
