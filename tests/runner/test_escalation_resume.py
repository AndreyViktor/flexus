"""Escalation in the recorded state: causes that do not escalate, a task escalated and resumed after quota, the recorded
policy on resumption and the preview of the escalated agent. Real Git and gates, simulated sessions, a state on disk."""
import contextlib
import io
import unittest
from unittest.mock import patch

from flexus_config import workflows as profiles
from providers import HARNESSES, HarnessError
from providers.contract import Waiting
from runner import report
from runner.cycle import cycle
from runner.delivery.delivery import Delivery
from runner.records import report_sections
from runner.records.telemetry import Telemetry
from delivery_case import BACKLOG, DEVELOPER, PLANNER
from test_escalation import BASE, MISSING_EVIDENCE, with_policy
from test_report import inputs
from test_resume import ResumeCase

CODING = HARNESSES["claude-code"].models["coding"]


def quota():
    raise HarnessError("sem recurso", "quota")


class EscalationStateTests(ResumeCase):
    def setUp(self):
        super().setUp()
        self.start = self.git("rev-parse", "HEAD")

    def escalations(self):
        return [event for event in self.records.events if event["event"] == "escalation"]

    def aliases(self, role):
        return [record.alias for record in self.records.records if record.role == role]

    def test_causes_other_than_delivery_never_escalate(self):
        # C4: one subTest per cause, with failures 1 in the role that stops. Only a recovered delivery failure counts.
        def outside():
            self.plan()
            self.write("product.py", "alterado = True\n")

        def human():
            self.state("BLOCKED")
            self.replace(BACKLOG, "total soma a lista", "[AGUARDA_HUMANO] decidir")

        def unpaid():
            self.overage[3] = True  # Paid extra usage without authorization, before the recovery.
            self.implement(evidence=[MISSING_EVIDENCE])

        repeated = lambda: self.plan(criteria=[])
        for cause, role, sessions, waits in (
            ("quota", DEVELOPER, [quota], True),
            ("provider", DEVELOPER, [lambda: (_ for _ in ()).throw(HarnessError("x", "provider"))], True),
            ("configuration", PLANNER, [lambda: (_ for _ in ()).throw(HarnessError("x", "configuration"))], False),
            ("permission", DEVELOPER, [unpaid], False),
            ("security", PLANNER, [outside], False),
            ("human", PLANNER, [human], False),
        ):
            with self.subTest(cause):
                self.rewind(self.start)
                self.records, self.overage = Telemetry(), {}
                policy = with_policy({role: [{"failures": 1, "model": "coding"}]})
                with patch.object(profiles, "defaults", return_value=policy), \
                        contextlib.redirect_stdout(io.StringIO()):
                    try:
                        self.execute(agents={role: BASE}, **{role: sessions})
                    except (Exception, KeyboardInterrupt):
                        pass
                    self.assertEqual(self.load()["cause"], cause)
                    self.assertNotIn("failures", self.load()["task"])
                    self.assertNotIn("escalated", self.load()["task"])
                    if waits:
                        # As run --resume --now, so the provider wait need not pass.
                        real = cycle.recorded_execution
                        with patch.object(cycle, "recorded_execution",
                                          lambda execution: real(execution, early=True)):
                            self.resume(agents={role: BASE})
                self.assertEqual(self.escalations(), [])
                self.assertEqual(set(self.aliases(role)), {"efficient"})
        with self.subTest("no_progress"):
            # The first failure counts one and escalates the next session; the repeated one adds no session.
            self.rewind(self.start)
            self.records, self.recoveries = Telemetry(), 3
            policy = with_policy({PLANNER: [{"failures": 1, "model": "coding"}]})
            with patch.object(profiles, "defaults", return_value=policy), contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaisesRegex(RuntimeError, "sem progresso"):
                    self.execute(agents={PLANNER: BASE}, technical_planner=[repeated] * 2)
            self.assertEqual((self.load()["cause"], self.load()["task"]["failures"]), ("no_progress", {PLANNER: 1}))
            self.assertEqual(self.aliases(PLANNER), ["efficient", "coding"])
            self.assertEqual(len(self.escalations()), 1)

    def test_escalated_task_interrupted_by_quota_resumes_with_the_escalated_agent(self):
        # C5: failures and escalated in the state, validated by the schema on every write; the resumed session repeats
        # the escalated agent and the event; the report lists both.
        policy = with_policy({DEVELOPER: [{"failures": 1, "model": "coding"}]})
        with patch.object(profiles, "defaults", return_value=policy):
            with self.assertRaises(Waiting), contextlib.redirect_stdout(io.StringIO()):
                self.execute(agents={DEVELOPER: BASE},
                             developer=[lambda: self.implement(evidence=[MISSING_EVIDENCE]), quota])
        task = self.load()["task"]
        self.assertEqual(task["failures"], {DEVELOPER: 1})
        escalated = task["escalated"][DEVELOPER]
        self.assertEqual((escalated["original"]["model"], escalated["used"]["model"], escalated["reason"],
                          escalated["count"]), (BASE.model, CODING, "delivery", 1))
        # A different policy in the Delivery does not replace the recorded one (C6).
        other = with_policy({DEVELOPER: [{"failures": 1, "model": "frontier"}]})
        with patch.object(profiles, "defaults", return_value=other):
            self.assertIn(f"Próxima sessão: {DEVELOPER} · Claude Code · {CODING}", self.escalated_preview())
            self.resume(agents={DEVELOPER: BASE})
        self.assertEqual(self.aliases(DEVELOPER), ["efficient", "coding", "coding"])
        events = self.escalations()
        self.assertEqual(len(events), 2)
        self.assertEqual({(event["original"]["model"], event["used"]["model"]) for event in events},
                         {(BASE.model, CODING)})
        self.assertEqual(len(report_sections.escalations(self.records.events)), 2)
        document = report.build(inputs([], self.records.events))
        self.assertEqual(len(document["escalations"]), 2)
        self.assertIn("## Escalonamentos", report.markdown(document))

    def escalated_preview(self):
        """run --resume --dry-run with the agents of the task, which opens no session."""
        def unused(*_):
            self.fail("o dry-run não abre sessão")

        document, execution = self.recorded()
        agents = {role: BASE if role == DEVELOPER else agent for role, agent in self.agents().items()}
        delivery = Delivery(self.root, agents, unused, unused, unused, recoveries=self.recoveries,
                            execution=execution)
        with contextlib.redirect_stdout(io.StringIO()) as output:
            cycle.run(self.root, document["cycle"]["limit"], True, None, delivery=delivery, check_clean_git=unused,
                      execution=execution, resume=document)
        return output.getvalue()

    def agents(self):
        from providers import Agent
        from delivery_case import ROLES
        return {role: Agent(HARNESSES["claude-code"], f"model-{role}") for role in ROLES}


if __name__ == "__main__":
    unittest.main()
