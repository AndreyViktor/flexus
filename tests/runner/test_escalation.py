"""Escalation of a role after the authorized delivery failures: the session opened by the trigger uses the step's agent, and a
profile without the policy keeps the agent of the role. Real Git and gates, simulated sessions, as in the other flow tests.

The policy replaces the default profiles, which the Delivery reads when no workflows are given.
"""
import unittest
from unittest.mock import patch

from flexus_config import workflows as profiles
from flexus_config.configuration import ConfigError
from providers import HARNESSES, Agent
from delivery_case import DEVELOPER, DeliveryCase

MISSING_EVIDENCE = "docs/evidence/ausente.md"
BASE = Agent(HARNESSES["claude-code"], "claude-haiku-5-5", None, "efficient")


def with_policy(escalation):
    """The default profiles with the escalation policy of the standard profile."""
    defaults = profiles.defaults()
    return {**defaults, "standard": {**defaults["standard"], "escalation": escalation}}


class EscalationFlowTests(DeliveryCase):
    def setUp(self):
        super().setUp()
        self.recoveries = 1

    def developer_aliases(self):
        """The alias configured for each developer session, in order."""
        return [record.alias for record in self.records.records if record.role == DEVELOPER]

    def test_failure_of_the_developer_escalates_the_recovery_session(self):
        # C1: the failure of the first developer session is a delivery failure; the recovery session uses the step.
        policy = with_policy({DEVELOPER: [{"failures": 1, "model": "reasoning"}]})
        with patch.object(profiles, "defaults", return_value=policy):
            self.run_task(agents={DEVELOPER: BASE}, developer=[lambda: self.implement(evidence=[MISSING_EVIDENCE])])
        self.assertEqual(self.developer_aliases(), ["efficient", "reasoning"])

    def test_profile_without_policy_keeps_the_agent_of_the_role(self):
        # C1: without escalation, the recovery session runs with the agent of the role, as before.
        self.run_task(agents={DEVELOPER: BASE}, developer=[lambda: self.implement(evidence=[MISSING_EVIDENCE])])
        self.assertEqual(self.developer_aliases(), ["efficient", "efficient"])

    def test_exact_version_escalates_only_the_effort(self):
        # An exact version has no alias. The step keeps it and raises the effort.
        exact = Agent(HARNESSES["claude-code"], "claude-opus-4-6", "medium", None)
        policy = with_policy({DEVELOPER: [{"failures": 1, "effort": "high"}]})
        with patch.object(profiles, "defaults", return_value=policy):
            self.run_task(agents={DEVELOPER: exact}, developer=[lambda: self.implement(evidence=[MISSING_EVIDENCE])])
        self.assertEqual([(record.model, record.alias, record.effort) for record in self.records.records
                          if record.role == DEVELOPER],
                         [("claude-opus-4-6", None, "medium"), ("claude-opus-4-6", None, "high")])

    def test_step_that_the_version_would_not_apply_opens_no_session(self):
        # The CLI runs xhigh as high in this version, without a word.
        exact = Agent(HARNESSES["claude-code"], "claude-opus-4-6", "medium", None)
        for step, message in (({"failures": 1, "effort": "xhigh"}, "claude-opus-4-6 não aplica o esforço xhigh"),
                              ({"failures": 1, "model": "frontier"}, "versão exata")):
            with self.subTest(step), patch.object(profiles, "defaults", return_value=with_policy({DEVELOPER: [step]})):
                with self.assertRaisesRegex(ConfigError, message):
                    self.run_task(agents={DEVELOPER: exact})
                self.assertEqual(self.records.records, [])


if __name__ == "__main__":
    unittest.main()
