"""Deliver one task through separate role sessions joined by validated handoffs.

The Runner owns the order, the RED and GREEN executions and the limits. The meaning of a plan, a test or a review
belongs to the roles.
"""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Callable

from flexus_config import workflows as profiles
from flexus_config.configuration import ConfigError
from flexus_config.workflows import MAX_RECOVERIES
from providers import Agent
from runner.context.prompt import CLAIMS, FACTS, REQUIREMENT, failed_note
from runner.cycle.backlog import BASELINE, Task, parse_tasks
from runner.cycle.reading import git
from runner.cycle.refs import completed_ref, discard_confirmations, ref_at, task_base_ref, update_commits
from runner.delivery.flow import Flow, raised
from runner.delivery.handoffs import HANDOFF_VERSION, read_handoff
from runner.delivery.outcomes import (DeliveryError, HumanWait, NoProgress, OverageNotAuthorized, RecoverableError,
                                      _Reached, refused)
from runner.delivery.resumption import MAX_CORRECTIONS, Resumption, check_record, open_commits, repeated_evidence
from runner.delivery.roles import (BACKLOG, PLANNER, REVIEWER, ROLES, SECOND_REVIEWER, TEST_FILE, TRACKING,
                                   altered_tests, handoff_path)
from runner.delivery.session import open_session
from runner.machine.state import DONE, HUMAN_WAIT, VERIFICATION, Execution
from runner.records import telemetry

# The cycle and the tests import these from here, wherever each one is defined.
__all__ = ("BACKLOG", "CLAIMS", "Delivery", "DeliveryError", "FACTS", "HANDOFF_VERSION", "MAX_CORRECTIONS",
           "MAX_RECOVERIES", "NoProgress", "PLANNER", "REQUIREMENT", "ROLES", "RecoverableError", "TEST_FILE", "TRACKING",
           "altered_tests", "completed_ref", "discard_confirmations", "failed_note", "open_session", "read_handoff",
           "ref_at", "task_base_ref")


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
        except HumanWait as exc:
            self._wait(task, exc)

    def resume(self, task: Task, document: dict) -> None:
        """Continue a recorded delivery, with new sessions only from the pending role on."""
        BASELINE["check_clean_git"](self.root)
        try:
            Flow(self, task, self._recorded(task, document)).run()
        except HumanWait as exc:
            # Without a new session, the cycle must verify the wait before it adopts the document.
            self._wait(task, exc)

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
                         *([f"Entrega em commit válida: {point.committed} segue sem sessão nova de {point.role}. Só "
                            "abre a sessão abaixo se o RED ou os gates a reprovarem."] if point.committed else []),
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
            review, approval = resumption.accepted[-1]
            record = document["task"]
            roles = [*record["roles"][:-1], {**review, "commit": None, "handoff": None}]
            record = {**record, "stage": VERIFICATION, "roles": roles, "approved_commit": review["base"]}
            resumption = Resumption({**document, "task": record}, resumption.accepted[:-1], review["base"],
                                    reopened=approval)
        return replace(resumption, commits=open_commits(self.root, task.id, resumption, self.execution.refs))

    def _wait(self, task: Task, reached: HumanWait) -> None:
        self.execution.wait()
        print(f"{task.id}: fluxo interrompido por espera humana.{reached.probable}", flush=True)
