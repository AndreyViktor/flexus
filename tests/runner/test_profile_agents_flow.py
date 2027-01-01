"""Agents of the profile in the flow: the sessions, the state, the checks before the first session and the change made by
a session. Real Git and gates, simulated sessions, as in the other flow tests."""
from dataclasses import replace
import json
import unittest
from unittest.mock import patch

from flexus_config.configuration import ConfigError
from flexus_config import workflows as profiles
from providers import HARNESSES, Agent, HarnessError
from runner.delivery.outcomes import ScopeViolation
from runner.machine.state import Execution
from delivery_case import DEVELOPER, FULL, REVIEWER, ROLES, SECOND, DeliveryCase

CLAUDE = HARNESSES["claude-code"]


class ProfileAgentsFlowTests(DeliveryCase):
    def setUp(self):
        super().setUp()
        self.base = {role: Agent(CLAUDE, f"model-{role}") for role in (*ROLES, SECOND)}
        self.own = {}
        self.agents_of = lambda name: {**self.base, **self.own.get(name, {})}

    def rows(self, *markers):
        self.backlog(*(f"T{number:03} | TODO | — | somar valores | {marker}total soma a lista"
                       for number, marker in enumerate(markers, 1)))

    def test_sessions_and_state_use_the_agents_of_the_profile(self):
        # C2: the state describes what the sessions used.
        self.own["standard"] = {DEVELOPER: Agent(CLAUDE, "model-standard", "high")}
        self.execution = Execution(self.root / ".git/flexus-state", {
            "project": str(self.root), "branch": "main", "purpose": "implementation",
            "base": self.git("rev-parse", "HEAD"), "runtime": "0" * 40, "harness": "claude-code",
            "authorizations": {"recoveries": 0, "logs": False, "overage": False}},
            {role: agent.described() for role, agent in self.base.items()})
        self.run_task()
        self.assertEqual([session["model"] for session in self.sessions],
                         ["model-technical_planner", "model-tester", "model-standard", "model-reviewer"])
        document = json.loads(self.read(".git/flexus-state/current.json"))
        self.assertEqual(document["task"]["agents"], {
            **{role: agent.described() for role, agent in self.base.items()},
            DEVELOPER: {"harness": "claude-code", "model": "model-standard", "effort": "high"}})

    def test_resolved_agents_of_the_second_review_must_differ(self):
        # C4: the aliases may differ while the harness runs the same model for both.
        self.feature_check = True
        self.rows("[FLUXO:critical] risco. ")
        self.own["critical"] = {SECOND: self.base[REVIEWER]}
        with self.assertRaisesRegex(ConfigError, r"workflows\.critical"):
            self.run_task()
        self.assertEqual(self.sessions, [])

    def test_profile_of_a_later_task_is_checked_before_the_first_session(self):
        # C3: the second task has a policy that its own agent refuses. Out of --tasks, it blocks nothing.
        self.rows("", "[FLUXO:lightweight] pequena. ")
        self.own["lightweight"] = {DEVELOPER: Agent(CLAUDE, "claude-opus-5-6", "high", "reasoning")}
        defaults = profiles.defaults()
        policy = {**defaults, "lightweight": {**defaults["lightweight"], "escalation": {
            DEVELOPER: [{"failures": 1, "model": "coding"}]}}}
        with patch.object(profiles, "defaults", return_value=policy):
            for selected in (None, ["T001", "T002"]):
                with self.subTest(selected), self.assertRaisesRegex(ConfigError, "lightweight.escalation.developer"):
                    self.run_task(selected=selected)
            self.assertEqual(self.sessions, [])
            self.run_task(selected=["T001"])
        self.assertEqual(self.roles(), FULL)

    def test_harness_used_only_by_a_later_profile_is_checked_before_the_first_session(self):
        # C3: without this check the cycle would stop at the second task.
        self.rows("", "[FLUXO:lightweight] pequena. ")
        self.own["lightweight"] = {DEVELOPER: replace(self.base[DEVELOPER], harness=HARNESSES["codex"])}
        with patch.object(HARNESSES["codex"], "check", side_effect=HarnessError("codex ausente")), \
                self.assertRaisesRegex(HarnessError, "codex ausente"):
            self.run_task()
        self.assertEqual(self.sessions, [])

    def test_session_that_changes_the_agents_of_a_profile_stops_the_cycle(self):
        # C5: any profile counts, not only the one of the task.
        def change():
            self.write("flexus.yaml", "workflows: {critical: {agents: {developer: {effort: max}}}}\n")
            self.implement()

        with self.assertRaisesRegex(ScopeViolation, "agents de flexus.yaml"):
            self.run_task(developer=[change])


if __name__ == "__main__":
    unittest.main()
