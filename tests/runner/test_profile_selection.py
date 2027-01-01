"""Declared profiles in the role flow: a session may not change a marker, the recorded profile keeps its origin and reason,
the minimum profile of flexus.yaml stops a sensitive path before the review, and the planner recommends a profile
without changing the run. Real Git and gates, simulated sessions, as in the other flow tests.

The names of the new modules are imported inside each test, so a missing name fails only the tests that need it.
"""
import json
from pathlib import Path
import tempfile
import unittest

from jsonschema import Draft202012Validator

from delivery_case import BACKLOG, DEVELOPER, FULL, PLANNER, REVIEWER, SECOND, TESTER
from runner import report
from runner.cycle.backlog import BacklogViolation
from runner.delivery.handoffs import read_handoff
from runner.delivery.outcomes import ScopeViolation
from runner.records import telemetry
from runner.records.telemetry import Telemetry
from test_report import event, inputs
from test_resume import ResumeCase
from flexus_config.configuration import ConfigError, read_project_config

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = ROOT / "schemas/flexus-0.1.0.schema.json"
PLAN = ROOT / "docs/handoffs/T039/1-technical_planner.json"
CRITICAL = "[FLUXO:critical] risco em cálculo. "
DEFAULTS = {PLANNER: "plan", TESTER: "red", DEVELOPER: "implement", REVIEWER: "review"}
# A task changed from one marker to another by a session of the role that is named in the test.
CHANGES = (
    ("T001", "", CRITICAL),
    ("T001", "[FLUXO:standard] motivo. ", ""),
    ("T001", "[FLUXO:standard] motivo. ", "[FLUXO:critical] motivo. "),
    ("T002", "", CRITICAL),
    ("T002", "[FLUXO:lightweight] motivo. ", ""),
    ("T002", "[FLUXO:lightweight] motivo. ", "[FLUXO:critical] motivo. "),
)


TEXT = {"T001": "total soma a lista", "T002": "outra tarefa"}


def rows(markers=None):
    """The rows of T001 and T002, where each one carries the marker given for it."""
    markers = markers or {}
    return (f"T001 | TODO | — | somar valores | {markers.get('T001', '')}{TEXT['T001']}",
            f"T002 | TODO | — | outra | {markers.get('T002', '')}{TEXT['T002']}")


class ChangeTests(ResumeCase):
    def tamper(self, role, task, before, after):
        """The session of the role changes only the marker of the task, then does what its role does."""
        text = TEXT[task]

        def action():
            self.replace(BACKLOG, before + text, after + text)
            getattr(self, DEFAULTS[role])()
        return action

    def test_session_that_changes_a_marker_stops_the_cycle_before_the_next_session(self):
        # C2: any role, own or other task, include, remove or swap: the cycle stops in that session.
        for role in FULL:
            for task, before, after in CHANGES:
                with self.subTest(role=role, task=task, before=before, after=after):
                    self.sessions.clear()
                    start = self.git("rev-parse", "HEAD")
                    self.backlog(*rows({task: before}))
                    try:
                        with self.assertRaises(BacklogViolation):
                            self.execute(**{role: [self.tamper(role, task, before, after)]})
                        self.assertEqual(self.roles(), FULL[:FULL.index(role) + 1])
                    finally:
                        # A failing subtest must not leave the next one on the record of this cycle.
                        self.rewind(start)

    def test_session_that_keeps_the_markers_runs_the_whole_flow(self):
        # C2: without a change of the marker, the flow is the same.
        self.feature_check = True
        self.backlog(*rows({"T001": CRITICAL, "T002": "[FLUXO:lightweight] motivo. "}))
        result, _ = self.execute(reviewer=[self.approve_open], second_reviewer=[self.review])
        self.assertEqual((result, self.roles()), (0, FULL + [SECOND]))


class RecordTests(ResumeCase):
    def test_declared_profile_is_recorded_with_origin_and_reason(self):
        # C3: task.workflow keeps the name, the origin and the reason of the marker.
        self.feature_check = True
        self.backlog(*rows({"T001": CRITICAL}))
        result, _ = self.execute(reviewer=[self.approve_open], second_reviewer=[self.review])
        workflow = self.load()["task"]["workflow"]
        self.assertEqual((result, workflow["name"], workflow["origin"], workflow["reason"]),
                         (0, "critical", "declared", "risco em cálculo"))

    def test_default_profile_is_recorded_with_origin_default(self):
        # C3: a task without marker records the standard profile as a default, without reason.
        self.backlog(*rows())
        result, _ = self.execute()
        workflow = self.load()["task"]["workflow"]
        self.assertEqual((result, workflow["name"], workflow["origin"], workflow["reason"]),
                         (0, "standard", "default", None))

    def test_task_start_event_carries_the_workflow(self):
        # C3: task_start repeats the recorded profile.
        temporary = tempfile.TemporaryDirectory(prefix="flexus-profile-events-")
        self.addCleanup(temporary.cleanup)
        directory = Path(temporary.name)
        self.records = Telemetry(directory)
        self.feature_check = True
        self.backlog(*rows({"T001": CRITICAL}))
        result, _ = self.run_task(reviewer=[self.approve_open], second_reviewer=[self.review])
        self.assertEqual(result, 0)
        path, = directory.glob("*.events.ndjson")
        start, = [item for item in telemetry.load_events(path) if item["event"] == "task_start"]
        workflow = start["workflow"]
        self.assertEqual((workflow["name"], workflow["origin"], workflow["reason"]),
                         ("critical", "declared", "risco em cálculo"))

    def test_report_lists_the_profile_of_each_attempt(self):
        # C3: the report has a section of profiles, with the task, attempt, profile, origin and reason.
        workflow = {"name": "critical", "origin": "declared", "reason": "risco em cálculo", "roles": [PLANNER, TESTER,
                    DEVELOPER, REVIEWER], "red": True, "gates": ["task"], "corrections": 2, "recoveries": 3,
                    "human_acceptance": True}
        events = [event("task_start", "2026-01-01T00:00:00Z", task_attempt=1, purpose="implementation",
                        workflow=workflow)]
        text = report.markdown(report.build(inputs([], events)))
        self.assertIn("## Perfis", text)
        self.assertRegex(text, r"(?m)^.*T900.*critical.*declared.*risco em cálculo.*$")


class FloorTests(ResumeCase):
    """Minimum profile of the flexus.yaml of the task's base commit, checked before each review."""

    def configure(self, *rules):
        self.write("flexus.yaml", json.dumps({"flexus_version": "0.1.0", "minimum_profiles": [
            {"path": path, "profile": profile} for path, profile in rules]}))

    def touch(self, path, *, rules=None):
        def action():
            self.write(path, "AUTH = 1\n")
            if rules is not None:
                self.configure(*rules)
            self.implement()
        return action

    def test_change_under_a_minimum_profile_stops_before_the_review(self):
        # C4: standard task that changes src/auth/login.py under a rule of critical: no reviewer session.
        self.configure(("src/auth/*", "critical"))
        self.backlog(*rows())
        with self.assertRaises(ScopeViolation):
            self.execute(**{DEVELOPER: [self.touch("src/auth/login.py")]})
        self.assertEqual(self.roles(), FULL[:3])

    def test_change_outside_the_pattern_reaches_the_review(self):
        # C4: a path that does not match keeps the flow to the reviewer.
        self.configure(("src/auth/*", "critical"))
        self.backlog(*rows())
        result, _ = self.execute(**{DEVELOPER: [self.touch("src/billing/invoice.py")]})
        self.assertEqual((result, self.roles()), (0, FULL))

    def test_critical_task_meets_the_minimum_and_reaches_the_review(self):
        # C4: a task with the declared profile meets the minimum profile of the rule.
        self.feature_check = True
        self.configure(("src/auth/*", "critical"))
        self.backlog(*rows({"T001": CRITICAL}))
        result, _ = self.execute(**{DEVELOPER: [self.touch("src/auth/login.py")], REVIEWER: [self.approve_open],
                                    SECOND: [self.review]})
        self.assertEqual((result, self.roles()), (0, FULL + [SECOND]))

    def test_developer_that_removes_the_rule_still_stops_the_cycle(self):
        # C4: the rule of the base commit applies even when a session alters flexus.yaml.
        self.configure(("src/auth/*", "critical"))
        self.backlog(*rows())
        with self.assertRaises(ScopeViolation):
            self.execute(**{DEVELOPER: [self.touch("src/auth/login.py", rules=[])]})
        self.assertEqual(self.roles(), FULL[:3])


class RecommendationTests(ResumeCase):
    def recommend(self, profile, reason):
        return lambda: self.plan(profile_recommendation={"profile": profile, "reason": reason})

    def test_recommendation_above_the_profile_is_reported_without_changing_the_run(self):
        # C5: same sessions and workflow; the pendency names the task, the profile and the handoff.
        self.backlog(*rows())
        result, output = self.execute(**{PLANNER: [self.recommend("critical", "muda a autenticação")]})
        self.assertEqual((result, self.roles()), (2, FULL))
        self.assertEqual(self.load()["task"]["workflow"]["name"], "standard")
        self.assertIn("perfis recomendados: T001 → critical", output)
        self.assertIn(self.sessions[0]["handoff"], output)

    def test_recommendation_not_above_the_profile_is_a_planner_recovery(self):
        # C5: a recommendation equal to the profile of the task is a correctable failure of the plan.
        self.backlog(*rows())
        result, _ = self.execute(**{PLANNER: [self.recommend("standard", "igual ao perfil")]})
        self.assertEqual((result, self.roles()), (0, [PLANNER, PLANNER, TESTER, DEVELOPER, REVIEWER]))


class SchemaTests(unittest.TestCase):
    """Contract of the configuration and of the handoff 0.3.0, without Git."""

    def test_minimum_profiles_accepts_known_profiles_and_refuses_others(self):
        # C4: a known profile is valid; an unknown one is refused by the schema with ConfigError.
        validator = Draft202012Validator(json.loads(SCHEMA.read_text(encoding="utf-8")))
        valid = {"flexus_version": "0.1.0", "minimum_profiles": [{"path": "src/auth/*", "profile": "critical"}]}
        self.assertEqual(read_project_config(ROOT, validator, json.dumps(valid))["minimum_profiles"],
                         valid["minimum_profiles"])
        unknown = {**valid, "minimum_profiles": [{"path": "src/auth/*", "profile": "outro"}]}
        with self.assertRaises(ConfigError):
            read_project_config(ROOT, validator, json.dumps(unknown))

    def test_planner_handoff_accepts_an_optional_recommendation(self):
        # C5: the plan without the field stays valid, a known profile is accepted and an unknown one is refused.
        text = PLAN.read_text(encoding="utf-8")
        read_handoff(text, PLANNER, "T039", "plano")
        plan = json.loads(text)
        recommended = {**plan, "profile_recommendation": {"profile": "critical", "reason": "risco"}}
        read_handoff(json.dumps(recommended), PLANNER, "T039", "plano")
        unknown = {**plan, "profile_recommendation": {"profile": "outro", "reason": "risco"}}
        with self.assertRaises(ConfigError):
            read_handoff(json.dumps(unknown), PLANNER, "T039", "plano")


if __name__ == "__main__":
    unittest.main()
