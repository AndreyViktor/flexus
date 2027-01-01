"""The gates of an open round, as the panel shows them while they run."""
from __future__ import annotations

import datetime
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from panel_case import BASE, DEVELOPER, at, event, gate, repository, runner_cycle

from panel import live, rounds
from panel.source import Source
from runner.gates.gates import BLOCKED, FAIL, PASS, Gate, Result
from runner.machine import state
from runner.records import moments, telemetry

COMMIT = "a" * 40
START = event("task_start", 0, purpose="implementation", task_attempt=1)
OPEN = [START, event("session", 1, role=DEVELOPER, session=1)]


def cycle(events):
    found, = live.cycles(events, [], lambda _: True, None)
    return found


class OpenRoundGatesTest(unittest.TestCase):
    def test_each_gate_of_an_open_round_has_its_situation(self):
        # T106 C2: one gate has passed, one runs since minute 6 and one still waits for its turn.
        events = [*OPEN,
                  event("gates_open", 3, gate_stage="task", commit=COMMIT, red=False,
                        gates=["stable", "lint", "unit"]),
                  event("gate_provisional", 5, gate_stage="task", commit=COMMIT, gate="stable", status="PASS",
                        seconds=120.0),
                  event("gate_start", 6, gate_stage="task", commit=COMMIT, gate="lint")]
        round_ = cycle(events)["round"] or {}
        self.assertEqual({item["gate"]: item["state"] for item in round_.get("gates", [])},
                         {"stable": "passed", "lint": "running", "unit": "waiting"})

    def test_a_record_without_the_starts_never_says_that_a_gate_waits(self):
        events = [*OPEN, event("gates_open", 3, gate_stage="task", commit=COMMIT, red=False, gates=["stable", "lint"]),
                  event("gate_provisional", 5, gate="stable", status="FAIL", duration_seconds=120.0)]
        self.assertEqual([(item["gate"], item["state"], item["tests"]) for item in cycle(events)["round"]["gates"]],
                         [("stable", "failed", None), ("lint", "unknown", None)])

    def test_two_definitions_of_a_gate_end_in_the_order_of_their_starts(self):
        opening = event("gates_open", 3, gate_stage="task", commit=COMMIT, red=False, gates=["unit", "unit"], reused=[])
        starts = [event("gate_start", minute, gate="unit") for minute in (3, 4)]
        ended = event("gate_provisional", 5, gate="unit", status="PASS", duration_seconds=120.0)
        self.assertEqual([(item["state"], item["started_at"]) for item in cycle(
            [*OPEN, opening, *starts, ended])["round"]["gates"]], [("passed", at(3)), ("running", at(4))])


class UsualTest(unittest.TestCase):
    def test_only_approved_runs_that_really_ran_count(self):
        # T106 C5: the median of the latest ten.
        runs = [gate("unit", minute, minute + 1) for minute in range(0, 20, 2)]
        runs += [gate("unit", 20, 23), gate("unit", 30, 90, "FAIL"), gate("unit", 30, 90, reused_from=COMMIT),
                 gate("unit", 30, 90, same_as="other"), gate("lint", 1, 2, "FAIL")]
        self.assertEqual(rounds.usual(runs), {"unit": {"median": 60.0, "of": 10}})


def result(name, status=PASS, tests=(), **extra):
    return Result(Gate(name, "projeto", ("true",)), status, "", duration=60.0, tests=tests, **extra)


class PanelRoundsTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = repository(directory.name)
        (self.project / "docs").mkdir()
        (self.project / "docs/TASKS.md").write_text("| T001 | IN_PROGRESS | — | um | evidência |\n", encoding="utf-8")
        # The panel finds the process by the name of the cycle, which has its moment and number.
        self.name = f"{datetime.datetime.now():%Y%m%dT%H%M%S}-{os.getpid()}"

    def status(self, then):
        runner_cycle(self.project, name=self.name, closed=False, then=then)
        source = Source(self.project)
        source.refresh()
        return source.status()

    def box(self, found, name="gates"):
        entry, = found["cycles"]
        return next(step for step in entry["diagram"]["steps"] if step["id"] == name)

    def test_an_open_round_has_each_situation_with_its_times_and_failed_tests(self):
        def then(records):
            records.gate("task", BASE, result("unit", started=0.0, finished=60.0))
            records.gates_open("task", BASE, False, ["unit", "lint", "panel", "docs"], [("config", COMMIT)])
            for name in ("unit", "lint", "panel"):
                records.gate_start("task", BASE, name)
            records.gate_provisional("task", BASE, "unit", PASS, 90.0)
            records.gate_provisional("task", BASE, "lint", FAIL, 5.0, ["test_a (test_a.Case)"])

        found = self.status(then)
        entry, = found["cycles"]
        gates = {item["gate"]: item for item in entry["round"]["gates"]}
        self.assertEqual({name: (item["state"], item["seconds"]) for name, item in gates.items()},
                         {"unit": ("passed", 90.0), "lint": ("failed", 5.0), "panel": ("running", None),
                          "docs": ("waiting", None), "config": ("reused", None)})
        self.assertEqual((gates["panel"]["started_at"], gates["docs"]["started_at"]), (at(0), None))
        self.assertEqual(gates["lint"]["tests"], ["test_a (test_a.Case)"])
        # T125 C4: the open round tells the commit of each reused gate.
        self.assertEqual(gates["config"]["reused_from"], COMMIT)
        self.assertEqual((gates["unit"]["usual"], gates["panel"]["usual"]), ({"median": 60.0, "of": 1}, None))
        self.assertEqual(entry["diagram"]["at"], "gates")

    def test_recorded_passes_keep_every_gate_of_the_latest_and_the_refusals_of_the_others(self):
        # T106 C2 and C3.
        def then(records):
            records.gate("task", BASE, result("unit", FAIL, ("test_a (test_a.Case)",)))
            records.gate("task", BASE, result("lint"))
            records.session(DEVELOPER, 3, 2, 1)
            records.gate("task", BASE, result("unit"))
            records.gate("task", BASE, result("lint", reused_from=BASE))
            records.gate("task", BASE, result("docs", BLOCKED))
            records.gate("task", BASE, result("release", "NOT_APPLICABLE"))

        found = self.status(then)
        first, last = self.box(found)["runs"]
        self.assertEqual(first["gates"], [{"gate": "unit", "state": "failed", "seconds": 60.0,
                                           "tests": ["test_a (test_a.Case)"]}])
        self.assertEqual([(item["gate"], item["state"]) for item in last["gates"]],
                         [("unit", "passed"), ("lint", "reused"), ("docs", "blocked")])
        self.assertEqual([item.get("reused_from") for item in last["gates"]], [None, BASE, None])
        self.assertEqual((last["of"], last["failed"]), (3, ["docs"]))
        self.assertNotIn("release", [item["gate"] for item in found["cycles"][0]["gates"]])

    def test_a_round_waiting_for_its_turn_runs_no_gate(self):
        # T106 C4.
        found = self.status(lambda records: records.gates_waiting("task", BASE))
        entry, = found["cycles"]
        self.assertEqual((entry["round"], entry["phase"]["kind"], self.box(found)["state"]), (None, "waiting", "held"))

    def checking(self, record):
        records = telemetry.Telemetry(self.project / ".git" / telemetry.DIRECTORY)
        records.name = self.name
        with mock.patch.object(moments, "now", lambda: at(0)):
            records.start("implementation", "principal", state.current_process(), None, "T001", 1)
            record(records)
        records._events.close()
        source = Source(self.project)
        source.refresh()
        check, = source.status()["checks"]
        return check

    def test_the_initial_check_shows_its_round_and_not_a_step_of_gates(self):
        def record(records):
            records.gates_open("task", BASE, False, ["unit"])
            records.gate_start("task", BASE, "unit")

        check = self.checking(record)
        self.assertEqual([(item["gate"], item["state"]) for item in check["round"]["gates"]], [("unit", "running")])
        self.assertEqual(check["diagram"]["at"], "check")

    def test_the_initial_check_waiting_for_its_turn_has_no_round(self):
        check = self.checking(lambda records: records.gates_waiting("task", BASE))
        self.assertIsNone(check["round"])
        self.assertIsNotNone(check["waiting_since"])

    def test_the_experiment_has_no_part_in_the_usual_time(self):
        records = telemetry.Telemetry(self.project / ".git" / telemetry.DIRECTORY)
        records.name = "20261220T000000-1"
        records.start("experiment", "principal", state.current_process(), None, "T001", 1)
        records.gate("task", BASE, result("unit"))
        records.begin("T001")
        records._events.close()
        source = Source(self.project)
        source.refresh()
        self.assertEqual(source.usual["gates"], {})


if __name__ == "__main__":
    unittest.main()
