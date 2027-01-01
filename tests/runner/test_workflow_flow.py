"""Declarative workflow profiles in the role flow: selection, floor before the first session, corrections, dry-run and
resumption of the recorded profile. Real Git and gates, simulated sessions, as in the other flow tests.

The new module is imported inside each test, so a missing module fails only the tests that need it.
"""
import contextlib
import io
from unittest.mock import patch

from flexus_config.configuration import ConfigError
from providers import HARNESSES, Agent
from runner.cycle import cycle
from runner.delivery.delivery import Delivery
from runner.machine.state import Execution
from delivery_case import BACKLOG, DEVELOPER, FULL, PLANNER, REVIEWER, ROLES, TESTER
from test_resume import ResumeCase

LIGHT = [DEVELOPER, REVIEWER]
TRIVIAL = "T001 | TODO | — | corrigir texto | [TRIVIAL] só texto. total soma a lista"
ACCEPTED = {"approved": True, "reason": "procede"}


def profiles():
    from flexus_config.workflows import defaults
    return defaults()


class WorkflowFlowTests(ResumeCase):
    def dry_run(self, selected=None):
        """Dry-run of the cycle, which may neither open a session nor check the tree."""
        def unused(*_):
            self.fail("o dry-run não abre sessão")

        agents = {role: Agent(HARNESSES["claude-code"], f"model-{role}") for role in ROLES}
        delivery = Delivery(self.root, agents, unused, unused, unused, recoveries=self.recoveries, execution=Execution())
        with contextlib.redirect_stdout(io.StringIO()) as output:
            cycle.run(self.root, 1, True, selected, delivery=delivery, check_clean_git=unused, execution=Execution())
        return output.getvalue()

    def test_selection_gives_standard_or_lightweight(self):
        from flexus_config.workflows import select
        self.assertEqual((select(False), select(True)), ("standard", "lightweight"))

    def test_ordinary_task_records_the_standard_profile_before_its_first_session(self):
        self.interrupted((1, "during"))
        self.assertEqual([item["role"] for item in self.first], [PLANNER])
        self.assertIn("workflow", self.load()["task"])
        self.assertEqual(self.load()["task"]["workflow"]["name"], "standard")

    def test_trivial_task_records_the_lightweight_profile_and_starts_at_developer(self):
        self.backlog(TRIVIAL)
        self.interrupted((1, "during"))
        self.assertEqual([item["role"] for item in self.first], [DEVELOPER])
        self.assertIn("workflow", self.load()["task"])
        self.assertEqual(self.load()["task"]["workflow"]["name"], "lightweight")

    def test_standard_profile_with_one_correction_stops_after_the_second_rejection(self):
        adjusted = profiles()
        adjusted["standard"]["corrections"] = 1
        with patch("flexus_config.workflows.defaults", return_value=adjusted):
            self.assertStops("após 1 correções", FULL + [DEVELOPER, REVIEWER], developer=[self.implement, self.correct],
                             reviewer=[lambda: self.request_changes("R1"), lambda: self.request_changes("R1")])

    def test_profile_below_the_floor_is_refused_before_the_first_session(self):
        broken = profiles()
        broken["standard"]["roles"] = [PLANNER, TESTER, DEVELOPER]
        with patch("flexus_config.workflows.defaults", return_value=broken):
            with self.assertRaisesRegex(ConfigError, r"workflows\.standard\.roles"):
                self.run_task()
        self.assertEqual(self.sessions, [])

    def test_dry_run_shows_the_profile_and_sessions_of_each_task(self):
        self.backlog(TRIVIAL, "T002 | TODO | — | somar | total soma a lista")
        output = self.dry_run()
        self.assertIn("T001: perfil lightweight", output)
        self.assertIn("T001: sessões previstas: developer → reviewer", output)
        output = self.dry_run(selected=["T002"])
        self.assertIn("T002: perfil standard", output)
        self.assertIn("T002: sessões previstas: technical_planner → tester → developer → reviewer", output)

    def test_resumption_keeps_the_profile_recorded_by_the_task(self):
        self.backlog(TRIVIAL)
        self.interrupted((1, "during"))
        changed = profiles()
        changed["lightweight"]["corrections"] = 0
        with patch("flexus_config.workflows.defaults", return_value=changed):
            result, _ = self.resume(reviewer=[lambda: self.review(exception=ACCEPTED)])
        self.assertEqual((result, self.roles()), (0, LIGHT))
        self.assertIn("workflow", self.load()["task"])
        self.assertEqual(self.load()["task"]["workflow"]["corrections"], 2)

    def test_recorded_profile_with_another_name_is_refused_without_a_session(self):
        self.backlog(TRIVIAL)
        self.interrupted((1, "during"))
        self.assertIn("workflow", self.load()["task"])
        self.forge(lambda task, document: task["workflow"].update(name="standard"))
        self.assertRefused("perfil")

    def test_profile_without_planner_names_the_profile_in_the_red_exception(self):
        adjusted = profiles()
        adjusted["standard"].update(roles=LIGHT, red=False)
        with patch("flexus_config.workflows.defaults", return_value=adjusted):
            result, _ = self.run_task(reviewer=[lambda: self.review(exception=ACCEPTED)])
        self.assertEqual((result, self.roles()), (0, LIGHT))
        self.assertIn("Exceção ao RED: o perfil standard não tem technical_planner", self.sessions[-1]["prompt"])
        self.assertNotIn("trivial", self.sessions[-1]["prompt"])

    def test_resumption_of_a_standard_task_keeps_the_recorded_roles_and_corrections(self):
        self.interrupted((2, "during"))
        self.assertEqual([item["role"] for item in self.first], [PLANNER, TESTER])
        changed = profiles()
        changed["standard"].update(roles=LIGHT, red=False, corrections=0)
        with patch("flexus_config.workflows.defaults", return_value=changed):
            result, _ = self.resume(developer=[self.implement, self.correct],
                                    reviewer=[lambda: self.request_changes("R1"), self.review])
        self.assertEqual((result, self.roles()), (0, [TESTER, DEVELOPER, REVIEWER, DEVELOPER, REVIEWER]))
        self.assertEqual(self.load()["task"]["workflow"]["corrections"], 2)

    def test_recorded_profile_below_the_floor_is_refused_without_a_session(self):
        self.interrupted((2, "during"))
        self.forge(lambda task, document: task["workflow"].update(roles=[PLANNER, TESTER, DEVELOPER]))
        self.assertRefused("piso")
