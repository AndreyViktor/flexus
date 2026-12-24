"""Sessions: cost, day, kind of pass and share of each token."""
from __future__ import annotations

import os
import time
import unittest
from unittest import mock

from panel_case import CYCLE, DEVELOPER, REVIEWER, TESTER, at, inputs, record

from panel import records
from runner import report


def rows(items, **extra):
    found = inputs(items, **extra)
    return records.sessions(report.build(found), found["records"], found["prices"])


class SessionsTest(unittest.TestCase):
    def test_totals_equal_the_report(self):
        found = inputs([record(1), record(2, REVIEWER, cost_usd=0.5)])
        document = report.build(found)
        for role, group in document["groups"]["role"].items():
            self.assertEqual(sum(row["cost"] for row in records.sessions(document, found["records"], found["prices"])
                                 if row["role"] == role), group["cost_usd"]["value"])

    def test_reported_cost_wins_and_missing_stays_null(self):
        reported, = rows([record(cost_usd=0.0)])
        self.assertEqual((reported["cost"], reported["cost_origin"]), (0.0, "harness"))
        estimated, = rows([record(cost_usd=None)])
        self.assertEqual((estimated["cost"], estimated["cost_origin"]), (0.068040, "estimated"))
        missing, = rows([record(cost_usd=None, model="gpt-6.2-sol", models=None)])
        self.assertEqual((missing["cost"], missing["cost_origin"], missing["parts"]), (None, None, None))

    def test_parts_sum_to_the_cost_in_the_proportion_of_the_prices(self):
        found, = rows([record(cost_usd=6.804)])
        # Prices per million: write 8, read 0.2, output 20, input 4. The session costs 100 times the table.
        self.assertEqual({kind: round(value, 3) for kind, value in found["parts"].items()},
                         {"write": 0.8, "read": 2.0, "output": 4.0, "input": 0.004})

    def test_day_is_the_local_day_of_the_session_and_not_of_its_cycle(self):
        with mock.patch.dict(os.environ, {"TZ": "America/Sao_Paulo"}):
            time.tzset()
            self.addCleanup(time.tzset)
            before, after = rows([record(1), record(2, started_at="2026-12-23T03:00:00Z")])
            self.assertEqual((CYCLE[:8], before["day"], after["day"]), ("20261222", "2026-12-22", "2026-12-23"))
            old, = rows([record(started_at=None, ended_at=None)])
            self.assertEqual(old["day"], "2026-12-22")

    def test_each_session_tells_whether_it_repeats_the_work(self):
        found = rows([record(1, TESTER), record(2, DEVELOPER, result="rejected"), record(3, DEVELOPER),
                      record(4, REVIEWER, result="changes_requested"), record(5, DEVELOPER), record(6, REVIEWER)])
        self.assertEqual([row["pass"] for row in sorted(found, key=lambda row: row["number"])],
                         ["first", "first", "recovery", "first", "correction", "correction"])

    def test_session_after_a_wait_or_an_interruption_continues_the_work(self):
        # A recovery is one more chance after a failure, which the Runner limits. Nothing failed here.
        for cause, expected in (("quota", "resumed"), ("provider", "resumed"), ("interrupted", "resumed"),
                                ("delivery", "recovery"), ("configuration", "recovery")):
            with self.subTest(cause):
                found = rows([record(1, DEVELOPER, result="failed", cause=cause), record(2, DEVELOPER)])
                self.assertEqual([row["pass"] for row in found], ["first", expected])

    def test_new_attempt_of_the_task_is_a_restart(self):
        started = [{"event": "task_start", "at": at(minute), "cycle": cycle, "task": "T001", "role": None, "session": None,
                    "purpose": "implementation", "task_attempt": attempt, "previous_attempt": None, "reason": None,
                    "comparable": True} for minute, cycle, attempt in ((0, CYCLE, 1), (40, "20261223T000000-2", 2))]
        found = rows([record(1), record(1, cycle="20261223T000000-2", started_at=at(41)),
                      record(2, cycle="20261223T000000-2", started_at=at(43), result="accepted")], events=started)
        self.assertEqual([row["pass"] for row in found], ["first", "restart", "correction"])

    def test_executions_of_the_experiment_do_not_repeat_each_other(self):
        found = rows([record(1), record(1, cycle="20261223T000000-2", started_at=at(50))],
                     events=[{**start, "cycle": cycle} for cycle in (CYCLE, "20261223T000000-2") for start in (
                         {"event": "task_start", "at": at(0), "task": "T001", "role": None, "session": None,
                          "purpose": "experiment", "task_attempt": 1, "previous_attempt": None, "reason": None,
                          "comparable": True},)])
        self.assertEqual({(row["purpose"], row["pass"]) for row in found}, {("experiment", "first")})


class UsualTest(unittest.TestCase):
    def test_few_sessions_have_no_usual_time(self):
        self.assertIsNone(records.usual([1.0] * 4))
        self.assertEqual(records.usual([float(value) for value in range(10, 0, -1)]),
                         {"median": 5.5, "p90": 9.0, "longest": 10.0, "of": 10})


if __name__ == "__main__":
    unittest.main()
