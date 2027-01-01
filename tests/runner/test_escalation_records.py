"""Escalation recorded and bounded: the correction trigger, the state and the escalation event, the report, the limit
of recoveries and the refusal of an alias that the harness lacks. Real Git and gates, simulated sessions."""
import unittest
from unittest.mock import patch

from flexus_config import workflows as profiles
from flexus_config.configuration import ConfigError
from providers import HARNESSES, Agent
from runner.records import report_sections
from delivery_case import DEVELOPER, DeliveryCase

from test_escalation import BASE, MISSING_EVIDENCE, with_policy

CODEX = HARNESSES["codex"]


class EscalationRecordTests(DeliveryCase):
    def setUp(self):
        super().setUp()
        self.recoveries = 1

    def developer_agents(self):
        return [(record.alias, record.model) for record in self.records.records if record.role == DEVELOPER]

    def test_correction_trigger_escalates_the_developer_of_the_correction(self):
        # C1: corrections 1 → the developer opened after the first correction uses the step.
        policy = with_policy({DEVELOPER: [{"corrections": 1, "model": "coding"}]})
        with patch.object(profiles, "defaults", return_value=policy):
            self.run_task(agents={DEVELOPER: BASE}, developer=[self.implement, self.correct],
                          reviewer=[lambda: self.request_changes("R1"), self.review])
        self.assertEqual([alias for alias, _ in self.developer_agents()], ["efficient", "coding"])
        self.assertEqual(self.developer_agents()[1][1], HARNESSES["claude-code"].models["coding"])

    def test_escalation_is_recorded_in_the_events_and_the_report(self):
        # C5: one escalation event with original, used, reason and count, and its row in the report section.
        policy = with_policy({DEVELOPER: [{"failures": 1, "model": "coding"}]})
        with patch.object(profiles, "defaults", return_value=policy):
            self.run_task(agents={DEVELOPER: BASE}, developer=[lambda: self.implement(evidence=[MISSING_EVIDENCE])])
        events = [event for event in self.records.events if event["event"] == "escalation"]
        self.assertEqual(len(events), 1)
        self.assertEqual((events[0]["original"]["model"], events[0]["used"]["model"], events[0]["reason"],
                          events[0]["count"]),
                         (BASE.model, HARNESSES["claude-code"].models["coding"], "delivery", 1))
        rows = report_sections.escalations(self.records.events)
        self.assertEqual([(row["role"], row["reason"]) for row in rows], [(DEVELOPER, "delivery")])

    def test_step_beyond_the_recovery_limit_is_never_used(self):
        # C2: with one recovery, the step of the second failure is never reached and no session is added.
        policy = with_policy({DEVELOPER: [{"failures": 1, "model": "coding"}, {"failures": 2, "model": "frontier"}]})
        failing = [lambda: self.implement(evidence=[MISSING_EVIDENCE]),
                   lambda: self.implement(evidence=["docs/evidence/outra.md"])]
        with patch.object(profiles, "defaults", return_value=policy):
            with self.assertRaisesRegex(RuntimeError, "limite de 1 recuperações"):
                self.run_task(agents={DEVELOPER: BASE}, developer=failing)
        self.assertEqual([alias for alias, _ in self.developer_agents()], ["efficient", "coding"])

    def test_policy_below_the_resolved_agent_is_refused_before_any_session(self):
        # C3: the Delivery checks the policy against the resolved agents, here a frontier base and an efficient step.
        policy = with_policy({DEVELOPER: [{"failures": 1, "model": "efficient"}]})
        base = Agent(CODEX, CODEX.models.get("coding", "gpt"), None, "frontier")
        with patch.object(profiles, "defaults", return_value=policy):
            with self.assertRaisesRegex(ConfigError, r"escalation\.developer"):
                self.run_task(agents={DEVELOPER: base})
        self.assertEqual(self.sessions, [])

    def test_alias_missing_in_the_harness_of_the_role_is_refused_before_any_session(self):
        # C3: a harness without the alias of the step cannot run it.
        harness = HARNESSES["claude-code"]
        policy = with_policy({DEVELOPER: [{"failures": 1, "model": "frontier"}]})
        models = {alias: model for alias, model in harness.models.items() if alias != "frontier"}
        with patch.object(profiles, "defaults", return_value=policy), patch.object(harness, "models", models):
            with self.assertRaisesRegex(ConfigError, r"escalation\.developer: o alias frontier"):
                self.run_task(agents={DEVELOPER: BASE})
        self.assertEqual(self.sessions, [])


if __name__ == "__main__":
    unittest.main()
