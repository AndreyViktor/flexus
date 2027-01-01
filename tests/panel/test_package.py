"""Which tasks ran with the context package and how the finished deliveries of the two groups compare."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from panel_case import CYCLE, event, repository, row, runner_cycle

from panel import package
from runner.machine import state
from runner.records import telemetry

OTHER = "20261224T000000-1"


def start(task="T001", cycle=CYCLE, attempt=1, **extra):
    return event("task_start", 0, task=task, task_attempt=attempt, **extra) | {"cycle": cycle}


def session(task="T001", cycle=CYCLE, **extra):
    return row(task=task, cycle=cycle, **extra)


class StatesTest(unittest.TestCase):
    """C2: a task of before is classified by the recorded state of the execution."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.common = Path(directory.name)

    def state(self, name, task="T001", attempt=1, place="", version=state.VERSION, **cycle):
        folder = self.common / place / state.DIRECTORY
        folder.mkdir(parents=True, exist_ok=True)
        document = {"version": version, "cycle": {"purpose": "implementation", **cycle},
                    "task": {"id": task, "attempt": attempt}}
        (folder / name).write_text(json.dumps(document))

    def found(self, rows, events):
        return package.conditions(rows, events, package.recorded(self.common))

    def test_the_state_says_whether_a_task_of_before_used_the_package(self):
        self.state("current.json", context_builder=True)
        self.state("T002-1.json", "T002")
        self.state("T004-1.json", "T004", version="9.0.0", context_builder=True)
        self.state("request.json", "T005", purpose="experiment", context_builder=True)
        (self.common / state.DIRECTORY / "T006-1.json").write_text("{")
        self.state("current.json", "T007", place="flexus-executions/T007-1", context_builder=True)
        tasks = [f"T00{number}" for number in range(1, 8)]
        self.assertEqual(self.found([session(task) for task in tasks], [start(task) for task in tasks]), {
            "T001": "with", "T002": "without", "T003": "unknown", "T004": "unknown", "T005": "unknown",
            "T006": "unknown", "T007": "with"})

    def test_what_the_start_recorded_wins_over_the_state(self):
        self.state("current.json", context_builder=True)
        self.assertEqual(self.found([session()], [start(context_builder=False)]), {"T001": "without"})

    def test_the_attempt_chooses_the_state_and_without_it_all_must_agree(self):
        self.state("T001-1.json", context_builder=True)
        self.state("current.json", attempt=2)
        self.assertEqual(self.found([session()], [start()]), {"T001": "with"})
        self.assertEqual(self.found([session()], [start(attempt=2)]), {"T001": "without"})
        for events in ([start(attempt=None)], []):
            self.assertEqual(self.found([session()], events), {"T001": "unknown"})

    def test_a_task_that_changed_condition_is_mixed(self):
        # C6, by the events and by two recorded states. A third cycle that nothing tells about does not hide it.
        rows = [session(), session(cycle=OTHER)]
        events = [start(context_builder=True), start(cycle=OTHER, attempt=2, context_builder=False)]
        self.assertEqual(self.found(rows, events), {"T001": "mixed"})
        self.assertEqual(self.found([*rows, session(cycle="x")], events), {"T001": "mixed"})
        self.state("T001-1.json", context_builder=True)
        self.state("current.json", attempt=2)
        self.assertEqual(self.found(rows, [start(), start(cycle=OTHER, attempt=2)]), {"T001": "mixed"})

    def test_an_attempt_without_sessions_does_not_count(self):
        events = [start(context_builder=True), start(cycle=OTHER, context_builder=False)]
        self.assertEqual(self.found([session()], events), {"T001": "with"})

    def test_a_cycle_of_the_runner_says_what_it_used(self):
        # The start and the state written by the classes of the Runner themselves, where the panel reads them.
        project = repository(self.common)
        runner_cycle(project)
        events, = (project / ".git/flexus-runs").glob("*.events.ndjson")
        started = [item for item in telemetry.load_events(events) if item["event"] == "task_start"]
        self.assertEqual([item["context_builder"] for item in started], [False])
        self.assertEqual(package.recorded(project / ".git"), {("T001", 1): {False}})


class ComparedTest(unittest.TestCase):
    """C4 and C5: median and quantity of each group, and a difference only with enough of both."""

    def compare(self, with_, without):
        groups, rows, time = {}, [], []
        for group, values in (("with", with_), ("without", without)):
            for value in values:
                task = f"T{len(groups) + 1:03d}"
                groups[task] = group
                rows.append(session(task, cost=value))
                time.append({"task": task, "total": value and value * 10, "in_progress": False})
        return package.compared(groups, list(groups), rows, time)

    def test_median_and_quantity_of_each_group(self):
        found = self.compare([1.0, 2.0, 3.0, 4.0, 50.0], [6.0] * 7)
        for name, scale in (("cost", 1), ("seconds", 10)):
            self.assertEqual(found["with"][name], {"median": 3.0 * scale, "of": 5})
            self.assertEqual(found["without"][name], {"median": 6.0 * scale, "of": 7})
            self.assertEqual(found["change"][name], -0.5)

    def test_a_small_group_has_no_difference(self):
        for with_, without in (([1.0] * 4, [2.0] * 5), ([1.0] * 5, [2.0] * 4), ([], [2.0] * 5), ([1.0] * 5, [0.0] * 5)):
            with self.subTest(with_=with_, without=without):
                found = self.compare(with_, without)
                self.assertEqual(found["change"], {"cost": None, "seconds": None})
                self.assertEqual(found["with"]["cost"]["of"], len(with_))

    def test_a_task_without_a_measure_stays_out_of_that_median(self):
        found = self.compare([1.0, None], [])
        self.assertEqual((found["with"]["cost"]["of"], found["with"]["seconds"]["of"]), (1, 1))
        time = [{"task": "T001", "total": 10.0, "in_progress": False},
                {"task": "T001", "total": None, "in_progress": False}]
        found = package.compared({"T001": "with"}, ["T001"], [session(), session(cost=None)], time)
        self.assertEqual((found["with"]["cost"]["of"], found["with"]["seconds"]["of"]), (0, 0))


if __name__ == "__main__":
    unittest.main()
