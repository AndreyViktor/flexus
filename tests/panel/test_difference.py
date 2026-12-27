"""The tasks of the comparison: one point for each finished task, read through the panel."""
from __future__ import annotations

import unittest

from panel_case import DEVELOPER, TESTER, row
import test_comparison
from test_source import Case

from panel.__main__ import Panel
from panel.costs import costs
from panel.difference import difference
from panel.source import Source

PLANNER = "technical_planner"


class TasksTest(Case):
    def developer(self, name, task, model="claude-opus-5-5", effort="high"):
        test_comparison.ComparisonTest.developer(self, name, task, model, effort)

    def two(self):
        self.backlog.write_text(test_comparison.DONE)
        self.developer("20261221T000000-1", "T001")
        self.developer("20261221T010000-1", "T002", "claude-sonnet-5-5", "low")

    def get(self, suffix=""):
        return Panel([self.project]).get(f"/api/projects/projeto/comparison/tasks{suffix}")

    def test_endpoint_gives_one_entry_for_each_finished_task(self):
        self.two()
        found = self.get()
        self.assertIsNotNone(found)
        self.assertEqual(sorted(item["id"] for item in found["tasks"]), ["T001", "T002"])

    def test_pair_of_the_address_is_kept_in_the_order_asked(self):
        self.two()
        usual = self.get()["pair"]["tasks"]
        self.assertEqual(self.get(f"/{usual[1]}/{usual[0]}")["pair"]["tasks"], [usual[1], usual[0]])
        for suffix, unknown in (("/T001/T999", ["T999"]), ("/T001/T001", ["T001"])):
            found = self.get(suffix)
            self.assertEqual((found["pair"]["tasks"], found["unknown"]), (usual, unknown))

    def test_values_are_the_ones_of_costs_and_the_experiment_changes_none(self):
        self.two()
        source = Source(self.project)
        source.refresh()
        before = source.compared_tasks()
        spent = {item["task"]: item for item in source.costs()["delivery"]["tasks"]}
        done = {item["id"]: item for item in source._board()["done"]}
        for item in before["tasks"]:
            self.assertEqual(item["steps"], spent[item["id"]]["steps"])
            self.assertEqual(item["values"]["cost"], spent[item["id"]]["cost"])
            self.assertEqual(item["values"]["cost"], done[item["id"]]["cost"])
            self.assertEqual(item["values"]["seconds"], done[item["id"]]["seconds"])
        self.cycle("20261224T000000-1", "experiment")
        source.refresh()
        self.assertEqual(source.compared_tasks(), before)

    def test_project_without_a_session_has_no_pair(self):
        found = self.get("/T001/T002")
        self.assertEqual((found["tasks"], found["pair"], found["unknown"]), ([], None, ["T001", "T002"]))


def session(task, role=DEVELOPER, cost=1.0, seconds=60.0, context=1000, minute=0, **extra):
    return row(role, task=task, cost=cost, duration_seconds=seconds, minute=minute, max_context_tokens=context, **extra)


def compared(rows, asked=(), states=None, workflows=None, quality=None):
    """The difference of what costs gives for some sessions. Each task is done unless the states say otherwise."""
    names = list(dict.fromkeys(item["task"] for item in rows))
    tasks = [{"id": name, "state": (states or {}).get(name, "DONE"),
              "workflow": {"name": (workflows or {}).get(name, "standard")}} for name in names]
    return difference(costs(rows, {}), tasks, quality or {}, asked)


class ValuesTest(unittest.TestCase):
    def test_each_task_has_its_workflow_and_the_sum_of_its_sessions(self):
        rows = [session("T001", PLANNER, 1.0, 10.0, 500), session("T001", DEVELOPER, 2.0, 20.0, 900),
                session("T001", DEVELOPER, 3.0, 30.0, 700), session("T002", cost=None, minute=10),
                session("T003", context=None, minute=20)]
        found = {item["id"]: item for item in compared(
            rows, workflows={"T001": "critical", "T002": "lightweight"},
            quality={"T001": {"corrections": 2}})["tasks"]}
        self.assertEqual(found["T001"]["values"], {"cost": 6.0, "seconds": 60.0, "max_context_tokens": 900})
        self.assertEqual((found["T001"]["workflow"], found["T001"]["corrections"]), ("critical", 2))
        self.assertEqual((found["T002"]["workflow"], found["T002"]["values"]["cost"]), ("lightweight", None))
        self.assertIsNone(found["T002"]["cells"][DEVELOPER]["cost"])
        self.assertEqual((found["T003"]["workflow"], found["T003"]["values"]["max_context_tokens"]), ("standard", None))

    def test_open_task_stays_out_and_the_latest_to_run_comes_first(self):
        rows = [session("T009"), session("T002", minute=10), session("T001", minute=20)]
        found = compared(rows, states={"T001": "IN_PROGRESS"})
        self.assertEqual(([item["id"] for item in found["tasks"]], found["unfinished"]), (["T002", "T009"], ["T001"]))
        self.assertEqual(found["pair"]["tasks"], ["T009", "T002"])

    def test_one_task_has_no_pair(self):
        self.assertIsNone(compared([session("T001")])["pair"])

    def test_each_measure_points_to_its_step_and_an_absent_step_is_not_zero(self):
        rows = [session("T001", DEVELOPER, 2.0, 100.0, 1000),
                session("T002", PLANNER, 5.0, 10.0, 9000, minute=10),
                session("T002", TESTER, 1.0, 10.0, 100, minute=11),
                session("T002", DEVELOPER, 3.0, 400.0, 1500, minute=12, model="claude-sonnet-5-5")]
        found = compared(rows, ["T001", "T002"])
        self.assertEqual(found["pair"]["difference"], {
            # A step that only one task has counts whole in a sum, and may hold the larger peak.
            "cost": {"change": 7.0, "step": PLANNER}, "seconds": {"change": 320.0, "step": DEVELOPER},
            "max_context_tokens": {"change": 8000, "step": PLANNER}})
        cells = {item["id"]: item["cells"] for item in found["tasks"]}
        self.assertEqual(list(cells["T001"]), [DEVELOPER])

    def test_step_moves_with_the_total_and_a_missing_measure_gives_no_difference(self):
        rows = [session("T001", PLANNER, 10.0, 60.0), session("T001", DEVELOPER, 1.0, 60.0),
                session("T002", PLANNER, 1.0, 60.0, minute=10), session("T002", DEVELOPER, 13.0, None, minute=11),
                session("T003", PLANNER, 1.0, 60.0, minute=20), session("T003", DEVELOPER, 9.0, 60.0, minute=21)]
        found = compared(rows, ["T001", "T002"])["pair"]["difference"]
        # Each step moved in its own direction.
        self.assertEqual((found["cost"], found["seconds"]), ({"change": 3.0, "step": DEVELOPER}, None))
        found = compared(rows, ["T001", "T003"])["pair"]["difference"]
        self.assertEqual(found["cost"], {"change": -1.0, "step": PLANNER})
        # Nothing moved.
        self.assertEqual(found["seconds"], {"change": 0, "step": None})

    def test_step_that_moved_most_against_the_total_is_not_chosen(self):
        rows = [session("T001", PLANNER, 10.0), session("T001", TESTER, 1.0), session("T001", DEVELOPER, 1.0),
                session("T002", PLANNER, 1.0, minute=10), session("T002", TESTER, 7.0, minute=11),
                session("T002", DEVELOPER, 8.0, minute=12)]
        found = compared(rows, ["T001", "T002"])["pair"]["difference"]["cost"]
        self.assertEqual(found, {"change": 4.0, "step": DEVELOPER})

    def test_context_points_to_the_step_of_the_larger_peak(self):
        rows = [session("T001", PLANNER, context=900), session("T001", DEVELOPER, context=100),
                session("T002", PLANNER, context=1000, minute=10), session("T002", DEVELOPER, context=800, minute=11),
                session("T003", TESTER, context=1000, minute=20)]

        def context(*pair):
            return compared(rows, pair)["pair"]["difference"]["max_context_tokens"]

        # The developer changed the most, and it is the peak of neither task.
        self.assertEqual(context("T001", "T002"), {"change": 100, "step": PLANNER})
        self.assertEqual(context("T002", "T001"), {"change": -100, "step": PLANNER})
        # Equal peaks, in different steps: no step explains a difference.
        self.assertEqual(context("T002", "T003"), {"change": 0, "step": None})

    def test_levels_follow_the_position_and_equal_values_share_one(self):
        values = [1.0, 2.0, 2.0, 3.0, 4.0, 5.0, 100.0]
        rows = [session(f"T{index:03}", cost=value, minute=index) for index, value in enumerate(values)]
        found = compared(rows)
        cells = sorted((item["cells"][DEVELOPER]["cost"] for item in found["tasks"]), key=lambda cell: cell["value"])
        levels = [cell["level"] for cell in cells]
        self.assertEqual(levels, sorted(levels))
        self.assertEqual((levels[0], levels[-1], len(found["limits"]["cost"])), (1, 6, 5))
        self.assertEqual(levels[1], levels[2])
        alike = compared([session("T001"), session("T002", minute=10)])
        self.assertEqual({item["cells"][DEVELOPER]["cost"]["level"] for item in alike["tasks"]}, {1})


if __name__ == "__main__":
    unittest.main()
