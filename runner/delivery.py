"""Deliver one task through separate role sessions joined by validated handoffs.

The Runner owns the order, the RED and GREEN executions and the limits. The meaning of a plan, a test or a review
belongs to the roles.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import replace
import difflib
import itertools
from pathlib import Path
import subprocess
from typing import Callable, Sequence

from flexus_config.configuration import ConfigError
from providers import Agent, HarnessError
from providers.contract import MODEL_ACCESS, PROVIDER, Harness, Metrics, Waiting, cause_of
from runner import code_limits, findings as backlogged, refusals, telemetry
from fnmatch import fnmatchcase

from runner.backlog import BASELINE, Task, parse_tasks, validate_profiles, validate_separations
from runner.gates import GateFailure, fingerprint, versionable
from runner.handoffs import (HANDOFF_VERSION, PLAN_WITH_FILES, blocking, plan_criteria, read_handoff,
                             review_counts)
from runner.outcomes import (DeliveryError, HumanWait, ModelUnavailable, NoProgress, OverageNotAuthorized, PermissionDenied,
                             RecoverableError, ScopeViolation, _Reached, outcome, refused)
from runner.prompt import CLAIMS, FACTS, REQUIREMENT, failed_note, listed, one_line, quoted, section, linked_sections, task_row
from runner.reading import clean_checkout, git
# ROLES, TEST_FILE, CYCLE_REF, discard_confirmations and task_base_ref stay importable from here, as before the split.
from runner.refs import (CYCLE_REF, accepted_ref, completed_ref, discard_confirmations, plan_update, ref_at,
                         task_base_ref, update_commits)
from flexus_config import workflows as profiles
from flexus_config.workflows import MAX_RECOVERIES
from runner.resumption import (CONFIG, GATE_EVIDENCE, MAX_CORRECTIONS, RED_EVIDENCE, Resumption, agents_changed,
                               check_record, concludes, open_commits, project_config, rejections, repeated_evidence,
                               transition)
from runner.roles import (BACKLOG, DEVELOPER, FINDINGS, HANDOFFS, PLANNER, REVIEWER, REVIEWERS, ROLES, SECOND_REVIEWER, TESTER,
                          TEST_FILE, TRACKING,
                          altered_tests, changes, existing_tests, handoff_number, handoff_path, in_scope)
from runner.session import open_session
from runner.state import DONE, HUMAN_WAIT, SESSION_ID, VERIFICATION, WAITING, Execution, later, now

SEVERITY_ORDER = ("note", "low", "medium", "high")
# Minutes before each new attempt while the provider fails in a row. The next failure stops the cycle.
PROVIDER_WAITS = (5, 10, 20, 40, 60, 60)


SECOND_DONE_NOTE = ("Backlog em DONE pela aprovação da segunda revisão, sem a primeira aprovada: volte a tarefa para "
                    "IN_PROGRESS")


def second_approved(role: str, review: dict) -> bool:
    return role == SECOND_REVIEWER and review.get("verdict") == "approved"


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
                 after_plan: Callable[[set[str], str], None] | None = None):
        self.root = root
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
        reviewers = [role for role in REVIEWERS if role in self.workflow["roles"]]
        second = len(reviewers) > 1
        findings: list[str] = []
        correction: list[str] = []
        reviewed = ""
        # The severity of each finding of each review in the previous round and its handoff, judged only by that review.
        previous: dict[str, tuple[dict[str, str | None], str]] = {}
        planned = (f"Critérios do plano: {', '.join(self.criteria)}" if self.criteria is not None
                   else "Critérios do plano: sem plano; numere os critérios do aceite do backlog a partir de C1")
        deviations: set[str] = set()
        for self.corrections_left in range(corrections, -1, -1):
            developed = self._stage(DEVELOPER, correction,
                                    lambda handoff, own: self._check_development(handoff, own, findings),
                                    claims=[f"Achados da revisão anterior: {', '.join(findings)} · {reviewed}"]
                                    if reviewed else [])
            deviations.update(path for item in developed.get("deviations", ()) for path in item["paths"])
            history = altered_tests(self.root, self.stages)
            self._check_minimum_profile()
            head = git(self.root, "rev-parse", "HEAD")
            facts = [f"Gates da etapa task aprovados em: {head}",
                     *([f"Gates da etapa feature aprovados em: {head}"] if "feature" in self.workflow["gates"] else []),
                     f"Arquivos fora do plano sem desvio declarado: {self._unplanned(deviations)}"]
            reviews = []
            self.round_first = None
            for role in reviewers:
                own_findings, own_review = previous.get(role, ({}, ""))
                details = [planned]
                if second:
                    # The same line whatever the first review decided, so the second one never learns its verdict.
                    details.append(f"Estado do backlog ao aprovar: {'DONE' if role == SECOND_REVIEWER else 'IN_PROGRESS'}")
                review = self._stage(role, details,
                    lambda handoff, own, own_findings=own_findings: self._check_review(
                        handoff, own, exempt, set(history), own_findings),
                    facts=facts,
                    claims=[f"Achados da revisão anterior: {', '.join(own_findings)} · {own_review}"]
                    if own_review else [])
                reviews.append((role, review, self.stages[-1]["handoff"]))
                if role == REVIEWER:
                    self.round_first = review
            rejection = None
            if concludes(self.workflow["roles"], *reviews[-1][:2], self.round_first):
                rejection = self.rejections.get(reviews[-1][2])
                if not rejection:
                    return
            previous = {role: ({item["id"]: item.get("severity") for item in review["findings"]}, path)
                        for role, review, path in reviews if review.get("findings")}
            # The developer learns only of what blocks; the rest returns to the review that found it.
            requested = [(role, review, path) for role, review, path in reviews
                         if review["verdict"] != "approved" or blocking(review)]
            # Both reviews may repeat an ID, so with a second review each finding names its handoff.
            findings = [f"{path}#{item['id']}" if second else item["id"]
                        for _, review, path in requested for item in blocking(review)]
            reviewed = ", ".join(path for _, _, path in requested)
            if rejection:
                # The integration already recorded this correction.
                correction = self._integration_correction(rejection)
                continue
            if self.corrections_left:
                self.delivery.records.correction(corrections - self.corrections_left + 1, len(findings),
                                                 self.stages[-1]["handoff"])
            correction = [f"Correção dirigida: {reviewed}"]
            if second_approved(reviews[-1][0], reviews[-1][1]):
                correction.append(SECOND_DONE_NOTE)
        raise NoProgress(f"{self.task.id}: revisão não aprovada após {corrections} correções. Parado."
                         + (f" {SECOND_DONE_NOTE}." if second_approved(*reviews[-1][:2]) else ""))

    def _integration_correction(self, rejection: dict) -> list[str]:
        """What the developer is told when the approval could not be integrated."""
        lines = [f"Correção dirigida: integração recusada depois de {rejection['review']}",
                 f"Origem integrada: {rejection['source']} · atualização {rejection['commit']}"]
        if rejection["conflicts"]:
            lines.append(f"Conflitos a resolver nesse commit, com os marcadores do Git quando houver: "
                         f"{listed(rejection['conflicts'])}. Mantenha o que os dois lados pretendem.")
        else:
            lines.append("Os gates da etapa task reprovaram nesse commit. Corrija a mudança sobre a origem.")
            if self.delivery.failed_tests and rejection == self.integrations[-1]:
                lines.append(f"Testes que falharam: {self.delivery.failed_tests}")
        return [*lines, "Backlog em DONE pela aprovação recusada: volte a tarefa para IN_PROGRESS",
                "Não há achados a responder: não inclua resolutions."]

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
            stage, handoff = self.recorded.pop(0)
            if stage["role"] != role:
                raise refused(self.task.id, f"etapas fora de ordem: {stage['role']} registrado onde o fluxo exige {role}")
            self.stages.append(stage)
            return handoff
        resumption, self.resumption = self.resumption, None
        if self.before:
            self._check_open(role, resumption, accept)
        # What only the next session is told. A recovery replaces it.
        notes: list[str] = []
        if resumption:
            start, notes = self._reopen(role, resumption)
        else:
            start = git(self.root, "rev-parse", "HEAD")
            self.delivery.authorize(self.task.id, role)
        if (self.delivery.after_plan and len(self.stages) == 1 and self.stages[0]["role"] == PLANNER
                and not (resumption and resumption.pending)):
            start = self._follow_plan(start)
        failures: set[tuple[str, str]] = set()
        scope = [f"Commit inicial do papel: {start}"] if role not in REVIEWERS or resumption else []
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
                if cause_of(exc) == MODEL_ACCESS:
                    raise ModelUnavailable(
                        f"{self.task.id}: {role} parou · o modelo {self.agent(role)[0].model} não está disponível para "
                        f"a conta. Troque o modelo em agents.{role} ou workflows.{self.workflow['name']}.agents.{role}, "
                        f"faça o commit e continue com run --resume --accept-config. {exc}") from exc
                if cause_of(exc) not in WAITING:
                    raise
                raise self._suspension(role, exc) from exc
            except (RecoverableError, GateFailure) as exc:
                limit = self.recovery_limit
                if role in REVIEWERS or not limit:
                    raise
                # The path changes in every session. The output of a gate counts without being shown.
                failure = fingerprint(str(exc).replace(own, "")), getattr(exc, "fingerprint", "")
                if failure in failures:
                    raise NoProgress(f"{self.task.id}: {role} sem progresso, a mesma falha se repetiu: {exc}") from exc
                if self.recoveries == limit:
                    raise NoProgress(f"{self.task.id}: limite de {limit} recuperações atingido: {exc}") from exc
                self.delivery.authorize(self.task.id, role)
                failures.add(failure)
                self.recoveries += 1
                # Only a role with a policy counts its failures, so a profile without one records the same state.
                counted = role if role in self.workflow.get("escalation", {}) else None
                if counted:
                    self.failures[role] = self.failures.get(role, 0) + 1
                self.delivery.execution.recover(limit - self.recoveries, counted)
                self.delivery.records.recovery(cause_of(exc), self.recoveries, limit)
                print(f"{self.task.id}: recuperação {self.recoveries} de {limit} · {role} · {exc}", flush=True)
                rejected = own if changes(self.root, start, "HEAD").get(own) in ("A", "M") else "nenhum"
                # One line per field, so a reason cannot introduce another field in the prompt.
                notes = [f"Recuperação do papel: {' '.join(telemetry.mask(str(exc)).split())}",
                         f"Handoff recusado: {rejected}",
                         f"Testes existentes alterados pelo papel: {listed(self._altered(start))}"]
                if isinstance(exc, GateFailure):
                    notes.insert(2, f"Testes que falharam: {failed_note(exc)}")
                continue
            head = git(self.root, "rev-parse", "HEAD")
            self.stages.append({"role": role, "base": start, "handoff": own, "commit": head})
            self._record(role, handoff, own, head)
            return handoff

    def _suspension(self, role: str, error: HarnessError) -> Waiting | NoProgress:
        """Turn a lack of quota or of provider into a wait, until the provider fails too many times in a row."""
        count = self.delivery.execution.waits(error.cause) + 1
        resumes_at = error.renews_at
        if error.cause == PROVIDER:
            if count > len(PROVIDER_WAITS):
                return NoProgress(f"{self.task.id}: {role} parou após {len(PROVIDER_WAITS)} esperas seguidas pelo "
                                  f"provedor: {error}")
            resumes_at = later(PROVIDER_WAITS[count - 1])
        provider = self.agent(role)[0].harness.name
        return Waiting(f"{self.task.id}: {role} em espera · causa {error.cause} · provedor {provider} · "
                       f"{f'retomada a partir de {resumes_at}' if resumes_at else 'renovação não informada'}. "
                       f"Continue com run --resume. {error}", error.cause, provider, resumes_at, count)

    def _reopen(self, role: str, resumption: Resumption) -> tuple[str, list[str]]:
        """Check what the pending role finds, repeat the evidence and only then adopt the record.

        Return the initial commit of the role and what its prompt says about the interruption.
        """
        stage, pending = resumption.document["task"]["stage"], resumption.pending
        # An approved review and a wait for a person are recorded as already in the verification.
        verifying = (stage == VERIFICATION and bool(pending or role in REVIEWERS)) or (stage == HUMAN_WAIT and pending)
        if (stage != role and not verifying) or (pending and pending["role"] != role):
            raise refused(self.task.id, f"a etapa registrada {stage} não segue dos handoffs aceitos, que pedem {role}")
        state = self._state()
        if stage == HUMAN_WAIT:
            raise refused(self.task.id, f"a etapa {stage} exige BLOCKED com [AGUARDA_HUMANO] no backlog")
        approved_second = bool(resumption.accepted) and second_approved(
            resumption.accepted[-1][0]["role"], resumption.accepted[-1][1])
        expected = ["IN_PROGRESS", *(["DONE"] if role in REVIEWERS or approved_second or resumption.rejected else []),
                    *([] if resumption.accepted else ["TODO"])]
        if state not in expected:
            raise refused(self.task.id, f"a tarefa está {state} no backlog, e a retomada exige {' ou '.join(expected)}")
        if self.preview:
            raise _Reached(role)
        self.delivery.authorize(self.task.id, role)
        # A rejected integration reopens the delivery of a cycle that was never interrupted.
        live = self.delivery.execution.document is not None
        evidence = None if live else repeated_evidence(role, resumption)
        if not live:
            print(f"{self.task.id}: retomada em {role} · causa {resumption.cause} · antes da sessão repete "
                  f"{evidence or 'nada'}", flush=True)
        if evidence == RED_EVIDENCE:
            self.delivery.confirm_red(resumption.accepted[-1][1]["red"])
        elif evidence == GATE_EVIDENCE:
            self.delivery.check_gates(self.root)
            if role in REVIEWERS:
                self._check_feature()
        if not live:
            self.delivery.execution.adopt(resumption.document)
            self.delivery.records.begin(self.task.id, self.delivery.execution.document, resumption.document)
        # Configuration commits on top of the last accepted stage belong to no role, so the next stage chains to it.
        start = pending["base"] if pending else resumption.last
        notes = [f"Retomada do ciclo: {resumption.cause}",
                 f"Commits não aceitos: {', '.join(resumption.commits) or 'nenhum'}",
                 f"Testes existentes alterados pelo papel: {listed(self._altered(start))}"]
        if live:
            notes = []
        snapshot = resumption.document["task"].get("snapshot")
        if snapshot and snapshot["role"] == role:
            for item in [*snapshot.get("earlier", []), snapshot]:
                notes.append(f"Trabalho parcial para consulta: {item['ref']}")
        if state == "DONE" and role == DEVELOPER and not resumption.rejected:
            notes.append(SECOND_DONE_NOTE)
        elif state == "DONE" and role != DEVELOPER:
            notes.append("Backlog em DONE por revisão não aceita: ao pedir correção, volte a tarefa para IN_PROGRESS")
        return start, notes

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
        metrics, overage, reported = Metrics(), None, {}
        result = cause = observed = identity = None

        def charge() -> None:
            nonlocal overage
            overage = True
            self.delivery.charge()

        def identify(session: str) -> None:
            nonlocal identity
            # The ID comes from outside, so an unexpected format is left out, as in the execution state.
            if identity is None and SESSION_ID.fullmatch(session) and telemetry.mask(session) == session:
                identity = session
            self.delivery.execution.identify(session)

        # Read before the prompt, so a commit made while it is built counts in the scope of the session.
        before = git(self.root, "rev-parse", "HEAD")
        prompt = self.delivery.make_prompt(self.task, role, [
            f"Handoff a gravar: {own}", *details, *self._facts(role, before, facts), *self._claims(role, claims),
            *(self._requirement() if role in REVIEWERS else [])])
        started_at = ended_at = None
        self.delivery.records.session(role, len(self.stages) + 1, self.sessions, attempt)
        if escalation:
            self.delivery.execution.escalate(role, self.sessions, escalation)
            self.delivery.records.escalation(escalation["original"], escalation["used"], escalation["reason"],
                                             escalation["count"])

        def record(metrics: Metrics, result: str | None, cause: str | None = None, **reported) -> telemetry.Record:
            return telemetry.Record(
                self.task.id, role, attempt, agent.harness.name, agent.model, agent.effort, metrics, result,
                cause, overage=overage, stage=len(self.stages) + 1, session=self.sessions, session_id=identity,
                started_at=started_at, ended_at=ended_at, alias=agent.alias, observed_model=observed, **reported)

        def progress(known: Metrics) -> None:
            # The last known consumption stays on disk if the harness or the Runner stops without a result.
            self.delivery.records.progress(record(known, None))

        try:
            try:
                started_at = now()
                session = open_session(agent, role, self.task.id, prompt, self.root, self.delivery.records.log,
                                       identify, charge, lease=self.delivery.lease,
                                       identify_process=self.delivery.execution.identify_process, progress=progress)
                metrics, overage, observed = session.metrics, overage or session.overage, session.observed_model
            except HarnessError as exc:
                # A refused permission replaces the cause, not what the harness reported.
                metrics, overage, observed = exc.metrics, overage or exc.overage, exc.observed_model
                reported = {"renews_at": exc.renews_at, "limit": exc.limit}
                self._check_denials(role, metrics, str(exc))
                raise
            finally:
                ended_at = now()
                if overage:
                    self.delivery.charge()
            self._check_denials(role, metrics)
            resolved = [{"role": role, "session": self.sessions, **{key: item[key] for key in
                        ("tool", "by", "action", "paths")}} for item in metrics.refusals or ()]
            if resolved:
                # Kept before the handoff is read, so a resumption still tells the review.
                self.refusals += resolved
                self.delivery.execution.refused(resolved)
            try:
                handoff = self._read_result(role, own, before, start, justified)
                accept(handoff, own)
            except (DeliveryError, HumanWait) as exc:
                if not resolved:
                    raise
                # The delivery is incomplete, so the refused action may still be needed.
                raise PermissionDenied(f"{self.task.id}: {role} teve permissão recusada e não entregou o resultado "
                                       f"completo. Revise a recusa antes de continuar. Parado. {exc}") from exc
            result = (telemetry.CHANGES_REQUESTED if handoff.get("verdict") == "changes_requested"
                      else telemetry.ACCEPTED)
            return handoff
        except BaseException as exc:
            result, cause = outcome(exc), cause_of(exc)
            raise
        finally:
            self.delivery.records.record(record(metrics, result, cause, **reported))

    def _check_denials(self, role: str, metrics: Metrics, failure: str | None = None) -> None:
        """A session that failed never resolves a refusal."""
        reason = refusals.unresolved(metrics)
        if metrics.denials and (reason or failure):
            raise PermissionDenied(f"{self.task.id}: {role} teve {metrics.denials} permissão(ões) recusada(s). "
                                   f"Revise a recusa antes de continuar. Parado. {reason or failure}")

    def _read_result(self, role: str, own: str, before: str, start: str, justified: set[str]) -> dict:
        """Validate what the session committed. Only an incomplete handoff can be recovered."""
        head = clean_checkout(self.root).head
        changed = changes(self.root, before, head)
        outside = [path for path in changed if not in_scope(role, path, own, self.task.id)]
        if outside:
            raise ScopeViolation(f"{self.task.id}: {role} alterou arquivos fora do papel: {', '.join(outside)}. Parado.")
        if CONFIG in changed and agents_changed(self.root, before, head):
            # Only a person changes the agents, by a commit of its own accepted with run --resume --accept-config.
            raise ScopeViolation(f"{self.task.id}: {role} alterou o campo agents de {CONFIG}. Parado.")
        if BACKLOG in changed:
            # Checked before the state, so that a human wait does not skip it.
            known, updated = (parse_tasks(git(self.root, "show", f"{commit}:{BACKLOG}")) for commit in (before, head))
            validate_profiles(known, updated)
            validate_separations(known, updated)
        try:
            state = self._state()
        except HumanWait:
            # No handoff is read, so a review that waits for a person writes no line and decides none.
            if FINDINGS in changes(self.root, start, head):
                raise ScopeViolation(f"{self.task.id}: {role} alterou {FINDINGS} e terminou em espera humana. "
                                     "Parado.") from None
            raise
        if role not in REVIEWERS:
            # An improper state stops the cycle even when the handoff is also wrong.
            self._check_state(role, state, "IN_PROGRESS")
        if changed.get(own) in (None, "D"):
            raise RecoverableError(f"{self.task.id}: {role} não gravou {own} nesta sessão.")
        try:
            handoff = read_handoff(git(self.root, "show", f"{head}:{own}"), role, self.task.id, own)
        except ConfigError as exc:
            raise RecoverableError(str(exc)) from exc
        except UnicodeDecodeError:
            raise RecoverableError(f"{own}: o handoff precisa estar em UTF-8.") from None
        if handoff["version"] != HANDOFF_VERSION:
            raise RecoverableError(f"{own}: uma sessão nova grava o handoff na versão {HANDOFF_VERSION}.")
        if role in REVIEWERS:
            self._check_state(role, state, self._approval_state(role, handoff))
            self._check_findings(role, handoff, own, start)
        else:
            self._check_declaration(role, handoff, own, start, justified)
        return handoff

    def _check_findings(self, role: str, review: dict, own: str, start: str) -> None:
        """The lines of docs/FINDINGS.md that the review committed since the initial commit of the role."""
        def read(commit: str) -> str | None:
            if not git(self.root, "ls-tree", "--name-only", commit, "--", FINDINGS):
                return None
            try:
                return git(self.root, "show", f"{commit}:{FINDINGS}")
            except UnicodeDecodeError:
                raise DeliveryError(f"{own}: {FINDINGS} precisa estar em UTF-8.") from None

        written = sum((backlogged.added(read(stage["base"]), read(stage["commit"]))
                       for stage in self.stages if stage["role"] == role), Counter())
        new = backlogged.expected(review, self.task.id, handoff_number(self.task.id, role, own))
        backlogged.check(read(start), read("HEAD"), review, new, written, own)

    def _check_declaration(self, role: str, handoff: dict, own: str, start: str, justified: set[str]) -> None:
        """Git says which tests changed. The handoff only justifies them."""
        altered = self._altered(start)
        declared = {item["path"] for item in handoff.get("test_changes", ())}
        missing, surplus = altered - declared, declared - altered - justified
        if missing or surplus:
            # HEAD stays out of the reason, because it would hide a repeated failure.
            raise RecoverableError(f"{own}: test_changes de {role} difere dos testes existentes alterados desde "
                                   f"{start}. Testes sem justificativa: {listed(missing)}. "
                                   f"Declarações excedentes: {listed(surplus)}.")
        repeated = (declared & justified) - altered
        if repeated:
            print(f"Aviso: {own} declara de novo testes já justificados em etapa aceita e não alterados nesta: "
                  f"{listed(repeated)}", flush=True)

    def _approval_state(self, role: str, review: dict) -> str:
        """Only the approval that concludes the round marks DONE. The second review marks DONE on every approval,
        because its prompt never depends on the first verdict."""
        if second_approved(role, review):
            return "DONE"
        first = self.round_first if role == SECOND_REVIEWER else None
        return "DONE" if concludes(self.workflow["roles"], role, review, first) else "IN_PROGRESS"

    def _altered(self, start: str) -> set[str]:
        """Compare with the start of the role, so a later attempt still declares what an earlier one changed."""
        return existing_tests(changes(self.root, start, "HEAD"))

    def _check_state(self, role: str, state: str | None, expected: str) -> None:
        if state != expected:
            raise DeliveryError(f"{self.task.id}: {role} deixou o estado {state!r}; esperado {expected}. Parado.")

    def _state(self) -> str | None:
        content = (git(self.root, "show", f"HEAD:{BACKLOG}") if self.preview
                   else (self.root / BACKLOG).read_text(encoding="utf-8"))
        tasks = parse_tasks(content)
        BASELINE["check_pending_tasks"]([task for task in tasks if task.id != self.task.id])
        current = next((task for task in tasks if task.id == self.task.id), None)
        if current and current.state == "BLOCKED" and current.human_wait:
            # No review follows, so the next attempt must not inherit a weaker test.
            altered = existing_tests(changes(self.root, self.measured, git(self.root, "rev-parse", "HEAD")))
            if altered:
                raise DeliveryError(f"{self.task.id}: espera humana com testes existentes alterados sem revisão: "
                                    f"{', '.join(sorted(altered))}. Parado.")
            raise HumanWait
        return current.state if current else None

    def _check_minimum_profile(self) -> None:
        """Stop before the review when a changed path needs a profile above the task's, by the rules of the base."""
        config = project_config(self.root, self.base)
        if config is None:
            raise ScopeViolation(f"{self.task.id}: {CONFIG} do commit inicial é inválido; o perfil mínimo por caminho "
                                 "não pode ser conferido. Parado.")
        rules = config.get("minimum_profiles", ())
        if not rules:
            return
        level = profiles.level(self.workflow["name"])
        changed = changes(self.root, self.measured, git(self.root, "rev-parse", "HEAD"))
        above = sorted({rule["profile"] for rule in rules for path in changed
                        if profiles.level(rule["profile"]) > level and fnmatchcase(path, rule["path"])},
                       key=profiles.level)
        if above:
            raise ScopeViolation(f"{self.task.id}: a mudança exige o perfil {above[-1]} por minimum_profiles de "
                                 f"{CONFIG}, acima de {self.workflow['name']}. Parado antes da revisão.")

    def _check_plan(self, plan: dict, own: str) -> None:
        """A planned file exists in the commit of the session, unless the plan marks it as new."""
        recommended = plan.get("profile_recommendation")
        if recommended and profiles.level(recommended["profile"]) <= profiles.level(self.workflow["name"]):
            raise RecoverableError(f"{own}: profile_recommendation precisa ser maior que o perfil "
                                   f"{self.workflow['name']} da tarefa.")
        if plan["version"] not in PLAN_WITH_FILES:
            return
        missing = [item["path"] for item in plan["files"]
                   if not item.get("new") and not versionable(self.root, item["path"])]
        if missing:
            raise RecoverableError(f"{own}: arquivo do plano não encontrado, marque new se for novo: "
                                   f"{', '.join(missing)}.")

    def _check_tests(self, tested: dict, own: str) -> None:
        """The tests cover criteria of the accepted plan, checked before RED runs again."""
        unknown = sorted({criterion for item in tested.get("tests", ()) for criterion in item["criteria"]}
                         - set(self.criteria or ()))
        if unknown:
            raise RecoverableError(f"{own}: critério fora do plano em tests: {', '.join(unknown)}.")
        self.delivery.confirm_red(tested["red"])

    def _visible(self, role: str) -> list[dict]:
        """The accepted stages that a role is told about. Neither review learns about the other one."""
        hidden = {REVIEWER: SECOND_REVIEWER, SECOND_REVIEWER: REVIEWER}.get(role)
        return [stage for stage in self.stages if stage["role"] != hidden]

    def _facts(self, role: str, head: str, extra: Sequence[str]) -> list[str]:
        """What the Runner checked in Git and in its own gates, before the session opens. No output or free text."""
        lines = [f"## {FACTS}", f"Commit inicial da tarefa: {self.base}", f"Commit atual: {head}"]
        for stage in self._visible(role):
            changed = changes(self.root, stage["base"], stage["commit"])
            lines.append(f"Etapa aceita: {stage['role']} · {stage['handoff']} · {stage['base']}..{stage['commit']} · "
                         + (", ".join(f"{status} {path}" for path, status in sorted(changed.items())) or "nenhum"))
        added = removed = files = 0
        for row in git(self.root, "diff", "--numstat", "--no-renames", self.measured, head).splitlines():
            plus, minus, _ = row.split("\t", 2)
            files += 1
            added += int(plus) if plus.isdigit() else 0
            removed += int(minus) if minus.isdigit() else 0
        since = f"da tarefa sobre a origem {self.measured}" if self.measured != self.base else "desde o commit inicial"
        lines += [f"Diferença {since}: {files} arquivo(s) · +{added} · -{removed}", self.red]
        lines += [f"Integração recusada: {item['review']} · origem {item['source']} · atualização {item['commit']} · "
                  f"conflitos: {listed(item['conflicts'])}" for item in self.integrations]
        ran = [event for event in self.delivery.records.events
               if event["event"] == "gate" and event.get("task") == self.task.id]
        lines += [f"Gate executado: {event['commit']} · {event['gate']} · {event['status']} · "
                  f"{event['duration_seconds'] or 0:.1f}s" for event in ran] or [
            "Gates da etapa task executados pelo Runner: nenhum nesta execução; a confirmação do RED fica na linha RED"]
        history = altered_tests(self.root, self.stages)
        lines.append(f"Testes existentes alterados: {listed(history)}")
        lines += [f"Mudança em teste existente: {path} · {stage['role']} · "
                  f"{'remoção' if stage['removed'] else 'alteração'} · {stage['base']}..{stage['commit']} · "
                  f"{stage['handoff']}" for path, stages in sorted(history.items()) for stage in stages]
        if role in REVIEWERS:
            # As in _visible, neither review learns about the other one.
            other = {REVIEWER: SECOND_REVIEWER, SECOND_REVIEWER: REVIEWER}[role]
            lines += [refusals.line(item) for item in self.refusals if item["role"] != other]
        return [*lines, *extra]

    def _claims(self, role: str, extra: Sequence[str]) -> list[str]:
        """Conclusions of earlier roles, each with the handoff it comes from."""
        return [f"## {CLAIMS}",
                f"Handoffs anteriores: {', '.join(stage['handoff'] for stage in self._visible(role)) or 'nenhum'}",
                *([self.exception] if self.exception else []), *extra,
                *(code_limits.claims(self.root, self.measured, git(self.root, "rev-parse", "HEAD"))
                  if role in REVIEWERS else [])]

    def _requirement(self) -> list[str]:
        """The backlog row and its linked sections at the initial commit, and their difference up to HEAD."""
        def show(revision: str, path: str) -> str | None:
            try:
                return git(self.root, "show", f"{revision}:{path}")
            except Exception:
                return None

        def row(text: str | None) -> str | None:
            return task_row(text, self.task.id)

        def stateless(line: str | None) -> str | None:
            return None if line is None else "|".join(cell for index, cell in enumerate(line.split("|")) if index != 2)

        lines = [f"## {REQUIREMENT}", f"Commit do requisito: {self.base}"]
        original, current = row(show(self.base, BACKLOG)), row(show("HEAD", BACKLOG))
        if original is None:
            return [*lines, f"Linha da tarefa em {BACKLOG} no commit inicial: inexistente"]
        lines += [f"Linha da tarefa em {BACKLOG}:", *quoted([original])]
        diffs = []
        if stateless(original) != stateless(current):
            diffs += difflib.unified_diff([original], [current] if current else [], BACKLOG, BACKLOG, lineterm="")
        for path, anchor in linked_sections(original):
            before = section(show(self.base, path), anchor)
            if before is None:
                lines.append(f"Seção {path}#{anchor} no commit inicial: inexistente")
                continue
            lines += [f"Seção {path}#{anchor}:", *quoted(before)]
            after = section(show("HEAD", path), anchor)
            if before != after:
                diffs += difflib.unified_diff(before, after or [], path, path, lineterm="")
        lines.append(f"Requisito alterado desde o commit inicial: {'sim' if diffs else 'não'}")
        return [*lines, *diffs]

    def _unplanned(self, deviations: set[str]) -> str:
        """Files that the accepted developer stages changed outside the plan without a declared deviation."""
        if self.planned is None:
            return "não verificado"
        changed = {path for stage in self.stages if stage["role"] == DEVELOPER
                   for path in changes(self.root, stage["base"], stage["commit"])}
        return listed(path for path in changed - self.planned - deviations
                      if path not in TRACKING and not path.startswith(f"{HANDOFFS}/"))

    def _check_development(self, developed: dict, own: str, findings: list[str]) -> None:
        answered = [item["finding"] for item in developed.get("resolutions", ())]
        if sorted(answered) != sorted(findings):
            raise RecoverableError(f"{own}: responda exatamente aos achados da revisão "
                                   f"({', '.join(findings) or 'nenhum'}).")
        marked = self._marked()
        if marked:
            raise RecoverableError(f"{own}: restam marcadores de conflito em {', '.join(marked)}.")
        missing = [path for path in developed["evidence"] if not versionable(self.root, path)]
        if missing:
            raise RecoverableError(f"{own}: evidência não encontrada: {', '.join(missing)}.")
        self.delivery.check_gates(self.root)
        self._check_feature()

    def _marked(self) -> list[str]:
        """Paths of the conflicts of the integrations that still hold a marker of Git."""
        paths = dict.fromkeys(path for item in self.integrations for path in item["conflicts"])
        if not paths:
            return []
        found = subprocess.run(["git", "grep", "-I", "-l", "-z", "-E", "^(<{7}|>{7}) ", "HEAD", "--",
                                *(f":(literal){path}" for path in paths)], cwd=self.root, capture_output=True)
        return [name.partition(":")[2] for name in found.stdout.decode("utf-8", errors="replace").split("\0") if name]

    def _check_feature(self) -> None:
        """The feature stage runs after the task stage, before any review, when the profile requires it."""
        if "feature" in self.workflow["gates"]:
            self.delivery.check_feature(self.root)

    def _check_review(self, review: dict, own: str, exempt: bool, altered: set[str],
                      previous: dict[str, str | None]) -> None:
        if {item["path"] for item in review.get("test_changes", ())} != altered:
            raise DeliveryError(f"{own}: test_changes precisa avaliar exatamente os testes existentes alterados "
                                f"({listed(altered)}).")
        if ("exception" in review) != exempt:
            raise DeliveryError(f"{own}: avalie a exceção ao RED em exception somente quando ela existir.")
        self._check_criteria(review, own)
        answered = {item["finding"]: item["status"] for item in review.get("previous_findings", ())}
        if sorted(answered) != sorted(previous):
            raise DeliveryError(f"{own}: previous_findings precisa avaliar exatamente os achados da revisão anterior "
                                f"({', '.join(previous) or 'nenhum'}).")
        current = {item["id"] for item in review.get("findings", ())}
        persisting = {finding for finding, status in answered.items() if status == "persists"}
        if persisting - current or (set(answered) - persisting) & current:
            raise DeliveryError(f"{own}: repita em findings somente os achados anteriores marcados persists "
                                f"({listed(persisting)}).")
        self._check_severity(review, own, previous)

    def _check_severity(self, review: dict, own: str, previous: dict[str, str | None]) -> None:
        """A persisting finding keeps or raises its severity, so none leaves the correction by being lowered."""
        lowered = [item["id"] for item in review.get("findings", ())
                   if previous.get(item["id"]) and SEVERITY_ORDER.index(item["severity"])
                   < SEVERITY_ORDER.index(previous[item["id"]])]
        if lowered:
            raise DeliveryError(f"{own}: achados que persistem não podem ter a severidade reduzida: "
                                f"{', '.join(lowered)}. Marque resolved e abra outro achado para o que resta.")

    def _check_criteria(self, review: dict, own: str) -> None:
        """The review judges each criterion of the plan once, and a finding names one of them or none."""
        judged = [item["criterion"] for item in review["criteria"]]
        expected = self.criteria if self.criteria is not None else [f"C{number}" for number in range(1, len(judged) + 1)]
        if sorted(judged) != sorted(expected):
            raise DeliveryError(f"{own}: criteria precisa avaliar exatamente os critérios do plano "
                                f"({', '.join(expected)}).")
        unknown = [item["id"] for item in review.get("findings", ()) if item["criterion"] not in (None, *expected)]
        if unknown:
            raise DeliveryError(f"{own}: achados com critério fora do plano: {', '.join(unknown)}.")
