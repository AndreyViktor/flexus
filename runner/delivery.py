"""Deliver one task through separate role sessions joined by validated handoffs.

The Runner owns the order, the RED and GREEN executions and the limits. The meaning of a plan, a test or a review
belongs to the roles.
"""
from __future__ import annotations

from dataclasses import replace
import itertools
from pathlib import Path
from typing import Callable, Sequence

from flexus_config.configuration import ConfigError
from providers import Agent, HarnessError
from providers.contract import cause_of
from runner import telemetry
from runner.backlog import BASELINE, Task, parse_tasks
from runner.corrections import SECOND_DONE_NOTE, integration_correction, requested
from runner.gates import GateFailure, fingerprint
from runner.handoff_checks import (approval_state, backlog_state, check_declaration, check_development, check_findings,
                                   check_minimum_profile, check_plan, check_review, check_scope, check_state,
                                   check_tests, committed_handoff, second_approved)
from runner.handoffs import HANDOFF_VERSION, PLAN_WITH_FILES, plan_criteria, read_handoff, review_counts
from runner.outcomes import (DeliveryError, HumanWait, NoProgress, OverageNotAuthorized, PermissionDenied,
                             RecoverableError, ScopeViolation, _Reached, outcome, refused)
from runner.prompt import CLAIMS, FACTS, REQUIREMENT, failed_note, listed, one_line
from runner.prompt_facts import Known, requirement, unplanned
from runner.reading import clean_checkout, git
from runner.refs import (accepted_ref, completed_ref, discard_confirmations, plan_update, ref_at,
                         task_base_ref, update_commits)
from flexus_config import workflows as profiles
from flexus_config.workflows import MAX_RECOVERIES
from runner.reopening import check_backlog, check_stage, pending_work
from runner.resumption import (GATE_EVIDENCE, MAX_CORRECTIONS, RED_EVIDENCE, Resumption, check_record, concludes,
                               open_commits, rejections, repeated_evidence, transition)
from runner.roles import (BACKLOG, DEVELOPER, FINDINGS, PLANNER, REVIEWER, REVIEWERS, ROLES, SECOND_REVIEWER, TESTER, TEST_FILE,
                          TRACKING, altered_tests, changes, existing_tests, handoff_path)
from runner.session import open_session
from runner.stage_session import StageSession
from runner.state import DONE, HUMAN_WAIT, VERIFICATION, Execution
from runner.suspension import stop_or_wait

# The cycle and the tests import these from here, wherever each one is defined.
__all__ = ("BACKLOG", "CLAIMS", "Delivery", "DeliveryError", "FACTS", "Flow", "HANDOFF_VERSION", "MAX_CORRECTIONS",
           "MAX_RECOVERIES", "NoProgress", "PLANNER", "REQUIREMENT", "ROLES", "RecoverableError", "TEST_FILE", "TRACKING",
           "altered_tests", "completed_ref", "discard_confirmations", "failed_note", "open_session", "read_handoff",
           "ref_at", "task_base_ref")


def raised(agent: Agent, alias: str | None, effort: str | None) -> Agent:
    """The agent of an escalation step. An exact version has no alias, and only its effort changes."""
    return replace(agent, model=agent.harness.models[alias] if alias else agent.model, alias=alias, effort=effort)


class Delivery:
    """check_gates validates HEAD in the task stage. confirm_red proves the failure that a tester declared.

    Recoveries is the number of extra sessions that the operator authorized for each task. Without allow_overage,
    no session follows one that used paid extra usage, in this task or in the next ones.
    Agents_of resolves the agents of a profile by its name. Without it, every profile uses agents.
    """

    def __init__(self, root: Path, agents: dict[str, Agent], make_prompt: Callable[[Task, str, list[str]], str],
                 check_gates: Callable[[Path], None], confirm_red: Callable[[dict], None], *,
                 recoveries: int = 0, allow_overage: bool = False,
                 records: telemetry.Telemetry | None = None, execution: Execution | None = None, lease: int | None = None,
                 workflows: dict | None = None, check_feature: Callable[[Path], None] | None = None,
                 agents_of: Callable[[str], dict[str, Agent]] | None = None,
                 after_plan: Callable[[set[str], str], None] | None = None,
                 unnoticed: Callable[[str, str], list[str]] = lambda reference, commit: []):
        self.root = root
        # Lines of the changes that no test notices, from the reference and the commit of the developer.
        self.unnoticed = unnoticed
        # Reserves the planned files and brings the source branch, before the role that follows the plan.
        self.after_plan = after_plan
        # Validates HEAD in the feature stage, for a profile whose gates include it.
        self.check_feature = check_feature
        self.workflows = workflows if workflows is not None else profiles.defaults()
        self.lease = lease
        self.agents = agents
        self.agents_of = agents_of
        self.make_prompt = make_prompt
        self.check_gates = check_gates
        self.confirm_red = confirm_red
        self.recoveries = recoveries
        self.allow_overage = allow_overage
        self.records = records or telemetry.Telemetry()
        self.execution = execution or Execution()
        # What the gates that rejected the last integration named, for the developer who corrects it.
        self.failed_tests: str | None = None
        # A resumed cycle starts from what was recorded before the interruption.
        self.overage = self.execution.cycle.get("overage", False)

    def agents_for(self, profile: str) -> dict[str, Agent]:
        return self.agents_of(profile) if self.agents_of else self.agents

    def check_profile(self, profile: dict, resolved: dict[str, Agent] | None = None) -> None:
        """Refuse, before any session, a profile that its agents and these checks cannot deliver."""
        name = profile["name"]
        resolved = resolved or self.agents_for(name)
        if SECOND_REVIEWER in profile["roles"]:
            second, reviewer = resolved.get(SECOND_REVIEWER), resolved[REVIEWER]
            if second is None or (second.harness.name, second.model) == (reviewer.harness.name, reviewer.model):
                raise ConfigError(f"workflows.{name}.roles: {SECOND_REVIEWER} precisa de um agente com harness e "
                                  f"modelo diferentes dos de {REVIEWER}.")
        agents = {role: {"model": agent.alias, "effort": agent.effort} for role, agent in resolved.items()}
        profiles.check_escalation(name, profile, agents)
        for role, steps in profile.get("escalation", {}).items():
            agent = resolved[role]
            for step in steps:
                if "model" in step and step["model"] not in agent.harness.models:
                    raise ConfigError(f"workflows.{name}.escalation.{role}: o alias {step['model']} não está "
                                      f"disponível em {agent.harness.name}.")
                agent = raised(agent, step.get("model", agent.alias), step.get("effort", agent.effort))
                efforts = agent.harness.versions.get(agent.model)
                if agent.effort and efforts is not None and agent.effort not in efforts:
                    raise ConfigError(f"workflows.{name}.escalation.{role}: o modelo {agent.model} não aplica o "
                                      f"esforço {agent.effort}.")
        if "feature" in profile["gates"] and self.check_feature is None:
            raise ConfigError(f"workflows.{name}.gates: a etapa feature exige a verificação de feature do Runner.")

    def check(self) -> None:
        for harness in {agent.harness.name: agent.harness for agent in self.agents.values()}.values():
            harness.check()

    def check_profiles(self, workflows: list[dict]) -> None:
        """Check the profiles that a cycle may run and the harnesses that only they use. Runs after check()."""
        checked = {agent.harness.name for agent in self.agents.values()}
        for profile in workflows:
            self.check_profile(profile)
            agents = self.agents_for(profile["name"])
            for harness in (agents[role].harness for role in profile["roles"]):
                if harness.name not in checked:
                    harness.check()
                    checked.add(harness.name)

    def authorize(self, task_id: str, role: str) -> None:
        """Refuse a session that would follow paid extra usage without authorization."""
        if self.overage and not self.allow_overage:
            raise OverageNotAuthorized(f"{task_id}: o harness informou uso excedente pago. A sessão de {role} não foi "
                                       "aberta. Use --allow-overage para autorizar esse custo. Parado.")

    def charge(self) -> None:
        """Remember paid extra usage, in this run and in the record that a later one resumes."""
        if not self.overage:
            self.overage = True
            self.execution.charge()

    def __call__(self, task: Task) -> None:
        try:
            Flow(self, task).run()
        except HumanWait:
            self._wait(task)

    def resume(self, task: Task, document: dict) -> None:
        """Continue a recorded delivery, with new sessions only from the pending role on."""
        BASELINE["check_clean_git"](self.root)
        try:
            Flow(self, task, self._recorded(task, document)).run()
        except HumanWait:
            # Without a new session, the cycle must verify the wait before it adopts the document.
            self._wait(task)

    def preview(self, task: Task, document: dict) -> tuple[str | None, list[str]]:
        """Say where resume() would continue, after its checks, without evidence, sessions or writes."""
        resumption = self._recorded(task, document)
        record = document["task"]
        flow = Flow(self, task, resumption, preview=True)
        following = []
        role = None
        try:
            flow.run()
        except _Reached as point:
            role = point.role
            number = record["sessions"] + 1
            following = [f"Antes da sessão repete {repeated_evidence(point.role, resumption) or 'nada'}.",
                         f"Próxima sessão: {point.role} · {flow.agent(point.role)[0] if point.role in flow.agents else 'agente não resolvido'} · "
                         f"{handoff_path(task.id, number, point.role)}"]
            if self.overage and not self.allow_overage:
                following.append("A sessão exige --allow-overage, porque o ciclo registrou uso excedente pago.")
        except HumanWait:
            following = ["Nenhuma sessão: a tarefa aguarda uma pessoa, e o ciclo só confere o registro."]
        kept = ", ".join(stage["handoff"] for stage in flow.stages) or "nenhuma"
        return role, [f"{task.id}: retomada da tentativa {record['attempt']} · etapa {record['stage']} · "
                f"causa {resumption.cause}.",
                f"Perfil: {flow.workflow['name']}",
                f"Etapas aceitas mantidas: {kept}",
                f"Commits não aceitos: {', '.join(commit[:12] for commit in resumption.commits) or 'nenhum'}",
                *following]

    def confirm(self, task: Task, document: dict) -> bool:
        """Check the reported end of a task. An approval without final verification needs another review."""
        resumption = check_record(self.root, task.id, document, self.execution.refs)
        resumption = replace(resumption, commits=open_commits(self.root, task.id, resumption, self.execution.refs))
        flow = Flow(self, task, resumption, preview=True)
        stage = document["task"]["stage"]
        if stage == HUMAN_WAIT:
            try:
                flow.run()
            except HumanWait:
                return True  # The cycle still verifies the gates and backlog.
        backlog = parse_tasks(git(self.root, "show", f"HEAD:{BACKLOG}"))
        current = next((item for item in backlog if item.id == task.id), None)
        if not (stage == DONE and current and current.state == "DONE" and resumption.approved_review):
            raise refused(task.id, f"o registro traz a etapa {stage}, mas o backlog e os handoffs aceitos não a "
                                   "confirmam")
        if not ref_at(self.root, completed_ref(task.id, self.execution.refs), resumption.last):
            return False
        flow.run()
        return True

    def integration_pending(self, task: Task, document: dict) -> str | None:
        """Return the approved commit of a verified task that did not reach the source branch, or None.

        HEAD may hold, on top of it, updates that the Runner made to integrate it.
        """
        if document["task"]["stage"] != VERIFICATION:
            return None
        refs = self.execution.refs
        resumption = check_record(self.root, task.id, document, refs)
        if not (resumption.approved_review and ref_at(self.root, completed_ref(task.id, refs), resumption.last)):
            return None
        updates = update_commits(self.root, task.id, refs)
        commit = git(self.root, "rev-parse", "HEAD")
        while commit != resumption.last and commit in updates:
            commit = git(self.root, "rev-parse", f"{commit}^1")
        if commit != resumption.last:
            raise refused(task.id, f"há commits sem papel aberto desde {resumption.last[:12]}")
        return resumption.last

    def _recorded(self, task: Task, document: dict) -> Resumption:
        resumption = check_record(self.root, task.id, document, self.execution.refs)
        if resumption.approved_review:
            # The recorded review ended the open role. Refuse later commits before making that reviewer pending again.
            open_commits(self.root, task.id, resumption, self.execution.refs)
            review, _ = resumption.accepted[-1]
            record = document["task"]
            roles = [*record["roles"][:-1], {**review, "commit": None, "handoff": None}]
            record = {**record, "stage": VERIFICATION, "roles": roles, "approved_commit": review["base"]}
            resumption = Resumption({**document, "task": record}, resumption.accepted[:-1], review["base"])
        return replace(resumption, commits=open_commits(self.root, task.id, resumption, self.execution.refs))

    def _wait(self, task: Task) -> None:
        self.execution.wait()
        print(f"{task.id}: fluxo interrompido por espera humana.", flush=True)


class Flow:
    """State of one delivery. A resumed one goes through the same order over the handoffs already accepted.

    With before, the HEAD before the open session, a preview also reads and accepts what that session committed.
    """

    def __init__(self, delivery: Delivery, task: Task, resumption: Resumption | None = None, preview: bool = False,
                 before: str | None = None):
        self.delivery = delivery
        self.root = delivery.root
        self.task = task
        record = resumption.document["task"] if resumption else None
        self.base = record["base"] if record else git(self.root, "rev-parse", "HEAD")
        # Accepted stages, in the format of `task.roles` in the execution state.
        self.stages: list[dict] = []
        self.sessions = record["sessions"] if record else 0
        # An interruption spends no recovery, so only the recorded ones count against the limit.
        self.workflow = self._workflow(record)
        # A record from before T038 has no profile, and agents was the only source when it was written.
        self.agents = (delivery.agents if record and "workflow" not in record
                       else delivery.agents_for(self.workflow["name"]))
        # The profile caps what --recoveries authorizes for the task.
        self.recovery_limit = min(delivery.recoveries, self.workflow["recoveries"])
        self.recoveries = max(self.recovery_limit - record["recoveries_left"], 0) if record else 0
        self.corrections_left = self.workflow["corrections"]
        # Delivery failures recovered by each role in the task, which the escalation policy counts.
        self.failures: dict[str, int] = dict(record.get("failures", {})) if record else {}
        # Refusals resolved in earlier sessions of the task, which the review checks.
        self.refusals: list[dict] = list(record.get("refusals", [])) if record else []
        # Until the first session that a resumed flow opens.
        self.resumption = resumption
        self.recorded = list(resumption.accepted) if resumption else []
        self.preview = preview
        self.before = before
        # IDs of the accepted plan, or None in a trivial task, whose review numbers the acceptance from C1.
        self.criteria: list[str] | None = None
        # Paths of the files of an accepted plan 0.3.0, or None when no such plan lists them.
        self.planned: set[str] | None = None
        # The RED line of the facts and the RED exception that the plan claims, once known.
        self.red = "RED: ainda não confirmado"
        self.exception: str | None = None
        self.reviewers = [role for role in REVIEWERS if role in self.workflow["roles"]]
        # With a second review, the handoff of the first review of the current round.
        self.round_first: dict | None = None
        # Rejected integrations, by the approval. The change of the task is measured against the last source merged,
        # so that what came from the source branch never counts as its own.
        self.rejections = rejections(resumption.document) if resumption else {}
        self.integrations = list(self.rejections.values())
        self.measured = self.integrations[-1]["source"] if self.integrations else self.base
        self._receive()

    def _receive(self) -> None:
        """Measure the change against the source that entered after the plan, which is not of this task."""
        stages = self.stages or [stage for stage, _ in self.recorded]
        if self.integrations or not stages or stages[0]["role"] != PLANNER:
            return
        found = plan_update(self.root, self.task.id, stages[0]["handoff"], self.delivery.execution.refs)
        if found:
            self.measured = found[1]

    def _follow_plan(self, start: str) -> str:
        """Run what comes between the plan and the next role, and return where that role starts."""
        before = git(self.root, "rev-parse", "HEAD")
        self.delivery.after_plan(self.planned or set(), self.stages[0]["handoff"])
        self._receive()
        head = git(self.root, "rev-parse", "HEAD")
        return start if head == before else head

    def _workflow(self, record: dict | None) -> dict:
        """The profile recorded by the task, checked against the backlog and the floor, or the one that it selects."""
        name, origin, reason = profiles.selected(self.task)
        if record is None or "workflow" not in record:
            # A record from before T038 has no profile and resumes as it did then.
            return profiles.record(name, self.delivery.workflows[name], origin, reason)
        recorded = record["workflow"]
        if recorded["name"] != name:
            raise refused(self.task.id, f"o perfil registrado {recorded['name']} difere do perfil {name}, que o "
                          "backlog do commit inicial seleciona")
        try:
            profiles.check_floor(recorded["name"], recorded)
        except ConfigError as exc:
            raise refused(self.task.id, f"o perfil registrado viola o piso do runtime: {exc}") from exc
        return recorded

    def run(self) -> None:
        if not self.preview:
            self.delivery.check_profile(self.workflow, self.agents)
        exempt = self._prepare()
        corrections = self.workflow["corrections"]
        findings: list[str] = []
        correction: list[str] = []
        reviewed = ""
        # The severity of each finding of each review in the previous round and its handoff, judged only by that review.
        previous: dict[str, tuple[dict[str, str | None], str]] = {}
        deviations: set[str] = set()
        for self.corrections_left in range(corrections, -1, -1):
            self._develop(correction, findings, reviewed, deviations)
            reviews = self._review(exempt, previous, deviations)
            role, review, handoff = reviews[-1]
            rejection = None
            if concludes(self.workflow["roles"], role, review, self.round_first):
                rejection = self.rejections.get(handoff)
                if not rejection:
                    return
            previous = {role: ({item["id"]: item.get("severity") for item in review["findings"]}, path)
                        for role, review, path in reviews if review.get("findings")}
            findings, reviewed = requested(reviews)
            # The integration already recorded the correction that it asks for.
            correction = (self._integration_correction(rejection) if rejection
                          else self._directed_correction(role, review, findings, reviewed))
        raise NoProgress(f"{self.task.id}: revisão não aprovada após {corrections} correções. Parado."
                         + (f" {SECOND_DONE_NOTE}." if second_approved(role, review) else ""))

    def _develop(self, correction: list[str], findings: list[str], reviewed: str, deviations: set[str]) -> None:
        """Accept the developer of the round, and add to deviations the paths that it declared."""
        developed = self._stage(DEVELOPER, correction,
                                lambda handoff, own: self._check_development(handoff, own, findings),
                                claims=[f"Achados da revisão anterior: {', '.join(findings)} · {reviewed}"]
                                if reviewed else [])
        deviations.update(path for item in developed.get("deviations", ()) for path in item["paths"])

    def _review(self, exempt: bool, previous: dict[str, tuple[dict[str, str | None], str]],
                deviations: set[str]) -> list[tuple[str, dict, str]]:
        """Open the reviews of the round. Return the role, the handoff and the path of each one."""
        history = altered_tests(self.root, self.stages)
        check_minimum_profile(self.root, self.task.id, self.base, self.measured, self.workflow["name"])
        head = git(self.root, "rev-parse", "HEAD")
        facts = [f"Gates da etapa task aprovados em: {head}",
                 *([f"Gates da etapa feature aprovados em: {head}"] if "feature" in self.workflow["gates"] else []),
                 "Arquivos fora do plano sem desvio declarado: "
                 f"{unplanned(self.root, self.stages, self.planned, deviations)}"]
        planned = (f"Critérios do plano: {', '.join(self.criteria)}" if self.criteria is not None
                   else "Critérios do plano: sem plano; numere os critérios do aceite do backlog a partir de C1")
        reviews = []
        self.round_first = None
        for role in self.reviewers:
            own_findings, own_review = previous.get(role, ({}, ""))
            details = [planned]
            if len(self.reviewers) > 1:
                # The same line whatever the first review decided, so the second one never learns its verdict.
                details.append(f"Estado do backlog ao aprovar: {'DONE' if role == SECOND_REVIEWER else 'IN_PROGRESS'}")
            review = self._stage(role, details,
                lambda handoff, own, own_findings=own_findings: check_review(
                    handoff, own, exempt, set(history), own_findings, self.criteria),
                facts=facts,
                claims=[f"Achados da revisão anterior: {', '.join(own_findings)} · {own_review}"]
                if own_review else [])
            reviews.append((role, review, self.stages[-1]["handoff"]))
            if role == REVIEWER:
                self.round_first = review
        return reviews

    def _integration_correction(self, rejection: dict) -> list[str]:
        """Only the last integration has the failed tests at hand."""
        return integration_correction(rejection,
                                      self.delivery.failed_tests if rejection == self.integrations[-1] else None)

    def _directed_correction(self, role: str, review: dict, findings: list[str], reviewed: str) -> list[str]:
        """Record the correction, when one is left, and return what the developer is told. Role gave the last review."""
        if self.corrections_left:
            self.delivery.records.correction(self.workflow["corrections"] - self.corrections_left + 1, len(findings),
                                             self.stages[-1]["handoff"])
        return [f"Correção dirigida: {reviewed}", *([SECOND_DONE_NOTE] if second_approved(role, review) else [])]

    def _prepare(self) -> bool:
        """Plan and prove RED. Return whether RED was waived."""
        if PLANNER not in self.workflow["roles"]:
            self.red = ("Exceção ao RED: tarefa marcada como trivial no backlog" if self.task.trivial
                        else f"Exceção ao RED: o perfil {self.workflow['name']} não tem technical_planner")
            return True
        plan = self._stage(PLANNER, accept=self._check_plan)
        self.criteria = plan_criteria(plan)
        if plan["version"] in PLAN_WITH_FILES:
            self.planned = {item["path"] for item in plan["files"]}
        if "exception" in plan:
            self.red = "RED: dispensado pelo plano, motivo nas alegações"
            self.exception = f"Exceção ao RED do plano: {one_line(plan['exception'])} · {self.stages[-1]['handoff']}"
            return True
        red = self._stage(TESTER, accept=self._check_tests)["red"]
        commit = self.stages[-1]["commit"]
        self.red = f"RED confirmado em {commit}: gate {red['gate']} · {red['test']} · {red['cause']}"
        return False

    def _stage(self, role: str, details: Sequence[str] = (),
               accept: Callable[[dict, str], None] = lambda handoff, own: None, *,
               facts: Sequence[str] = (), claims: Sequence[str] = ()) -> dict:
        """Open sessions of one role until the Runner accepts a handoff, a failure repeats or the limit ends.

        A resumed flow first returns, without sessions, the handoffs that were already accepted.
        """
        if self.recorded:
            return self._replay(role)
        # Notes are what only the next session is told. A recovery replaces them.
        start, resumed, notes = self._enter(role, accept)
        failures: set[tuple[str, str]] = set()
        scope = [f"Commit inicial do papel: {start}"] if role not in REVIEWERS or resumed else []
        justified = altered_tests(self.root, self.stages) if role == DEVELOPER else {}
        if role == DEVELOPER:
            scope.append("Testes já justificados em etapas aceitas: " + listed(
                f"{path} ({', '.join(stage['handoff'] for stage in stages)})" for path, stages in justified.items()))
        for attempt in itertools.count(1):
            self.delivery.execution.attend()
            self.sessions += 1
            own = handoff_path(self.task.id, self.sessions, role)
            self.delivery.execution.open(role, start, self.sessions, attempt)
            try:
                handoff = self._session(role, attempt, own, start, set(justified), [*details, *scope, *notes], accept,
                                        facts, claims)
            except HarnessError as exc:
                stop_or_wait(self.delivery.execution, self.task.id, role, self.agent(role)[0], self.workflow["name"], exc)
                raise
            except (RecoverableError, GateFailure) as exc:
                if role in REVIEWERS or not self.recovery_limit:
                    raise
                notes = self._recover(role, own, start, failures, exc)
                continue
            head = git(self.root, "rev-parse", "HEAD")
            self.stages.append({"role": role, "base": start, "handoff": own, "commit": head})
            self._record(role, handoff, own, head)
            return handoff

    def _replay(self, role: str) -> dict:
        """Return the next handoff that was already accepted, which has to be of this role."""
        stage, handoff = self.recorded.pop(0)
        if stage["role"] != role:
            raise refused(self.task.id, f"etapas fora de ordem: {stage['role']} registrado onde o fluxo exige {role}")
        self.stages.append(stage)
        return handoff

    def _enter(self, role: str, accept: Callable[[dict, str], None]) -> tuple[str, bool, list[str]]:
        """Return the initial commit of the role, whether it was reopened and what only its next session is told."""
        resumption, self.resumption = self.resumption, None
        if self.before:
            self._check_open(role, resumption, accept)
        notes: list[str] = []
        if resumption:
            start, notes = self._reopen(role, resumption)
        else:
            start = git(self.root, "rev-parse", "HEAD")
            self.delivery.authorize(self.task.id, role)
        if (self.delivery.after_plan and len(self.stages) == 1 and self.stages[0]["role"] == PLANNER
                and not (resumption and resumption.pending)):
            start = self._follow_plan(start)
        return start, bool(resumption), notes

    def _recover(self, role: str, own: str, start: str, failures: set[tuple[str, str]],
                 error: RecoverableError | GateFailure) -> list[str]:
        """Spend one recovery on a failure that did not repeat, and return what the next session is told."""
        limit = self.recovery_limit
        # The path changes in every session. The output of a gate counts without being shown.
        failure = fingerprint(str(error).replace(own, "")), getattr(error, "fingerprint", "")
        if failure in failures:
            raise NoProgress(f"{self.task.id}: {role} sem progresso, a mesma falha se repetiu: {error}") from error
        if self.recoveries == limit:
            raise NoProgress(f"{self.task.id}: limite de {limit} recuperações atingido: {error}") from error
        self.delivery.authorize(self.task.id, role)
        failures.add(failure)
        self.recoveries += 1
        # Only a role with a policy counts its failures, so a profile without one records the same state.
        counted = role if role in self.workflow.get("escalation", {}) else None
        if counted:
            self.failures[role] = self.failures.get(role, 0) + 1
        self.delivery.execution.recover(limit - self.recoveries, counted)
        self.delivery.records.recovery(cause_of(error), self.recoveries, limit)
        print(f"{self.task.id}: recuperação {self.recoveries} de {limit} · {role} · {error}", flush=True)
        rejected = own if changes(self.root, start, "HEAD").get(own) in ("A", "M") else "nenhum"
        # One line per field, so a reason cannot introduce another field in the prompt.
        return [f"Recuperação do papel: {' '.join(telemetry.mask(str(error)).split())}",
                f"Handoff recusado: {rejected}",
                *([f"Testes que falharam: {failed_note(error)}"] if isinstance(error, GateFailure) else []),
                f"Testes existentes alterados pelo papel: {listed(self._altered(start))}"]

    def _reopen(self, role: str, resumption: Resumption) -> tuple[str, list[str]]:
        """Check what the pending role finds, repeat the evidence and only then adopt the record.

        Return the initial commit of the role and what its prompt says about the interruption.
        """
        check_stage(self.task.id, role, resumption)
        state = self._state()
        check_backlog(self.task.id, role, resumption, state)
        if self.preview:
            raise _Reached(role)
        self.delivery.authorize(self.task.id, role)
        # A rejected integration reopens the delivery of a cycle that was never interrupted.
        live = self.delivery.execution.document is not None
        self._repeat_evidence(role, resumption, live)
        if not live:
            self.delivery.execution.adopt(resumption.document)
            self.delivery.records.begin(self.task.id, self.delivery.execution.document, resumption.document)
        # Configuration commits on top of the last accepted stage belong to no role, so the next stage chains to it.
        start = resumption.pending["base"] if resumption.pending else resumption.last
        interruption = [] if live else [
            f"Retomada do ciclo: {resumption.cause}",
            f"Commits não aceitos: {', '.join(resumption.commits) or 'nenhum'}",
            f"Testes existentes alterados pelo papel: {listed(self._altered(start))}"]
        return start, [*interruption, *pending_work(role, resumption, state)]

    def _repeat_evidence(self, role: str, resumption: Resumption, live: bool) -> None:
        """Run again the RED or the gates that the role depends on, unless this same run has just done it."""
        if live:
            return
        evidence = repeated_evidence(role, resumption)
        print(f"{self.task.id}: retomada em {role} · causa {resumption.cause} · antes da sessão repete "
              f"{evidence or 'nada'}", flush=True)
        if evidence == RED_EVIDENCE:
            self.delivery.confirm_red(resumption.accepted[-1][1]["red"])
        elif evidence == GATE_EVIDENCE:
            self.delivery.check_gates(self.root)
            if role in REVIEWERS:
                self._check_feature()

    def _record(self, role: str, handoff: dict, own: str, head: str) -> None:
        """Save what was accepted as references. The text stays in the committed handoffs."""
        roles = self.workflow["roles"]
        first = self.round_first if role == SECOND_REVIEWER else None
        following, fields = transition(role, handoff, own, head, self.corrections_left, roles, first)
        # Written before the state, so no record names an acceptance without its ref. The approval that concludes counts
        # only with the ref written after the final verification.
        if self.delivery.execution.directory and not concludes(roles, role, handoff, first):
            git(self.root, "update-ref",
                accepted_ref(self.task.id, own, self.delivery.execution.refs), head)
        self.delivery.execution.accept(own, head, following, **fields)
        if role in REVIEWERS:
            self.delivery.records.review(self.workflow["corrections"] - self.corrections_left + 1, handoff["verdict"],
                                         review_counts(handoff), handoff["version"])

    def agent(self, role: str) -> tuple[Agent, dict | None]:
        """The agent of the next session of a role: the configured one, or the active step of its escalation policy."""
        base = self.agents[role]
        step = profiles.escalated(self.workflow.get("escalation", {}).get(role), base.alias, base.effort,
                                  self.failures.get(role, 0), self.workflow["corrections"] - self.corrections_left)
        if step is None or (step["model"], step["effort"]) == (base.alias, base.effort):
            return base, None
        used = raised(base, step["model"], step["effort"])

        return used, {"original": base.described(), "used": used.described(), "reason": step["reason"],
                      "count": step["count"]}

    def _check_open(self, role: str, resumption: Resumption, accept: Callable[[dict, str], None]) -> None:
        """Read and accept the commit of the open session as _session does, and stop there."""
        pending = resumption.pending
        if not pending or pending["role"] != role:
            raise DeliveryError(f"{self.task.id}: não há sessão aberta de {role} no estado registrado.")
        own = handoff_path(self.task.id, resumption.document["task"]["sessions"], role)
        justified = set(altered_tests(self.root, self.stages)) if role == DEVELOPER else set()
        accept(self._read_result(role, own, self.before, pending["base"], justified), own)
        raise _Reached(role)

    def _session(self, role: str, attempt: int, own: str, start: str, justified: set[str],
                 details: Sequence[str], accept: Callable[[dict, str], None], facts: Sequence[str] = (),
                 claims: Sequence[str] = ()) -> dict:
        """Run one session and record its numbers, whatever the outcome."""
        agent, escalation = self.agent(role)
        session = StageSession(self.delivery, agent, self.task.id, role, attempt, len(self.stages) + 1, self.sessions)
        # Read before the prompt, so a commit made while it is built counts in the scope of the session.
        before = git(self.root, "rev-parse", "HEAD")
        known = self._known()
        prompt = self.delivery.make_prompt(self.task, role, [
            f"Handoff a gravar: {own}", *details, *known.facts(role, before, facts), *known.claims(role, claims),
            *(requirement(self.root, self.task.id, self.base) if role in REVIEWERS else [])])
        self.delivery.records.session(role, session.stage, self.sessions, attempt)
        if escalation:
            self.delivery.execution.escalate(role, self.sessions, escalation)
            self.delivery.records.escalation(escalation["original"], escalation["used"], escalation["reason"],
                                             escalation["count"])
        result = cause = None
        try:
            session.open(self.root, prompt)
            resolved = session.refusals()
            if resolved:
                # Kept before the handoff is read, so a resumption still tells the review.
                self.refusals += resolved
                self.delivery.execution.refused(resolved)
            handoff = self._accept(role, own, before, start, justified, accept, bool(resolved))
            result = (telemetry.CHANGES_REQUESTED if handoff.get("verdict") == "changes_requested"
                      else telemetry.ACCEPTED)
            return handoff
        except BaseException as exc:
            result, cause = outcome(exc), cause_of(exc)
            raise
        finally:
            session.record(result, cause)

    def _accept(self, role: str, own: str, before: str, start: str, justified: set[str],
                accept: Callable[[dict, str], None], resolved: bool) -> dict:
        """Read and judge the delivery. After a resolved refusal, an incomplete one waits for a person."""
        try:
            handoff = self._read_result(role, own, before, start, justified)
            accept(handoff, own)
        except (DeliveryError, HumanWait) as exc:
            if not resolved:
                raise
            # The delivery is incomplete, so the refused action may still be needed.
            raise PermissionDenied(f"{self.task.id}: {role} teve permissão recusada e não entregou o resultado "
                                   f"completo. Revise a recusa antes de continuar. Parado. {exc}") from exc
        return handoff

    def _read_result(self, role: str, own: str, before: str, start: str, justified: set[str]) -> dict:
        """Validate what the session committed. Only an incomplete handoff can be recovered."""
        head = clean_checkout(self.root).head
        changed = changes(self.root, before, head)
        check_scope(self.root, self.task.id, role, own, before, head, changed)
        state = self._delivered_state(role, start, head)
        if role not in REVIEWERS:
            # An improper state stops the cycle even when the handoff is also wrong.
            check_state(self.task.id, role, state, "IN_PROGRESS")
        if changed.get(own) in (None, "D"):
            raise RecoverableError(f"{self.task.id}: {role} não gravou {own} nesta sessão.")
        handoff = committed_handoff(self.root, self.task.id, role, own, head)
        if role in REVIEWERS:
            first = self.round_first if role == SECOND_REVIEWER else None
            check_state(self.task.id, role, state, approval_state(self.workflow["roles"], role, handoff, first))
            check_findings(self.root, self.task.id, role, handoff, own, start, self.stages)
        else:
            check_declaration(role, handoff, own, start, self._altered(start), justified)
        return handoff

    def _delivered_state(self, role: str, start: str, head: str) -> str | None:
        try:
            return self._state()
        except HumanWait:
            # No handoff is read, so a review that waits for a person writes no line and decides none.
            if FINDINGS in changes(self.root, start, head):
                raise ScopeViolation(f"{self.task.id}: {role} alterou {FINDINGS} e terminou em espera humana. "
                                     "Parado.") from None
            raise

    def _altered(self, start: str) -> set[str]:
        """Compare with the start of the role, so a later attempt still declares what an earlier one changed."""
        return existing_tests(changes(self.root, start, "HEAD"))

    def _state(self) -> str | None:
        return backlog_state(self.root, self.task.id, self.measured, committed=self.preview)

    def _check_plan(self, plan: dict, own: str) -> None:
        check_plan(self.root, plan, own, self.workflow["name"])

    def _check_tests(self, tested: dict, own: str) -> None:
        """The handoff is checked before RED runs again."""
        check_tests(tested, own, self.criteria or ())
        self.delivery.confirm_red(tested["red"])

    def _check_development(self, developed: dict, own: str, findings: list[str]) -> None:
        check_development(self.root, developed, own, findings,
                          (path for item in self.integrations for path in item["conflicts"]))
        self.delivery.check_gates(self.root)
        self._check_feature()

    def _known(self) -> Known:
        return Known(self.root, self.task.id, self.base, self.measured, self.stages, self.red, self.exception,
                     self.integrations, self.refusals, self.delivery.records.events, self.delivery.unnoticed)

    def _check_feature(self) -> None:
        """The feature stage runs after the task stage, before any review, when the profile requires it."""
        if "feature" in self.workflow["gates"]:
            self.delivery.check_feature(self.root)
