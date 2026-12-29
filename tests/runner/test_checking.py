"""Check a delivery with the command that a session runs last, and compare its reason with the Runner's refusal (T113)."""
import subprocess
import sys
import unittest
from unittest.mock import patch

from delivery_case import BACKLOG, DEVELOPER, FULL, RED_TEST, REVIEWER, ROOT, SECOND, case, finding
from test_resume import ResumeCase

COMMAND = ROOT / "scripts" / "flexus-worktree.py"


class CheckingCase(ResumeCase):
    """Deliveries of the role flow with real Git and simulated sessions, checked by the command after each commit."""

    def setUp(self):
        super().setUp()
        # Without recoveries, each refusal stops the cycle with its own reason.
        self.recoveries = 0
        self.checks = []

    def run_task(self, **overrides):
        # execute() clears the hooks before the cycle starts, so the check is installed here.
        self.after_commit = self.check
        return super().run_task(**overrides)

    def check(self):
        """Run the command on the commit of the session. It receives the project and the commit before the session."""
        before = self.sessions[-1]["before"]
        done = subprocess.run([sys.executable, "-I", "-B", str(COMMAND), "_check", str(self.root), before],
                              cwd=self.root, capture_output=True, text=True)
        self.checks.append((done.returncode, (done.stdout + done.stderr).splitlines()))

    def refused(self, **overrides):
        """The cycle stops with a refusal. The command of the refused session exits 1 and prints the same reason."""
        with self.assertRaises((RuntimeError, ValueError)) as raised:
            self.execute(**overrides)
        reason = str(raised.exception)
        code, lines = self.checks[-1]
        self.assertEqual(code, 1)
        self.assertIn(reason, lines)
        return reason


class CheckingTests(CheckingCase):
    """Each rule that the Runner applies to a delivery, seen through the command (T113, C1 and C2)."""

    def test_missing_field_is_refused_by_the_command_with_the_runner_reason(self):
        reason = self.refused(developer=[lambda: self.implement(summary=None)])
        self.assertIn("summary", reason)

    def test_changed_existing_test_without_declaration_names_its_path(self):
        def weaken():
            self.implement()
            self.write(RED_TEST, case("Total", "self.assertIsNotNone(product.total([1, 2]))"))

        reason = self.refused(developer=[weaken])
        self.assertIn(RED_TEST, reason)

    def test_missing_evidence_names_its_path(self):
        reason = self.refused(developer=[lambda: self.implement(evidence=["docs/evidence/T999.md"])])
        self.assertIn("docs/evidence/T999.md", reason)

    def test_developer_without_answer_to_a_finding_names_its_id(self):
        def correct():
            self.replace("product.py", "sum(values)", "sum(values or ())")
            self.hand(DEVELOPER)

        reason = self.refused(developer=[self.implement, correct],
                              reviewer=[lambda: self.request_changes("R1")])
        self.assertIn("R1", reason)

    def test_reviewer_without_answer_to_an_earlier_finding_names_its_id(self):
        def correct():
            self.replace("product.py", "sum(values)", "sum(values or ())")
            self.hand(DEVELOPER, resolutions=[{"finding": "R1", "action": "trata vazio"}])

        reason = self.refused(developer=[self.implement, correct],
                              reviewer=[lambda: self.request_changes("R1"), lambda: self.review(previous_findings=None)])
        self.assertIn("R1", reason)

    def test_complete_delivery_exits_zero_at_every_role(self):
        result, _ = self.execute()
        self.assertEqual((result, self.roles()), (0, FULL))
        self.assertEqual([code for code, _ in self.checks], [0] * len(FULL))


class CheckingSessionTests(CheckingCase):
    """Sessions whose replay differs from a first delivery (T113)."""

    def codes(self):
        return [code for code, _ in self.checks]

    def test_recovery_session_is_checked_from_the_commit_before_it(self):
        self.recoveries = 1
        result, _ = self.execute(developer=[lambda: self.implement(summary=None), self.implement])
        self.assertEqual((result, self.codes()), (0, [0, 0, 1, 0, 0]))

    def test_both_reviews_and_their_correction_are_checked(self):
        self.feature_check = True
        self.backlog("T001 | TODO | — | somar valores | [FLUXO:critical] risco em cálculo. total soma a lista")
        first, second = "docs/handoffs/T001/4-reviewer.json", "docs/handoffs/T001/5-second_reviewer.json"

        def request(name):
            self.request_changes(name)
            self.state("IN_PROGRESS")

        def correct():
            self.replace("product.py", "sum(values)", "sum(values or ())")
            self.hand(DEVELOPER, resolutions=[{"finding": f"{first}#R1", "action": "trata vazio"},
                                              {"finding": f"{second}#R2", "action": "trata vazio"}])

        result, _ = self.execute(developer=[self.implement, correct],
                                 reviewer=[lambda: request("R1"), self.approve_open],
                                 second_reviewer=[lambda: request("R2"), self.review])
        self.assertEqual((result, self.roles()), (0, FULL + [SECOND, DEVELOPER, REVIEWER, SECOND]))
        self.assertEqual(self.codes(), [0] * len(self.sessions))

    def test_wait_for_a_person_exits_zero_without_a_handoff(self):
        def wait():
            self.state("BLOCKED")
            self.replace(BACKLOG, "total soma a lista |", "total soma a lista. [AGUARDA_HUMANO] decidir |")

        self.execute(technical_planner=[wait])
        self.assertEqual(self.codes(), [0])

    def test_earlier_handoff_changed_by_the_session_names_its_path(self):
        def rewrite():
            self.implement()
            self.write(self.sessions[0]["handoff"], "{}")

        with self.assertRaises((RuntimeError, ValueError)):
            self.execute(developer=[rewrite])
        code, lines = self.checks[-1]
        self.assertEqual(code, 1)
        self.assertIn(self.sessions[0]["handoff"], "\n".join(lines))

    def test_finding_persisting_with_a_lower_severity_is_refused(self):
        def correct():
            self.replace("product.py", "sum(values)", "sum(values or ())")
            self.hand(DEVELOPER, resolutions=[{"finding": "R1", "action": "trata vazio"}])

        reason = self.refused(developer=[self.implement, correct],
                              reviewer=[lambda: self.request_changes("R1"),
                                        lambda: self.review(findings=[finding("R1", "note")])])
        self.assertIn("R1", reason)


class RunnerStillRefusesTests(CheckingCase):
    """The command is an aid. Without it, the Runner refuses the same delivery (T113, C5)."""

    def test_runner_refuses_the_same_delivery_when_the_command_does_not_run(self):
        with patch.object(self, "check", lambda: None), self.assertRaises((RuntimeError, ValueError)) as raised:
            self.execute(developer=[lambda: self.implement(summary=None)])
        self.assertIn("summary", str(raised.exception))
        self.assertEqual(self.checks, [])

    def test_accepted_delivery_still_stops_at_a_failed_gate(self):
        with self.assertRaisesRegex(RuntimeError, "unit"):
            self.execute(developer=[self.ungreen])
        self.assertEqual(self.checks[-1][0], 0)


if __name__ == "__main__":
    unittest.main()
