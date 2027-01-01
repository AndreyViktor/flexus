"""The check of the project before the first task of a cycle, from events with fixed times."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from runner.records import opening  # noqa: E402

ALIVE, GONE, UNVERIFIED = (lambda start: True), (lambda start: False), (lambda start: None)


def at(minute, second=0):
    return f"2026-01-01T00:{minute:02d}:{second:02d}Z"


def event(name, minute, cycle="c2", task=None, **values):
    return {"event": name, "at": at(minute), "cycle": cycle, "task": task, **values}


def start(minute=10, cycle="c2", purpose="implementation", execution="principal"):
    return event("cycle_start", minute, cycle, purpose=purpose, execution=execution, queue=None, next="T002",
                 limit=1, runner={})


def gate(name, begun, finished, cycle="c2", status="PASS", **values):
    return event("gate", finished, cycle, gate=name, status=status, required=True, excused=False, reused_from=None,
                 same_as=None, started_at=at(begun), finished_at=at(finished), **values)


def opened(minute=10, *names):
    return event("gates_open", minute, gate_stage="task", commit="a" * 40, red=False, gates=list(names))


def provisional(name, minute, status="PASS"):
    return event("gate_provisional", minute, gate=name, status=status)


def end(minute, result="stopped", cause="configuration", cycle="c2"):
    return event("cycle_end", minute, cycle, result=result, cause=cause)


# An older cycle, without cycle_start, whose checks took four minutes.
EARLIER = [gate("stable", 0, 4, "c1"), gate("quick", 0, 1, "c1")]


def current(events, now=at(13), updated_at=None, active=ALIVE, execution="principal"):
    return opening.current(events, execution, updated_at, now, active)


class OpeningTests(unittest.TestCase):
    def test_a_running_check_shows_finished_and_missing_gates_and_the_usual_time(self):
        found = current([*EARLIER, start(), opened(10, "stable", "quick"), provisional("quick", 11)])
        self.assertEqual((found["state"], found["next"], found["seconds"], found["pending"]),
                         ("running", "T002", 180, ["stable"]))
        self.assertEqual(found["gates"], [{"gate": "quick", "status": "PASS", "reused_from": None, "repeated": False}])
        self.assertEqual(found["usual"], {"median": 240, "longest": 240, "of": 1})

    def test_no_usual_time_without_an_approved_check_of_the_same_gates(self):
        refused = [gate("stable", 0, 4, "c1", "FAIL"), gate("quick", 0, 1, "c1")]
        for events in ([], refused, [gate("stable", 0, 4, "c1")]):
            with self.subTest(events=len(events)):
                self.assertIsNone(current([*events, start(), opened(10, "stable", "quick")])["usual"])

    def test_the_wait_for_the_turn_is_apart_from_the_check(self):
        events = [start(), event("gates_waiting", 10, gate_stage="task", commit="a" * 40)]
        found = current(events)
        self.assertEqual((found["waiting_since"], found["seconds"], found["pending"], found["gates"]),
                         (at(10), 0, [], []))
        events += [event("gate_wait", 12, duration_seconds=120.0), opened(12, "stable")]
        found = current(events)
        self.assertEqual((found["waiting_since"], found["seconds"], found["pending"]), (None, 60, ["stable"]))

    def test_a_refused_gate_stops_the_check_and_a_gone_runner_has_no_end(self):
        found = current([start(), gate("stable", 10, 11, status="FAIL"), end(11)])
        self.assertEqual((found["state"], found["cause"], found["failed"], found["seconds"]),
                         ("stopped", "configuration", ["stable"], 60))
        self.assertEqual(current([start()], active=GONE)["state"], "lost")
        self.assertEqual(current([start()], active=UNVERIFIED)["state"], "unknown")

    def test_a_stopped_check_tells_what_it_reused_and_what_it_repeated(self):
        # T103 C5
        reused = {**gate("quick", 10, 10), "reused_from": "b" * 40, "started_at": None, "finished_at": None}
        found = current([start(), reused, gate("stable", 10, 11, status="FAIL", repeated=True), end(11)])
        self.assertEqual([(item["gate"], item["reused_from"], item["repeated"]) for item in found["gates"]],
                         [("quick", "b" * 40, False), ("stable", None, True)])

    def test_a_round_that_left_no_result_names_no_gate(self):
        found = current([start(), opened(10, "stable"), provisional("stable", 11), end(11, cause="security")])
        self.assertEqual((found["state"], found["cause"], found["failed"], found["gates"]),
                         ("stopped", "security", [], []))

    def test_only_the_latest_opening_of_the_execution_without_task_is_current(self):
        stopped = [start(5, "c1"), end(6, cycle="c1")]
        self.assertIsNone(current([*stopped, start(), event("task_start", 11, task="T002")]))
        self.assertIsNone(current([start(), end(11, "finished", None)]))
        self.assertIsNone(current([start()], updated_at=at(11)))
        # A cycle that ended in the same second that the new one began does not hide it.
        self.assertIsNotNone(current([start()], updated_at=at(10)))
        self.assertIsNone(current([start(purpose="experiment")]))
        self.assertIsNone(current([start(execution="T002-1")]))
        self.assertIsNotNone(current([start(execution="T002-1")], execution="T002-1"))

    def test_only_cycles_that_opened_no_task_are_not_executions(self):
        events = [start(5, "c1"), start(), event("task_start", 11, task="T002")]
        self.assertEqual(opening.without_task(events), {"c1"})
        self.assertEqual([item["event"] for item in opening.openings(events)["c2"]], ["cycle_start"])


if __name__ == "__main__":
    unittest.main()
