"""A resumed role is adopted before its evidence repeats: the state reads running at the first gate of the resumption.

Evidence that refuses the resumption then leaves a new stop, with its own cause.
"""
import os
from unittest.mock import patch

from delivery_case import DEVELOPER, RED_TEST, REVIEWER, case
from runner.records.telemetry import Telemetry
from test_resume import ResumeCase

# The environment decides what the test of the fixture sees, so the same commit passes or fails.
SWITCHED = ("import os; self.assertEqual((product.total([1, 2]) or int(os.environ.get('FLEXUS_GREEN', '0')))"
            " + int(os.environ.get('FLEXUS_BREAK', '0')), 3)")


class ResumeStartTests(ResumeCase):
    def switched_red(self):
        self.red()
        self.write(RED_TEST, case("Total", SWITCHED))

    def observed(self, name):
        """Resume, keeping what was recorded and the state on disk at the first event of this name."""
        seen = []

        def observe(event):
            if not seen and event["event"] == name:
                seen.append((self.load()["state"], [item["event"] for item in self.records.events]))

        self.records = Telemetry(observer=observe)
        result, _ = self.resume()
        self.assertEqual((result, len(seen)), (0, 1))
        return seen[0]

    def test_resumed_role_is_running_at_its_first_gate(self):
        # T136 C1: the reviewer is interrupted, and the gates of the developer commit repeat on resumption.
        self.interrupted((4, "before"))
        state, recorded = self.observed("gate")
        self.assertEqual((state, recorded[:2]), ("running", ["task_start", "resume"]))
        self.assertNotIn("session", recorded)

    def test_resumed_developer_is_running_when_the_red_repeats(self):
        # T136 C1
        self.interrupted((3, "before"))
        state, recorded = self.observed("red")
        self.assertEqual((state, recorded[:2]), ("running", ["task_start", "resume"]))
        self.assertNotIn("session", recorded)

    def test_refused_evidence_stops_with_its_cause_and_can_be_resumed_again(self):
        # T136 C3
        start = self.git("rev-parse", "HEAD")
        for session, variable, message, role in ((4, "FLEXUS_BREAK", "Gate unit falhou", REVIEWER),
                                                 (3, "FLEXUS_GREEN", "RED não confirmado", DEVELOPER)):
            with self.subTest(variable):
                self.rewind(start)
                self.interrupted((session, "before"), tester=[self.switched_red])
                with patch.dict(os.environ, {variable: "3"}):
                    self.assertRefused(message, stopped=("stopped", "delivery"))
                self.assertEqual(self.load()["task"]["recoveries_left"], self.recoveries)
                result, _ = self.resume()
                self.assertEqual((result, self.roles()[0], self.load()["state"]), (0, role, "finished"))
