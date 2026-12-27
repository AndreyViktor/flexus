"""Cost, time, quality and experiment."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from panel_case import CYCLE, DEVELOPER, PLANNER, REVIEWER, ROLES, SECOND, TESTER, at, event, gate, inputs, record, row

from panel import costs, performance, quality, trials
from runner import report


def delivery(cost, workflow="standard", approved=True, corrections=0):
    """A finished task as panel.board gives it."""
    return {"id": "T900", "cost": cost, "seconds": 60.0, "workflow": {"name": workflow}, "first_review_approved": approved,
            "corrections": corrections}


class CostsTest(unittest.TestCase):
    ROWS = [row(PLANNER, task="T031", minute=1, cost=1.0, parts={"write": .5, "read": .25, "output": .25, "input": .0}),
            row(task="T031", minute=9, cost=2.0, day="2026-12-24",
                parts={"write": 1.0, "read": .5, "output": .5, "input": .0}),
            row(task="T031", minute=20, cost=3.0, day="2026-12-24", **{"pass": "correction"}),
            row(task="T007", minute=60, cost=None, day="2026-12-26", harness="codex", model="gpt-6.2-sol"),
            row(TESTER, task="T007", minute=61, cost=.5, day="2026-12-26", model="claude-haiku-5-5",
                **{"pass": "recovery"})]

    def setUp(self):
        self.found = costs.costs(self.ROWS, {"T031": 4.0, "T007": None})

    def test_every_view_has_the_same_total(self):
        self.assertEqual((self.found["total"], self.found["sessions"], self.found["without_cost"]), (6.5, 5, 1))
        self.assertEqual(sum(sum(item["roles"].values()) for item in self.found["tasks"]), 6.5)
        self.assertEqual(sum(item["cost"] or 0 for item in self.found["models"]), 6.5)
        self.assertEqual(sum(item["cost"] for item in self.found["passes"].values()), 6.5)

    def test_tasks_are_in_the_order_they_ran_with_the_repeated_part(self):
        self.assertEqual([(item["task"], item["without_cost"], item["per_thousand_lines"], item["again"])
                          for item in self.found["tasks"]], [("T007", 1, None, .5), ("T031", 0, 4.0, 3.0)])

    def test_each_model_has_the_cost_of_a_session(self):
        self.assertEqual({item["model"]: item["median"] for item in self.found["models"]},
                         {"claude-opus-5-5": 2.0, "claude-haiku-5-5": .5, "gpt-6.2-sol": None})

    def test_typical_cost_does_not_depend_on_how_many_tasks_ran(self):
        done = [delivery(cost) for cost in (*[2.0] * 6, None, *[4.0] * 4, *[8.0] * 10, 100.0)]
        found = costs.typical(done)
        self.assertEqual(found, {"workflow": "standard", "all": {"cost": 8.0, "of": 21}, "recent": {"cost": 2.0, "of": 10},
                                 "before": {"cost": 8.0, "of": 10}})
        # Fewer tasks before would compare a median with one or two deliveries.
        self.assertIsNone(costs.typical(done[:12])["before"])
        self.assertEqual(costs.costs(self.ROWS, {}, done)["typical"], found)
        self.assertEqual((self.found["typical"]["all"], self.found["workflows"]), ({"cost": None, "of": 0}, {}))

    def test_careful_deliveries_do_not_make_the_usual_one_look_dearer(self):
        usual = [delivery(cost) for cost in (4.0, 6.0, 8.0)]
        careful = [delivery(50.0, "critical", approved=False, corrections=2), delivery(70.0, "critical", approved=None)]
        self.assertEqual(costs.typical([*careful, *usual]), costs.typical(usual))
        found = costs.costs(self.ROWS, {}, [*careful, *usual, delivery(None, "lightweight")])["workflows"]
        self.assertEqual(list(found), ["standard", "critical"])
        self.assertEqual(found["critical"], {"of": 2, "cost": 60.0, "seconds": 60.0, "approved": 0, "reviewed": 1,
                                             "corrections": 2})

    def test_what_drives_the_cost_and_what_was_repeated(self):
        # Only the sessions with their tokens by type: 3 of the 6.5 dollars.
        self.assertEqual(self.found["parts"], {"cost": 3.0, "roles": {
            PLANNER: {"write": .5, "read": .25, "output": .25, "input": .0},
            DEVELOPER: {"write": 1.0, "read": .5, "output": .5, "input": .0}}})
        self.assertEqual(self.found["passes"], {"first": {"sessions": 3, "cost": 3.0},
                                                "correction": {"sessions": 1, "cost": 3.0},
                                                "recovery": {"sessions": 1, "cost": .5}})

    def test_without_sessions_there_is_nothing(self):
        self.assertIsNone(costs.costs([], {}))


class PerformanceTest(unittest.TestCase):
    def test_gate_that_runs_alone_holds_the_round(self):
        events = []
        for start in (0, 30):
            events += [gate("runner", start, start + 9, written=start + 10),
                       gate("providers", start, start + 1, written=start + 10),
                       gate("config", start, start + 1, written=start + 10),
                       gate("worktrees", start + 1, start + 4, written=start + 10),
                       # A quick gate that only starts after the others ends last and does not hold anything.
                       gate("progress", start + 9, start + 10, written=start + 10), event("session", start + 10)]
        # The confirmation of the RED runs one gate and is not a round.
        events.append(gate("runner", 80, 81))
        found = performance.rounds(events)
        self.assertEqual((found["rounds"], found["elapsed"]), (2, {"median": 600.0, "p90": 600.0, "longest": 600.0}))
        # The runner is alone from 4 to 9 minutes: that is what a faster gate would save.
        self.assertEqual(found["held"], [{"gate": "runner", "rounds": 2, "alone": 300.0}])

    def test_gates_ignore_reused_results(self):
        ran = [gate("a", 0, number) for number in range(1, 11)]
        ran[0]["status"] = "FAIL"
        found = performance.gates([*ran, gate("a", 0, 99, reused_from="x"), gate("a", 0, 99, same_as="b")])
        self.assertEqual(found, [{"gate": "a", "runs": 10, "failed": 1, "median": 330.0, "p90": 540.0}])

    def test_attempts_equal_the_report_in_the_order_they_ran(self):
        def start(task, minute):
            return event("task_start", minute, task=task, purpose="implementation", task_attempt=1, previous_attempt=None,
                         reason=None, comparable=True)
        found = inputs([record(1, task="T009"), record(2, task="T002", started_at=at(20), ended_at=at(21))],
                       [start("T009", 0), start("T002", 19)])
        document = report.build(found)
        rows = [row(task="T009", minute=1), row(task="T002", minute=20)]
        result = performance.performance(document, found["events"], rows)
        self.assertEqual([item["task"] for item in result["attempts"]], ["T002", "T009"])
        self.assertEqual({item["task"]: item["total"] for item in result["attempts"]},
                         {item["task"]: item["total"] for item in document["time"]})


def handoff(directory, task, number, findings, verdict="changes_requested", role=REVIEWER):
    path = Path(directory, "docs/handoffs", task, f"{number}-{role}.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"version": "0.3.0", "task": task, "role": role, "verdict": verdict,
                                "findings": findings}))


class QualityTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = Path(directory.name)
        found = {"id": "R1", "problem": "Falta teste.", "cause": "c", "correction": "Criar o teste.", "file": "a.py",
                 "category": "missing_coverage", "origin": "testing", "severity": "medium"}
        handoff(self.project, "T031", 4, [found, {**found, "severity": "note", "category": "scope"}])
        handoff(self.project, "T007", 6, [{"id": "R1", "problem": "Antigo.", "correction": "x", "file": "b.py"},
                                          {**found, "severity": "high", "category": "security"}])
        (self.project / "docs/handoffs/T007/7-reviewer.json").write_text("{")

    def quality(self, order=("T031", "T007"), **values):
        tasks = {task: {"first_review_approved": task != "T031", "corrections": 1} for task in order}
        return quality.quality({**tasks, **values}, list(order), quality.findings(self.project))

    def test_notes_do_not_count_as_problems(self):
        found = self.quality()
        self.assertEqual((found["problems"], found["notes"]), (3, 1))
        self.assertEqual(found["category"], {"missing_coverage": 1, "security": 1, None: 1})
        self.assertEqual(found["severity"], {"high": 1, "medium": 1, None: 1})

    def test_problems_come_with_their_text_from_the_latest_task(self):
        found = self.quality()["findings"]
        self.assertEqual([(item["task"], item["severity"], item["problem"], item["correction"]) for item in found],
                         [("T007", "high", "Falta teste.", "Criar o teste."), ("T007", None, "Antigo.", "x"),
                          ("T031", "medium", "Falta teste.", "Criar o teste.")])

    def test_problem_says_which_review_found_it(self):
        handoff(self.project, "T031", 5, [{"id": "R1", "problem": "Só a segunda viu.", "severity": "low"}], role=SECOND)
        handoff(self.project, "T031", 3, [{"id": "R9", "problem": "Do developer."}], role=DEVELOPER)
        found = [item for item in self.quality()["findings"] if item["task"] == "T031"]
        self.assertEqual([(item["role"], item["number"], item["problem"]) for item in found],
                         [(REVIEWER, 4, "Falta teste."), (SECOND, 5, "Só a segunda viu.")])

    def test_trend_separates_the_latest_tasks(self):
        order = [f"T{number:03d}" for number in range(12)]
        tasks = {task: {"first_review_approved": index >= 7, "corrections": 0} for index, task in enumerate(order)}
        found = quality.quality({**tasks, "T011": {"first_review_approved": None, "corrections": 0}}, order, [])
        self.assertEqual((found["first_review"], found["recent"], found["before"]),
                         ({"approved": 4, "tasks": 11}, {"approved": 4, "tasks": 5}, {"approved": 0, "tasks": 6}))
        self.assertEqual([item["task"] for item in found["tasks"]][:2], ["T011", "T010"])


class TrialsTest(unittest.TestCase):
    PROTOCOL = {"tasks": ["T001", "T002"], "order": ["A", "B", "B", "A"], "additional_review": True}

    def test_progress_and_cost_with_the_additional_review(self):
        done = [{"task": "T001", "condition": "A", "cycle": CYCLE, "state": "finished", "started_at": at(0), "cause": None,
                 "review": {"approved": True, "findings": {"high": 0, "medium": 0, "low": 1}, "error": None,
                            "metrics": {"cost_usd": .75}}},
                {"task": "T001", "condition": "B", "cycle": None, "state": "stopped", "started_at": at(9),
                 "cause": "delivery", "review": None}]
        events = [event("review", 1, verdict="changes_requested"), event("correction", 1),
                  event("review", 2, verdict="approved"),
                  {**event("task_start", 40, purpose="experiment"), "cycle": "20261223T010000-9"}]
        found = trials.trials(self.PROTOCOL, done, events, [row(cost=1.0, purpose="experiment")],
                              running="T001")
        self.assertEqual((found["done"], found["of"], found["cost"], found["reviews_cost"]), (2, 8, 1.75, .75))
        first, second = found["tasks"]
        self.assertEqual([(run["condition"], run["state"]) for run in first["runs"]],
                         [("A", "finished"), ("B", "stopped"), ("B", "running"), ("A", "planned")])
        self.assertEqual({run["state"] for run in second["runs"]}, {"planned"})
        self.assertEqual((first["runs"][0]["first_review"], first["runs"][0]["corrections"], first["runs"][0]["cost"],
                          first["runs"][0]["review"]["approved"]), ("changes_requested", 1, 1.75, True))
        self.assertEqual((first["runs"][1]["cost"], first["runs"][1]["review"]), (None, None))

    def test_project_without_experiment(self):
        self.assertIsNone(trials.trials(None, [], [], []))


if __name__ == "__main__":
    unittest.main()
