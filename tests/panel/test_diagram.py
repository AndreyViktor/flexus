"""The diagram of a cycle: a correction repeats the developer and the gates, and the steps count each pass."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from unittest import mock

from panel_case import (CYCLE, DEVELOPER, PLANNER, REVIEWER, ROLES, SECOND, TESTER, at, critical, event, record,
                        repository, row, runner_cycle, runner_request)

from flexus_config import workflows as declared
from panel import diagram, source as panel_source
from providers.contract import Waiting
from runner.delivery.outcomes import DeliveryError
from runner.machine import state
from runner.records import moments, telemetry

COMMIT = "0" * 40


def write(path, items):
    path.write_text("".join(json.dumps(item) + "\n" for item in items))


def gate(name, start, end, status="PASS"):
    """A round of the task gate as the Runner writes it, with every key of the gate event 0.12.0."""
    return event("gate", end, commit=COMMIT, gate=name, gate_stage="task", scope="task", required=True,
                 status=status, duration_seconds=60.0 * (end - start), excused=False, waiver_expires=None,
                 same_as=None, definition=None, reused_from=None, started_at=at(start), finished_at=at(end), tests=[], repeated=False)


def passes(steps):
    """The passes of the one step found, or None when the diagram has none."""
    return steps[0].get("passes") if steps else None


class CorrectionDiagramTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = repository(directory.name)
        (self.project / "docs").mkdir()
        (self.project / "docs/TASKS.md").write_text("| T001 | DONE | — | Primeira entrega | Faz algo. |\n")
        self.runs = self.project / ".git/flexus-runs"
        self.runs.mkdir()

    def correction_cycle(self):
        """A cycle of T001 whose review asked for a correction: developer, gates, review, correction, developer again."""
        standard = declared.record(declared.STANDARD, declared.defaults()[declared.STANDARD], "default")
        common = {"version": telemetry.EVENT_VERSION, "stage": None, "attempt": None, "cycle": CYCLE}
        review = {"round": 1, "verdict": "changes_requested", "handoff_version": "0.4.0", "irreversible": [],
                  **dict.fromkeys(("criteria", "category", "origin", "basis", "previous"), {}),
                  "severity": {"high": 1, "medium": 0, "low": 0, "note": 0}}
        items = [
            event("task_start", 0, **{**dict.fromkeys(telemetry.EVENT_KEYS["task_start"]), "purpose": "implementation",
                                      "task_attempt": 1, "comparable": True, "workflow": standard}),
            event("session", 1, role=DEVELOPER, session=1),
            gate("task", 1, 2),
            event("session", 2, role=REVIEWER, session=2),
            event("review", 3, **review),
            event("correction", 3, round=1, findings=1, review="reviewer"),
            event("session", 4, role=DEVELOPER, session=3),
            gate("task", 5, 6),
            event("session", 6, role=REVIEWER, session=4),
            event("review", 7, round=2, verdict="approved", handoff_version="0.4.0", irreversible=[],
                  **dict.fromkeys(("criteria", "category", "origin", "basis", "previous"), {}),
                  severity={"high": 0, "medium": 0, "low": 0, "note": 0}),
            event("cycle_end", 8, result="finished", code=0, cause=None),
        ]
        write(self.runs / f"{CYCLE}.events.ndjson", [{**item, **common} for item in items])
        sessions = [record(1, DEVELOPER, result="changes_requested"), record(2, REVIEWER, result="changes_requested"),
                    record(3, DEVELOPER, result="accepted"), record(4, REVIEWER, result="accepted")]
        write(self.runs / f"{CYCLE}.jsonl", [{**item, "version": telemetry.VERSION, "cycle": CYCLE}
                                             for item in sessions])

    def test_correction_repeats_the_developer_and_the_gates_as_passes(self):
        self.correction_cycle()
        found = panel_source.Source(self.project)
        found.refresh()
        diagram = found.status()["cycles"][0].get("diagram") or {}
        steps = diagram.get("steps", [])
        developer = [step for step in steps if step.get("kind") == "role" and step.get("id") == DEVELOPER]
        gates = [step for step in steps if step.get("kind") == "gates"]
        self.assertEqual(passes(developer), 2)
        self.assertEqual(passes(gates), 2)
        self.assertEqual(diagram.get("corrections"), {"used": 1, "limit": 2})


def flow(name=declared.STANDARD):
    return declared.record(name, declared.defaults()[name], "default")


def session(number, role, minute, task="T001"):
    return event("session", minute, role=role, session=number, task=task)


def round_of(minute, status="PASS", **extra):
    return event("gate", minute, gate="task", status=status, duration_seconds=60.0, started_at=at(minute - 1),
                 finished_at=at(minute), **extra)


def start(minute=0, task="T001", workflow=None):
    return event("task_start", minute, task=task, task_attempt=1, purpose="implementation",
                 workflow=workflow or flow())


def states(found):
    return {step["id"]: step["state"] for step in found["steps"]}


class PositionTest(unittest.TestCase):
    """Where a delivery is, from its events and sessions."""

    def found(self, events, rows, standing="running", **extra):
        return diagram.steps(flow(), [start(), *events], rows, standing, **extra)

    def test_one_step_is_now_in_a_session_a_round_or_between_them(self):
        opened = row(minute=1, number=1, ended_at=None, partial=True, result=None)
        done = row(minute=1, number=1)
        gates_open = event("gates_open", 3, gate_stage="task", commit=COMMIT, red=False, gates=["task"])
        cases = {
            "session": ([session(1, DEVELOPER, 1)], [opened], DEVELOPER, at(1)),
            "round of gates": ([session(1, DEVELOPER, 1), gates_open], [opened], "gates", at(3)),
            "round of RED": ([session(1, TESTER, 1), {**gates_open, "red": True}],
                             [row(TESTER, number=1, ended_at=None, partial=True, result=None)], "red", at(3)),
            "between steps": ([session(1, DEVELOPER, 1), round_of(3)], [done], REVIEWER, at(3)),
        }
        for name, (events, rows, step, since) in cases.items():
            with self.subTest(name):
                found = self.found(events, rows)
                self.assertEqual([key for key, value in states(found).items() if value == "now"], [step])
                self.assertEqual((found["at"], found["since"]), (step, since))

    def test_recovery_repeats_the_step_without_a_correction(self):
        rows = [row(number=1, result="rejected"), row(minute=5, number=2)]
        events = [session(1, DEVELOPER, 1), round_of(3, "FAIL"), event("recovery", 4, cause="delivery", used=1, limit=1),
                  session(2, DEVELOPER, 5), round_of(7)]
        found = self.found(events, rows)
        passes = {step["id"]: step["passes"] for step in found["steps"]}
        self.assertEqual((passes[DEVELOPER], passes["gates"]), (2, 2))
        self.assertEqual((found["corrections"]["used"], found["recoveries"]), (0, {"used": 1, "limit": 1}))
        self.assertEqual(sum(step["cost"] or 0 for step in found["steps"]), 2.0)
        self.assertIsNone(found["steps"][0]["cost"])
        # Refused by the gates, the delivery stops in them and not in the role.
        self.assertEqual(self.found(events[:2], rows[:1], "stopped", cause="no_progress")["at"], "gates")

    def test_waived_red_is_skipped(self):
        rows = [row(PLANNER, number=1), row(number=2, minute=2)]
        found = self.found([session(1, PLANNER, 1), session(2, DEVELOPER, 2)], rows)
        self.assertEqual((states(found)[TESTER], states(found)["red"]), ("skipped", "skipped"))

    def test_review_that_asked_for_a_correction_returned(self):
        rows = [row(number=1), row(REVIEWER, number=2, minute=4, result="changes_requested"),
                row(number=3, minute=6, ended_at=None, partial=True, result=None)]
        events = [session(1, DEVELOPER, 1), round_of(3), session(2, REVIEWER, 4),
                  event("correction", 5, round=1, findings=1, review="r"), session(3, DEVELOPER, 6)]
        self.assertEqual(states(self.found(events, rows))[REVIEWER], "returned")

    def test_another_sequence_of_roles_changes_the_steps(self):
        found = diagram.planned(flow(declared.LIGHTWEIGHT), {}, {})
        self.assertEqual([step["id"] for step in found], [DEVELOPER, "gates", REVIEWER])

    def test_only_a_worktree_has_the_integration(self):
        rows = [row(number=1), row(REVIEWER, number=2, minute=4)]
        events = [session(1, DEVELOPER, 1), round_of(3), session(2, REVIEWER, 4)]
        refused = [*events, event("correction", 6, round=1, findings=0, review="r")]
        for name, found, expected in (("pending", self.found(events, rows, worktree=True), (0, "integration")),
                                      ("done", self.found([*events, round_of(6), event("task_end", 7, result="done")],
                                                          rows, "finished", worktree=True), (1, None)),
                                      ("refused", self.found(refused, rows, worktree=True), (1, DEVELOPER))):
            with self.subTest(name):
                integration = found["steps"][-1]
                self.assertEqual((integration["id"], integration["passes"], found["at"]), ("integration", *expected))
        self.assertNotIn("integration", states(self.found(events, rows)))


BACKLOG = ("| T001 | {} | — | Primeira | Faz algo. |\n| T002 | TODO | T001 | Segunda | Faz outra. |\n"
           "| T003 | TODO | — | Terceira | [FLUXO:critical] risco. |\n| T004 | TODO | — | Quarta | [TRIVIAL] pouco. |\n")


class StatusDiagramTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = repository(directory.name)
        (self.project / "docs").mkdir()
        self.backlog("IN_PROGRESS")

    def backlog(self, found):
        (self.project / "docs/TASKS.md").write_text(BACKLOG.format(found))

    def status(self, now=at(10)):
        source = panel_source.Source(self.project)
        source.refresh()
        with mock.patch.object(moments, "now", lambda: now):
            return source.status()

    def task(self, found, name="T001"):
        return next(item for item in (*found["cycles"], *found["previous"]) if item["task"] == name)["diagram"]

    def test_stop_marks_the_step_and_only_a_failure_is_stopped(self):
        quota = Waiting("sem cota", "quota", "claude-code", at(50), 1)
        cases = (("failure", DeliveryError("recusada"), "stopped", CYCLE),
                 ("quota", quota, "held", "20261222T235000-14701"))
        for name, error, expected, cycle in cases:
            with self.subTest(name):
                runner_cycle(self.project, error, name=cycle)
                found = self.status()
                self.assertEqual(states(self.task(found))[DEVELOPER], expected)
                # The task has its card, so it is not also among the previous ones.
                self.assertNotIn("T001", [item["task"] for item in found["previous"]])
        runner_request(self.project, state.PAUSE, "20261223T000000-14701", 5)
        self.assertEqual(states(self.task(self.status()))[DEVELOPER], "paused")

    def test_dead_runner_stops_where_it_was_and_the_queue_has_what_is_planned(self):
        runner_cycle(self.project, closed=False)
        self.assertEqual(states(self.task(self.status()))[DEVELOPER], "stopped")
        runner_cycle(self.project, name=f"20990101T000000-{os.getpid()}", closed=False, minute=5)
        found = self.status()
        self.assertEqual(states(self.task(found))[DEVELOPER], "now")
        self.assertEqual([step["id"] for step in found["queued"][0]["diagram"]["steps"]],
                         [PLANNER, TESTER, "red", DEVELOPER, "gates", REVIEWER])

    def test_task_without_the_stop_goes_to_the_previous_ones(self):
        runner_cycle(self.project)
        self.backlog("DONE")
        found = self.status()
        self.assertEqual([item["task"] for item in found["previous"]], ["T001"])
        self.assertIsNone(found["previous"][0]["diagram"]["at"])

    def test_future_task_has_only_the_plan_of_its_workflow(self):
        cases = {"T002": [*ROLES], "T003": [*ROLES, SECOND], "T004": [DEVELOPER, REVIEWER]}
        for task, roles in cases.items():
            with self.subTest(task):
                self.backlog("DONE")
                text = (self.project / "docs/TASKS.md").read_text()
                kept = [line for line in text.splitlines() if line.startswith(("| T001", f"| {task}"))]
                (self.project / "docs/TASKS.md").write_text("\n".join(kept) + "\n")
                steps = self.status()["next"]["diagram"]["steps"]
                self.assertEqual([step["id"] for step in steps if step["kind"] == "role"], roles)
                self.assertEqual({(step["state"], step["passes"], step["cost"], step["usual"]) for step in steps},
                                 {("next", 0, None, None)})

    def test_workflows_have_the_steps_and_follow_the_configuration(self):
        source = panel_source.Source(self.project)
        source.refresh()
        found = {item["id"]: item for item in source.workflows()["flows"]}
        for name, item in found.items():
            steps = item["diagram"]["steps"]
            self.assertEqual([step["id"] for step in steps if step["kind"] == "role"], item["roles"], name)
            self.assertEqual("red" in [step["id"] for step in steps], item["red"], name)
        (self.project / "flexus.yaml").write_text("workflows:\n  standard:\n    corrections: 1\n")
        subprocess.run(["git", "-C", str(self.project), "add", "flexus.yaml"], check=True)
        subprocess.run(["git", "-C", str(self.project), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "-c", "commit.gpgsign=false", "commit", "-q", "-m", "config"], check=True)
        source.refresh()
        standard = next(item for item in source.workflows()["flows"] if item["id"] == "standard")
        self.assertEqual(standard["diagram"]["corrections"]["limit"], 1)


if __name__ == "__main__":
    unittest.main()
