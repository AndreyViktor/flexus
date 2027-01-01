"""Cycles of the panel: the tasks of each cycle in the order they ran, with the state, time and cost of that cycle."""
from __future__ import annotations

import contextlib
import json
import tempfile
import unittest
from unittest import mock

from panel_case import DEVELOPER, PLANNER, REVIEWER, ROOT, TESTER, at, event, gate, record, repository

from panel.source import Source
from runner.machine import state
from runner.records import moments, telemetry

BASE = "0" * 40
FIRST, SECOND = "20261223T010000-1", "20261223T030000-2"
QUEUE = ["T003", "T001", "T002"]
BACKLOG = ("| T001 | TODO | — | um | evidência |\n| T002 | TODO | — | dois | evidência |\n"
           "| T003 | TODO | — | três | evidência |\n")


def complete(item, name):
    """An event with every key of the current version, which the reader requires."""
    keys = (*telemetry.EVENT_COMMON, *telemetry.EVENT_KEYS[item["event"]])
    return {**dict.fromkeys(keys), "version": telemetry.EVENT_VERSION, **item, "cycle": name}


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
        with mock.patch.object(moments, "now", lambda: at(runs[0][1])):
            records.start("implementation", "principal", state.current_process(), queue, queue[0], len(queue))
        for task, begin, end, _, _ in runs:
            with mock.patch.object(moments, "now", lambda: at(begin)):
                records.begin(task)
                records.session(DEVELOPER, 3, 1, 1)
            if end is not None:
                with mock.patch.object(moments, "now", lambda: at(end)):
                    records.task_end("done", BASE)
        when = stop if stop is not None else (runs[-1][2] or runs[-1][1])
        with mock.patch.object(moments, "now", lambda: at(when)):
            with self.assertRaises(RuntimeError) if stop is not None else contextlib.nullcontext():
                with records:
                    if stop is not None:
                        raise RuntimeError("cota esgotada")
        write(self.common / telemetry.DIRECTORY / f"{name}.jsonl", [
            {**record(1, DEVELOPER, cycle=name, task=task, duration_seconds=seconds, cost_usd=cost),
             "version": telemetry.VERSION} for task, _, _, seconds, cost in runs])

    def source(self):
        source = Source(self.project)
        source.refresh()
        return source

    def cycles(self, *asked):
        return self.source().cycles(*asked)

    def written(self, name, events=(), records=()):
        """A cycle written line by line, in the current version or in the one that each item gives."""
        runs = self.common / telemetry.DIRECTORY
        if events:
            write(runs / f"{name}.events.ndjson", [complete(item, name) for item in events])
        if records:
            write(runs / f"{name}.jsonl", [{**item, "version": telemetry.VERSION, "cycle": name} for item in records])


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


def started(minute, task="T001", attempt=1):
    return event("task_start", minute, task=task, task_attempt=attempt, purpose="implementation")


def session(number, role, minute):
    return event("session", minute, role=role, session=number)


def ended(minute, result="finished", cause=None):
    return event("cycle_end", minute, result=result, code=0, cause=cause)


def steps(found):
    return {step["id"]: step for step in found["diagram"]["steps"]}


class CycleDiagramTest(CyclesTest):
    def test_a_correction_repeats_the_developer_and_the_gates_with_their_refusals(self):
        refused = gate("task", 1, 2, status="FAIL", gate_stage="task", required=True, tests=["test_a"])
        self.written(FIRST, [
            started(0), session(1, DEVELOPER, 1), refused, session(2, REVIEWER, 3),
            event("correction", 4, round=1, findings=1, review="r"), session(3, DEVELOPER, 5),
            gate("task", 5, 6, gate_stage="task", required=True), ended(8)],
            [record(1, result="changes_requested"), record(2, REVIEWER, result="changes_requested"), record(3)])
        found = self.cycles(FIRST, "T001")
        drawn = steps(found)
        self.assertEqual((drawn[DEVELOPER]["passes"], drawn["gates"]["passes"]), (2, 2))
        self.assertEqual(found["diagram"]["corrections"]["used"], 1)
        first, _ = drawn["gates"]["runs"]
        self.assertEqual([(item["gate"], item["tests"]) for item in first["gates"]], [("task", ["test_a"])])

    def test_a_resumed_task_counts_only_its_own_passes_and_links_both_ways(self):
        self.written(FIRST, [started(0), session(1, PLANNER, 1), session(2, DEVELOPER, 2),
                             ended(3, "stopped", "quota")],
                     [record(1, PLANNER), record(2, result="failed", cause="quota")])
        self.written(SECOND, [started(40), event("resume", 40, previous_state="waiting_quota", cause="quota",
                                                 stopped_at=at(3)),
                              session(3, DEVELOPER, 41), event("task_end", 45, result="done"), ended(45)],
                     [record(3)])
        # Another attempt of the same task is another delivery.
        self.written("20261223T050000-3", [started(60, attempt=2), ended(61)])
        other, newest, oldest = self.cycles()
        self.assertEqual((oldest["continued_by"], newest["continues"]), (SECOND, FIRST))
        self.assertEqual((other["continues"], newest["continued_by"]), (None, None))
        self.assertEqual((newest["resumed"]["cause"], newest["resumed"]["stopped_at"]), ("quota", at(3)))
        self.assertEqual((oldest["stop"]["cause"], oldest["stop"]["task"], oldest["stop"]["step"],
                          oldest["stop"]["state"], oldest["tasks"][0]["state"]),
                         ("quota", "T001", DEVELOPER, "held", "held"))
        drawn = steps(self.cycles(SECOND, "T001"))
        self.assertEqual((drawn[PLANNER]["state"], drawn[PLANNER]["passes"]), ("earlier", 0))
        self.assertEqual((drawn[DEVELOPER]["passes"], drawn[TESTER]["state"]), (1, "skipped"))

    def test_an_address_that_the_records_do_not_have_opens_nothing(self):
        self.written(FIRST, [started(0), ended(1)])
        self.assertIsNone(self.cycles(FIRST, "T002"))
        self.assertIsNone(self.cycles(SECOND, "T001"))


class CycleStopTest(CyclesTest):
    def test_each_stop_says_the_cause_the_task_and_the_step(self):
        cases = (("permission", "stopped"), ("quota", "held"))
        for cause, expected in cases:
            with self.subTest(cause):
                self.written(FIRST, [started(0), session(1, DEVELOPER, 1), ended(2, "stopped", cause)],
                             [record(1, result="failed", cause=cause)])
                stop = self.cycles()[0]["stop"]
                self.assertEqual((stop["cause"], stop["task"], stop["step"], stop["state"]),
                                 (cause, "T001", DEVELOPER, expected))

    def test_a_runner_that_died_stopped_the_cycle(self):
        self.written(FIRST.replace("-1", "-999999999"), [
            event("cycle_start", task=None, purpose="implementation", execution="principal", queue=["T001"],
                  next="T001", limit=1, runner={}), started(0), session(1, DEVELOPER, 1)], [record(1)])
        found, = self.cycles()
        self.assertEqual((found["state"], found["stop"]["lost"], found["stop"]["state"], found["stop"]["task"]),
                         ("lost", True, "stopped", "T001"))

    def test_a_refusal_in_the_initial_check_has_the_gates_and_no_task(self):
        records = telemetry.Telemetry(self.common / telemetry.DIRECTORY)
        records.name = FIRST
        records.start("implementation", "principal", state.current_process(), QUEUE, QUEUE[0], 3)
        records._events.close()
        with (self.common / telemetry.DIRECTORY / f"{FIRST}.events.ndjson").open("a") as stream:
            for item in (gate("panel", 0, 1, status="FAIL", task=None, gate_stage="task", required=True,
                              excused=False), ended(2, "stopped", "no_progress")):
                stream.write(json.dumps(complete({**item, "task": None}, FIRST)) + "\n")
        found, = self.cycles()
        self.assertEqual((found["check"]["state"], found["check"]["failed"], found["stop"]),
                         ("stopped", ["panel"], None))
        self.assertEqual([task["state"] for task in found["tasks"]], ["ahead"] * 3)


class OldCycleTest(CyclesTest):
    def test_only_sessions_give_the_tasks_and_say_what_is_missing(self):
        # The oldest records have no version, no cycle and no times.
        fixture = ROOT / "tests/runner/fixtures/records/unversioned.jsonl"
        old = {**json.loads(fixture.read_text(encoding="utf-8").splitlines()[0]), "role": PLANNER, "cost_usd": 1.5}
        write(self.common / telemetry.DIRECTORY / f"{FIRST}.jsonl", [old])
        found, = self.cycles()
        self.assertIsNone(found["state"])
        self.assertEqual([(task["task"], task["state"], task["cost"]) for task in found["tasks"]],
                         [("T001", "unrecorded", 1.5)])
        self.assertLessEqual({"events", "end", "queue"}, set(found["missing"]))
        drawn = steps(self.cycles(FIRST, "T001"))
        self.assertEqual((drawn[PLANNER]["state"], drawn[DEVELOPER]["state"]), ("done", "unrecorded"))

    def test_the_versioned_fixtures_of_the_runner_are_read(self):
        for path in sorted((ROOT / "tests/runner/fixtures/events").glob("*.ndjson")):
            (self.common / telemetry.DIRECTORY / f"{FIRST}.events.ndjson").write_bytes(path.read_bytes())
            with self.subTest(path.name):
                for found in self.cycles():
                    for task in found["tasks"]:
                        self.cycles(found["cycle"], task["task"])

    def test_what_was_not_measured_is_null_and_counted(self):
        self.written(FIRST, [started(0), session(1, DEVELOPER, 1), session(2, DEVELOPER, 2), ended(3)],
                     [record(1, cost_usd=None, duration_seconds=None, models=None),
                      record(2, models=None, cost_usd=None)])
        found, = self.cycles()
        self.assertEqual((found["cost"], found["tasks"][0]["cost"], found["without"]["cost"]), (None, None, 2))
        self.assertEqual((found["without"]["seconds"], found["tasks"][0]["seconds"]), (1, 60.0))


if __name__ == "__main__":
    unittest.main()
