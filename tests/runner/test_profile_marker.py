"""Declared profile of a backlog row: the marker grammar, its refusals, the order of the levels and the dry-run.

The parser tests need no Git. The dry-run uses the fixture of the role flow, as test_workflow_flow does. The new names
are imported inside each test, so a missing name fails only the tests that need it.
"""
import unittest

from runner.cycle.backlog import BASELINE, parse_tasks
from test_resume import ResumeCase
import test_workflow_flow

ROW = "| T001 | TODO | — | somar valores | {} |"
# Each text is a cell of the state and text column, not a whole row.
REFUSED = ("[FLUXO] motivo. total soma a lista", "[FLUXO:] motivo. total soma a lista",
           "[FLUXO:outro] motivo. total soma a lista", "[FLUXO:critical]",
           "[FLUXO:critical] motivo. [FLUXO:standard] outro. total soma a lista",
           "[FLUXO:critical] motivo. [TRIVIAL] outro. total soma a lista",
           "[TRIVIAL] motivo. [FLUXO:critical] risco. total soma a lista")


def task(text):
    return parse_tasks(ROW.format(text) + "\n")[0]


class MarkerTests(unittest.TestCase):
    def test_declared_profile_and_reason_are_read(self):
        # C1: the reason is the text after the marker up to the first period.
        for name in ("lightweight", "standard", "critical"):
            with self.subTest(name=name):
                declared = task(f"[FLUXO:{name}] risco em cálculo. total soma a lista")
                self.assertEqual((declared.profile, declared.profile_reason), (name, "risco em cálculo"))

    def test_row_without_marker_or_with_trivial_declares_no_profile(self):
        # C1: without the marker the row keeps its meaning; [TRIVIAL] still selects lightweight.
        for text in ("total soma a lista", "[TRIVIAL] só texto. total soma a lista"):
            with self.subTest(text=text):
                plain = task(text)
                self.assertEqual((plain.profile, plain.profile_reason), (None, None))

    def test_malformed_repeated_or_combined_marker_is_refused_naming_the_task(self):
        # C1: the refusal names the task and happens before any session.
        for text in REFUSED:
            with self.subTest(text=text):
                with self.assertRaisesRegex(RuntimeError, "T001"):
                    task(text)

    def test_levels_are_ordered_lightweight_standard_critical(self):
        # C1: the order is the one declared by the profiles.
        from flexus_config.workflows import level
        self.assertLess(level("lightweight"), level("standard"))
        self.assertLess(level("standard"), level("critical"))

    def test_phase_a_parser_reads_the_marked_row_like_the_plain_one(self):
        # C1: the phase A parser ignores the marker as ordinary text.
        plain = BASELINE["parse_tasks"](ROW.format("total soma a lista") + "\n")
        marked = BASELINE["parse_tasks"](ROW.format("[FLUXO:critical] risco. total soma a lista") + "\n")
        fields = ("id", "state", "dependencies", "human_wait", "continuation")
        self.assertEqual([getattr(item, name) for item in marked for name in fields],
                         [getattr(item, name) for item in plain for name in fields])


class DryRunTests(ResumeCase):
    def test_dry_run_shows_the_declared_profile_and_its_sessions(self):
        # C1: the dry-run reports the declared profile and the sessions of critical.
        self.backlog("T001 | TODO | — | somar valores | [FLUXO:critical] risco em cálculo. total soma a lista")
        output = test_workflow_flow.WorkflowFlowTests.dry_run(self)
        self.assertIn("T001: perfil critical", output)
        self.assertIn("T001: sessões previstas: technical_planner → tester → developer → reviewer", output)


if __name__ == "__main__":
    unittest.main()
