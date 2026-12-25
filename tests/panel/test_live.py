"""What the cycle does now, and what asks for a person."""
from __future__ import annotations

import os
import time
import unittest
from unittest import mock

from panel_case import CYCLE, DEVELOPER, PLANNER, REVIEWER, TESTER, at, event, gate, row

from panel import live
from panel.board import board

START = event("task_start", 0, purpose="implementation", task_attempt=1)
OPEN = [START, event("session", 1, role=DEVELOPER, session=1)]

# A task that stopped without quota after twenty minutes and continued in another cycle, two hours later.
FIRST, NEXT = "20261222T230000-1", "20261223T012000-2"
STOPPED = [{**item, "cycle": FIRST} for item in (
    START, event("session", 0, role=PLANNER, session=1), event("session", 10, role=DEVELOPER, session=2),
    gate("runner", 12, 14), event("correction", 15), event("cycle_end", 20, result="stopped", cause="quota"))]
ROWS = [row(PLANNER, cycle=FIRST), row(cycle=FIRST, minute=10, number=2, result="failed", cause="quota"),
        row(cycle=NEXT, minute=140, number=3, ended_at=None, partial=True)]


def cycle(events, rows=(), alive=True, written=None):
    found, = live.cycles(events, list(rows), lambda _: alive, written)
    return found


class CyclesTest(unittest.TestCase):
    def test_open_cycle_follows_the_process(self):
        for alive, expected in ((True, "running"), (False, "lost"), (None, "unknown")):
            with self.subTest(expected):
                found = cycle(OPEN, alive=alive)
                self.assertEqual((found["state"], found["task"]), (expected, "T001"))

    def test_ended_cycle_does_not_consult_the_process(self):
        found, = live.cycles([*OPEN, event("cycle_end", 5, result="stopped", cause="delivery")], [],
                             lambda _: self.fail("processo consultado"))
        self.assertEqual((found["state"], found["cause"], found["phase"]), ("stopped", "delivery", None))

    def test_linux_start_counts_ticks_since_the_boot(self):
        with mock.patch.object(live.sys, "platform", "linux"), \
                mock.patch.object(live.Path, "read_text", return_value="cpu 1 2\nbtime 1000\n"), \
                mock.patch.object(live.os, "sysconf", return_value=100):
            self.assertEqual(live.process_start("boot-id:2550"), 1025.5)

    def test_reused_process_number_is_not_the_runner(self):
        self.assertIs(live.runner_active(f"20200101T000000-{os.getpid()}"), False)
        self.assertIs(live.runner_active(f"20990101T000000-{os.getpid()}"), True)
        self.assertIsNone(live.runner_active("sem-processo"))

    def test_runner_of_the_hour_that_repeats_is_not_a_reused_number(self):
        # The name of the cycle has the local time, and 01:30 happens twice when the summer time ends.
        def restore(zone=os.environ.get("TZ")):
            os.environ.pop("TZ") if zone is None else os.environ.update(TZ=zone)
            time.tzset()

        self.addCleanup(restore)
        os.environ["TZ"] = "America/New_York"
        time.tzset()
        second = 1793514600.0
        self.assertEqual(time.strftime("%Y%m%dT%H%M%S", time.localtime(second)), "20261101T013000")
        for start, active in ((second - 3600, True), (second, True), (second + 60, False)):
            with mock.patch.object(live, "process_start", return_value=start):
                self.assertIs(live.runner_active(f"20261101T013000-{os.getpid()}"), active)

    def test_sessions_of_another_task_of_the_cycle_stay_out(self):
        found = cycle([*OPEN, event("task_end", 5, result="done"), event("task_start", 6, task="T002", purpose=None)],
                      [row(number=1), row(task="T002", number=2)])
        self.assertEqual([(found["task"], [item["number"] for item in found["sessions"]])], [("T002", [2])])

    def test_past_executions_of_the_experiment_leave_the_room_to_the_deliveries(self):
        events = []
        for name, purpose in (("1-1", "implementation"), ("2-1", "experiment"), ("3-1", "experiment")):
            events += [{**event(kind, 1, purpose=purpose, result="finished", cause=None), "cycle": f"2026121{name}"}
                       for kind in ("task_start", "cycle_end")]
        self.assertEqual([found["cycle"] for found in live.cycles(events, [])], ["20261213-1", "20261211-1"])


class DeliveryTest(unittest.TestCase):
    """A task belongs to a delivery, which may cross cycles, and a cycle may hold more than one task."""

    def resumed(self, events=STOPPED, written=None, rows=ROWS, **start):
        opened = [{**item, "cycle": NEXT} for item in (
            {**START, "at": at(140), **start}, event("resume", 140), event("session", 140, role=DEVELOPER, session=3))]
        return live.cycles([*events, *opened], rows, lambda _: True, written)

    def test_resumed_task_keeps_what_the_cycles_before_it_did(self):
        now, before = self.resumed()
        self.assertEqual([(item["cycle"], item["number"]) for item in now["sessions"]],
                         [(FIRST, 1), (FIRST, 2), (NEXT, 3)])
        self.assertEqual((now["cycles"], now["corrections"], now["gates"]),
                         ([FIRST, NEXT], 1, [{"gate": "runner", "status": "PASS"}]))
        self.assertEqual((now["phase"]["kind"], now["phase"]["session"], now["state"]), ("session", 3, "running"))
        self.assertEqual([item["number"] for item in before["sessions"]], [1, 2])

    def test_time_of_a_resumed_task_leaves_the_wait_out(self):
        now, before = self.resumed()
        self.assertEqual((now["counted_from"], now["waited"]), (at(120), 7200.0))
        self.assertEqual((before["counted_from"], before["waited"]), (at(0), 0.0))
        # A Runner that died wrote no end. The records say until when it worked, as in the report, and a copy of them
        # changes the date of the files.
        for session, worked in ((ROWS[1], 15), ({**ROWS[1], "ended_at": at(30)}, 30),
                                ({**ROWS[1], "ended_at": None, "partial": True, "duration_seconds": 1500.0}, 35)):
            now, _ = self.resumed(STOPPED[:-1], {FIRST: at(900)}, rows=[ROWS[0], session, ROWS[2]])
            self.assertEqual((now["counted_from"], now["waited"]), (at(140 - worked), (140 - worked) * 60.0))

    def test_only_the_same_attempt_of_the_same_task_is_one_delivery(self):
        for change in ({"task_attempt": 2}, {"task_attempt": None}, {"task": "T002"}):
            with self.subTest(change):
                now = self.resumed(**change)[0]
                self.assertEqual((now["cycles"], now["counted_from"]), ([NEXT], at(140)))
        # Each execution of the experiment starts the task again in its own clone.
        now, _ = self.resumed(purpose="experiment")
        self.assertEqual(now["cycles"], [NEXT])
        now, = self.resumed([{**item, "purpose": "experiment"} for item in STOPPED])
        self.assertEqual(now["cycles"], [NEXT])

    def test_task_of_a_queue_counts_from_its_own_start(self):
        found = cycle([*OPEN, event("task_end", 5, result="done"), event("task_start", 6, task="T002", task_attempt=1)],
                      [row(number=1), row(task="T002", number=1, cost=.5)])
        self.assertEqual((found["started_at"], found["counted_from"]), (at(0), at(6)))
        self.assertEqual(found["whole"], {"tasks": ["T001", "T002"], "sessions": 2, "cost": 1.5})

    def test_each_cycle_of_the_list_counts_only_what_it_did(self):
        now, before = self.resumed()
        self.assertEqual(now["whole"], {"tasks": ["T001"], "sessions": 1, "cost": 1.0})
        self.assertEqual(before["whole"], {"tasks": ["T001"], "sessions": 2, "cost": 2.0})
        self.assertIsNone(cycle(OPEN, [row(cost=None)])["whole"]["cost"])


class PhaseTest(unittest.TestCase):
    def phase(self, events, rows=()):
        found = cycle(events, rows)["phase"]
        return found["kind"], found["role"], found["since"]

    def test_session_then_checks_then_the_next_session(self):
        working = row(minute=1, ended_at=None, partial=True)
        self.assertEqual(self.phase(OPEN), ("session", DEVELOPER, at(1)))
        self.assertEqual(self.phase(OPEN, [working]), ("session", DEVELOPER, at(1)))
        # The harness reported a result, with its cost, and went on: the record has no end yet.
        reported = {**working, "partial": False}
        self.assertEqual(self.phase(OPEN, [reported]), ("session", DEVELOPER, at(1)))
        self.assertEqual(cycle(OPEN, [reported])["phase"]["session"], 1)
        # The gates only write their results when the round ends, so nothing but the end of the session shows them.
        ended = row(minute=1, seconds=240)
        self.assertEqual(self.phase(OPEN, [ended]), ("checks", DEVELOPER, at(5)))
        self.assertEqual(self.phase([*OPEN, gate("runner", 5, 9), event("session", 9, role=REVIEWER, session=2)],
                                    [ended]), ("session", REVIEWER, at(9)))

    def test_opening(self):
        self.assertEqual(self.phase([START]), ("opening", None, at(0)))
        self.assertEqual(self.phase([*OPEN, event("task_end", 7, result="done")]), ("opening", None, at(7)))

    def test_usual_time_of_the_checks_comes_from_what_followed_each_session(self):
        events, rows = [], []
        for number in range(6):
            name = f"2026122{number}T000000-1"
            rows.append(row(cycle=name, minute=0, seconds=60))
            events += [{**event("session", 0, role=DEVELOPER, session=1), "cycle": name},
                       {**event("session", 2 + number, role=REVIEWER, session=2), "cycle": name}]
        found = live.usual_times(events, rows)
        self.assertEqual(found["checks"][DEVELOPER], {"median": 210.0, "p90": 360.0, "longest": 360.0, "of": 6})
        self.assertEqual(found["session"][(DEVELOPER, "claude-opus-5-5", "low")]["median"], 60.0)
        # No gate runs after a session that failed, such as one without quota.
        failed = [*rows[1:], {**rows[0], "result": "failed"}]
        self.assertEqual(live.usual_times(events, failed)["checks"][DEVELOPER]["of"], 5)


class AttentionTest(unittest.TestCase):
    USUAL = {"session": {(DEVELOPER, "claude-opus-5-5", "low"): {"median": 300.0, "p90": 600.0, "longest": 1200.0,
                                                                 "of": 9}},
             "checks": {DEVELOPER: {"median": 540.0, "p90": 900.0, "longest": 3480.0, "of": 60}}}

    def alerts(self, events, rows=(), alive=True, now=at(5), written=None, backlog="", usual=None, pending=True):
        recent = live.cycles(events, list(rows), lambda _: alive, written, usual or self.USUAL)
        found = live.attention(board(backlog), recent, now, pending=pending)
        return [(item["kind"], item["level"], item["task"]) for item in found]

    def test_silence_during_the_gates_is_not_idleness(self):
        ended = row(minute=1, seconds=60)
        # The longest round took 58 minutes. A little more than that is not a sign of a problem.
        self.assertEqual(self.alerts(OPEN, [ended], now=at(75)), [])
        self.assertEqual(self.alerts(OPEN, [ended], now=at(95)), [("slow", "warning", "T001")])

    def test_step_that_usually_takes_no_time_is_not_slow_at_once(self):
        ended, instant = row(minute=1, seconds=60), {"session": {}, "checks": {DEVELOPER: {"longest": 0.0}}}
        self.assertEqual(self.alerts(OPEN, [ended], now=at(3), usual=instant), [])
        self.assertEqual(self.alerts(OPEN, [ended], now=at(13), usual=instant), [("slow", "warning", "T001")])

    def test_session_without_an_answer_is_idle(self):
        working = row(minute=1, ended_at=None, partial=True)
        self.assertEqual(self.alerts(OPEN, [working], now=at(20)), [("idle", "warning", "T001")])
        # Consumption written after the last event is activity.
        self.assertEqual(self.alerts(OPEN, [working], now=at(20), written={CYCLE: at(19)}), [])
        self.assertEqual(self.alerts(OPEN, [working], now=at(25), written={CYCLE: at(24)}), [])
        self.assertEqual(self.alerts(OPEN, [working], now=at(40), written={CYCLE: at(39)}), [("slow", "warning", "T001")])

    def test_execution_of_the_experiment_that_stopped(self):
        trial = [{**START, "purpose": "experiment"}, OPEN[1]]
        stopped = [*trial, event("cycle_end", 5, result="stopped", cause="delivery")]
        self.assertEqual(self.alerts(trial, alive=False), [("lost", "critical", "T001")])
        self.assertEqual(self.alerts(stopped), [("stopped", "warning", "T001")])
        # The last execution may stop, which is a valid result, and nothing is left to run.
        self.assertEqual(self.alerts(stopped, pending=False), [])
        self.assertEqual(self.alerts([*trial, event("cycle_end", 5, result="finished", cause=None)]), [])

    def test_backlog_that_the_runner_refuses(self):
        backlog = "| T001 | IN_PROGRESS | — | A | a |\n| T002 | IN_PROGRESS | — | B | b |\n"
        self.assertEqual(self.alerts([], backlog=backlog), [("blocked", "critical", "T001")])
        self.assertEqual(self.alerts(OPEN, backlog=backlog.splitlines()[0] + "\n"), [])

    def test_person_first_sentence_and_the_rest(self):
        backlog = ("| T001 | DONE + ACEITE_PENDENTE | — | A | [AGUARDA_HUMANO] Conferir o [guia](g.md). Depois, decidir. "
                   "[Evidências](e.md) |\n| T002 | TODO | T001 | B | [AGUARDA_HUMANO] Autorizar o custo. |\n")
        found = live.attention(board(backlog), [], at(0))
        self.assertEqual([(item["kind"], item["task"], item["text"], item["more"]) for item in found],
                         [("acceptance", "T001", "Conferir o guia.", "Depois, decidir."),
                          ("human", "T002", "Autorizar o custo.", "")])



class RoundTest(unittest.TestCase):
    EVENTS = [*OPEN, event("gates_open", 3, gate_stage="task", commit="a" * 40, red=False, gates=["unit", "lint"]),
              event("gate_provisional", 9, gate="lint", status="FAIL")]

    def test_only_a_cycle_that_may_run_has_a_round(self):
        # T072 C3
        found = cycle(self.EVENTS)
        self.assertEqual((found["round"]["pending"], found["round"]["opened_at"]), (["unit"], at(3)))
        self.assertEqual(found["gates"], [])
        self.assertIsNone(cycle(self.EVENTS, alive=False)["round"])
        self.assertIsNone(cycle([*self.EVENTS, event("cycle_end", 10, result="stopped", cause="human")])["round"])

    def test_the_progress_of_a_round_changes_no_measure(self):
        # T072 C4: a Runner that died during a round.
        first = [{**item, "cycle": FIRST} for item in self.EVENTS]
        opened = [{**item, "cycle": NEXT} for item in (
            {**START, "at": at(140)}, event("session", 140, role=DEVELOPER, session=2))]
        now, _ = live.cycles([*first, *opened], [], lambda _: True)
        self.assertEqual((now["counted_from"], now["waited"]), (at(139), 8340.0))

if __name__ == "__main__":
    unittest.main()
