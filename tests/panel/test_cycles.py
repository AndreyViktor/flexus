"""Cycles of the panel: the tasks of each cycle in the order they ran, with the state, time and cost of that cycle."""
from __future__ import annotations

import contextlib
import json
import tempfile
import unittest
from unittest import mock

from panel_case import DEVELOPER, at, record, repository

from panel.source import Source
from runner import state, telemetry

BASE = "0" * 40
FIRST, SECOND = "20261223T010000-1", "20261223T030000-2"
QUEUE = ["T003", "T001", "T002"]
BACKLOG = ("| T001 | TODO | — | um | evidência |\n| T002 | TODO | — | dois | evidência |\n"
           "| T003 | TODO | — | três | evidência |\n")


def write(path, items):
    path.write_text("".join(json.dumps(item) + "\n" for item in items), encoding="utf-8")


class CyclesTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = repository(directory.name)
        (self.project / "docs").mkdir()
        (self.project / "docs/TASKS.md").write_text(BACKLOG, encoding="utf-8")
        self.common = self.project / ".git"
        (self.common / telemetry.DIRECTORY).mkdir()

    def cycle(self, name, queue, runs, stop=None):
        """A cycle written by the classes of the Runner. Each run is (task, begin, end, seconds, cost); an end of None
        leaves the task open, and stop ends the cycle with an error at that minute."""
        records = telemetry.Telemetry(self.common / telemetry.DIRECTORY)
        records.name = name
        with mock.patch.object(state, "now", lambda: at(runs[0][1])):
            records.start("implementation", "principal", state.current_process(), queue, queue[0], len(queue))
        for task, begin, end, _, _ in runs:
            with mock.patch.object(state, "now", lambda: at(begin)):
                records.begin(task)
                records.session(DEVELOPER, 3, 1, 1)
            if end is not None:
                with mock.patch.object(state, "now", lambda: at(end)):
                    records.task_end("done", BASE)
        when = stop if stop is not None else (runs[-1][2] or runs[-1][1])
        with mock.patch.object(state, "now", lambda: at(when)):
            with self.assertRaises(RuntimeError) if stop is not None else contextlib.nullcontext():
                with records:
                    if stop is not None:
                        raise RuntimeError("cota esgotada")
        write(self.common / telemetry.DIRECTORY / f"{name}.jsonl", [
            {**record(1, DEVELOPER, cycle=name, task=task, duration_seconds=seconds, cost_usd=cost),
             "version": telemetry.VERSION} for task, _, _, seconds, cost in runs])

    def cycles(self):
        source = Source(self.project)
        source.refresh()
        return source.cycles()


class CycleOrderTest(CyclesTest):
    def test_a_cycle_lists_its_tasks_in_the_order_they_ran(self):
        # The queue asks for T003, T001 and T002, and T001 is the one that stops. T002 never began.
        self.cycle(FIRST, QUEUE, [("T003", 0, 10, 300.0, 2.0), ("T001", 10, None, 90.0, 0.5)], stop=20)
        found, = self.cycles()
        self.assertEqual((found["cycle"], found["state"], found["seconds"], found["cost"]),
                         (FIRST, "stopped", 1200.0, 2.5))
        done, stopped, ahead = found["tasks"]
        self.assertEqual([item["task"] for item in found["tasks"]], ["T003", "T001", "T002"])
        self.assertEqual((done["state"], done["seconds"], done["cost"]), ("done", 300.0, 2.0))
        self.assertEqual((stopped["state"], stopped["seconds"], stopped["cost"]), ("stopped", 90.0, 0.5))
        # Nothing was measured for a task that never began, so the values are null, not zero.
        self.assertEqual((ahead["state"], ahead["seconds"], ahead["cost"]), ("ahead", None, None))

    def test_a_task_in_two_cycles_keeps_only_the_time_and_cost_of_each(self):
        self.cycle(FIRST, QUEUE, [("T003", 0, 10, 300.0, 2.0), ("T001", 10, None, 90.0, 0.5)], stop=20)
        self.cycle(SECOND, ["T003"], [("T003", 40, 45, 60.0, 0.4)])
        newest, oldest = self.cycles()
        self.assertEqual([newest["cycle"], oldest["cycle"]], [SECOND, FIRST])
        self.assertEqual([(task["seconds"], task["cost"]) for task in newest["tasks"]], [(60.0, 0.4)])
        self.assertEqual([(task["seconds"], task["cost"]) for task in oldest["tasks"] if task["task"] == "T003"],
                         [(300.0, 2.0)])


if __name__ == "__main__":
    unittest.main()
