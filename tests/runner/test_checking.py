"""Check a delivery with the command that a session runs last, and compare its reason with the Runner's refusal (T113)."""
import subprocess
import sys
import unittest
from unittest.mock import patch

from delivery_case import DEVELOPER, FULL, RED_TEST, ROOT, case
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


class RunnerStillRefusesTests(CheckingCase):
    """The command is an aid. Without it, the Runner refuses the same delivery (T113, C5)."""

    def test_runner_refuses_the_same_delivery_when_the_command_does_not_run(self):
        with patch.object(self, "check", lambda: None), self.assertRaises((RuntimeError, ValueError)) as raised:
            self.execute(developer=[lambda: self.implement(summary=None)])
        self.assertIn("summary", str(raised.exception))
        self.assertEqual(self.checks, [])


if __name__ == "__main__":
    unittest.main()
