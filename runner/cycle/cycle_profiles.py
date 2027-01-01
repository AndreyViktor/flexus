"""Workflow profile of each task of a cycle: the profile that it selects, its agents and the checks of the delivery."""
from __future__ import annotations

from typing import TYPE_CHECKING

from flexus_config import workflows as profiles
from runner.cycle.backlog import Task

if TYPE_CHECKING:
    from runner.cycle.cycle import Executor


class CycleProfiles:
    """Workflows are the effective profiles of the configuration, or the defaults when absent."""

    def __init__(self, workflows: dict | None, delivery: Executor | None):
        self.workflows = workflows if workflows is not None else profiles.defaults()
        for name, profile in self.workflows.items():
            profiles.check_floor(name, profile)
        self.delivery = delivery
        # Only a delivery that resolves the agents of each profile has it.
        self.agents_of = getattr(delivery, "agents_of", None)

    def described(self, task: Task) -> list[str]:
        name, _, _ = profiles.selected(task)
        lines = profiles.describe(task.id, name, self.workflows[name])
        if self.agents_of:
            resolved = self.agents_of(name)
            roles = self.workflows[name]["roles"]
            if any(resolved[role] != self.delivery.agents[role] for role in roles):
                # The cycle already shows agents resolved, so only a profile that differs repeats its roles.
                lines += [f"{task.id}: agente resolvido de {role}: {resolved[role]}" for role in roles]
        return lines

    def check(self, tasks: list[Task]) -> None:
        """Refuse, before the first session, a profile of a task that the cycle may run."""
        if hasattr(self.delivery, "check_profiles"):
            names = dict.fromkeys(profiles.selected(task)[0] for task in tasks)
            self.delivery.check_profiles([profiles.record(name, self.workflows[name]) for name in names])

    def opened(self, task: Task) -> tuple[dict, dict | None]:
        """The record of the profile that a task opens with and its agents, checked before the task is recorded."""
        name, origin, reason = profiles.selected(task)
        workflow = profiles.record(name, self.workflows[name], origin, reason)
        if hasattr(self.delivery, "check_profile"):
            self.delivery.check_profile(workflow)
        agents = ({role: agent.described() for role, agent in self.agents_of(name).items()}
                  if self.agents_of else None)
        return workflow, agents
