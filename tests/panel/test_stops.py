"""Cycles that stopped, waited, were paused or cancelled, in the files that the Runner itself writes."""
from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock

from app_case import overview, run
from panel_case import CYCLE, ROLES, SECOND, at, critical, repository, runner_cycle, runner_request

from panel import machine
from panel.source import Source
from providers.contract import Waiting
from runner.delivery.outcomes import DeliveryError
from runner import ledger
from runner.machine import state
from runner.records import moments, telemetry

BACKLOG = "| T001 | {} | — | Primeira | Faz algo. |\n| T002 | TODO | T001 | Segunda | Faz outra. |\n"
LATER = "20261223T000000-14701"
ALIVE = f"20990101T000000-{os.getpid()}"
QUOTA = Waiting("sem cota", "quota", "claude-code", at(50), 1)


class StopTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = repository(directory.name)
        (self.project / "docs").mkdir()
        self.backlog("IN_PROGRESS")

    def backlog(self, found):
        (self.project / "docs/TASKS.md").write_text(BACKLOG.format(found))

    def status(self, now=at(10)):
        source = Source(self.project)
        source.refresh()
        with mock.patch.object(moments, "now", lambda: now):
            return source.status()

    def alerts(self, **values):
        return [(item["kind"], item["level"], item["task"]) for item in self.status(**values)["attention"]]

    def test_wait_tells_until_when_and_then_that_it_can_go_on(self):
        runner_cycle(self.project, QUOTA)
        found = self.status()
        self.assertEqual((found["execution"]["state"], found["execution"]["until"]), ("waiting_quota", at(50)))
        self.assertEqual(found["execution"]["auto_resume"], {"limit": 5, "used": 2})
        self.assertEqual(self.alerts(), [("waiting", "warning", "T001")])
        self.assertEqual(self.alerts(now=at(51)), [("ready", "warning", "T001")])

    def test_effect_without_return_stays_until_a_person_marks_it(self):
        runner_cycle(self.project, KeyboardInterrupt(), request=state.PAUSE)
        common = self.project / ".git"
        records = telemetry.Telemetry(common / telemetry.DIRECTORY)
        records.name = LATER
        with records:
            records.begin("T001", state.Execution(common / state.DIRECTORY).load(), None)
            counts = dict.fromkeys(("criteria", "severity", "category", "origin", "basis", "previous"), {})
            records.review(1, "approved", counts, "0.6.0", [{"refusal": "3.1", "action": "push"}])
        found = self.status()["attention"][0]
        self.assertEqual((found["kind"], found["level"], found["task"], found["effects"]),
                         ("irreversible", "critical", "T001", [{"refusal": "3.1", "action": "push"}]))
        # The page tells it and has the command, which the person copies.
        found = {**self.status(), "machine": machine.machine([("projeto", "projeto", self.status())], "projeto")}
        found["attention"][0]["command"] = "flexus seen --task T001"
        text = run({"/api/overview": overview(), "/api/projects/projeto/status": found}, address="#status")["text"]
        for expected in ("efeito sem volta", "push (recusa 3.1)", "flexus seen --task T001"):
            self.assertIn(expected, text)
        self.assertEqual(len(ledger.see(self.project, "T001")), 1)
        self.assertEqual(self.alerts(), [("paused", "warning", "T001")])

    def test_wait_without_a_reported_time(self):
        runner_cycle(self.project, Waiting("sem cota", "quota", "claude-code", None, 1))
        self.assertEqual(self.alerts(now=at(51)), [("waiting", "warning", "T001")])

    def test_pause_asked_during_the_cycle(self):
        runner_cycle(self.project, KeyboardInterrupt(), request=state.PAUSE)
        self.assertEqual(self.status()["cycles"][0]["state"], "paused")
        self.assertEqual(self.alerts(), [("paused", "warning", "T001")])

    def test_command_without_a_cycle_is_not_another_cycle(self):
        runner_cycle(self.project, QUOTA)
        runner_request(self.project, state.PAUSE, LATER, 5)
        self.assertEqual([cycle["cycle"] for cycle in self.status()["cycles"]], [CYCLE])
        self.assertEqual(self.alerts(), [("paused", "warning", "T001")])
        # The pause keeps the time of the wait, which the Runner still requires.
        self.assertEqual(self.status()["execution"]["until"], at(50))

    def test_cancelled_execution_waits_for_the_backlog(self):
        runner_cycle(self.project, DeliveryError("recusada"))
        runner_request(self.project, state.CANCEL, LATER, 5)
        self.assertEqual(self.alerts(), [("cancelled", "warning", "T001")])
        self.assertIsNone(self.status()["execution"])
        self.backlog("TODO")
        self.assertEqual(self.alerts(), [])

    def test_failure_is_urgent_and_an_interruption_is_not(self):
        runner_cycle(self.project, DeliveryError("recusada"))
        self.assertEqual(self.alerts(), [("stopped", "critical", "T001")])
        self.backlog("DONE")
        self.assertEqual(self.alerts(), [])
        self.backlog("IN_PROGRESS")
        runner_cycle(self.project, KeyboardInterrupt(), name=LATER, minute=5)
        self.assertEqual(self.alerts(), [("stopped", "warning", "T001")])

    def test_runner_that_died_and_runner_at_work(self):
        runner_cycle(self.project, closed=False)
        self.assertEqual(self.alerts(), [("lost", "critical", "T001")])
        runner_cycle(self.project, name=ALIVE, minute=5, request=state.PAUSE, closed=False)
        found = self.status()
        self.assertEqual((found["execution"]["request"], found["execution"]["queue"]),
                         ("pause", [{"id": "T002", "title": "Segunda"}]))
        # What follows the open task is known, but there is nothing to run by hand now.
        self.assertEqual((found["next"]["id"], found["commands"]), ("T002", {}))
        source = Source(self.project)
        source.refresh()
        self.assertEqual((source.tasks()["queue"], source.summary()["next"]), (["T002"], "T002"))
        self.assertEqual(found["execution"]["agents"]["reviewer"], {"model": "claude-opus-5-5", "effort": "high"})
        self.assertEqual(self.alerts(), [])

    def test_open_cycle_says_which_steps_its_workflow_still_has(self):
        runner_cycle(self.project, name=ALIVE, closed=False, workflow=critical())
        found = self.status()
        self.assertEqual(found["cycles"][0]["workflow"], {"name": "critical", "roles": [*ROLES, SECOND]})
        self.assertEqual(list(found["execution"]["agents"]), [*ROLES, SECOND])

    def test_history_tells_a_runner_at_work_from_one_that_died(self):
        for name, expected in ((LATER, "lost"), (ALIVE, "running")):
            runner_cycle(self.project, name=name, closed=False)
            source = Source(self.project)
            source.refresh()
            self.assertEqual(source.task("T001")["history"][0]["state"], expected)
        runner_cycle(self.project, QUOTA, name=f"20990102T000000-{os.getpid()}")
        source.refresh()
        self.assertEqual(source.task("T001")["history"][0]["state"], "stopped")

    def test_finished_cycle_asks_for_nothing(self):
        runner_cycle(self.project)
        self.backlog("DONE")
        self.assertEqual((self.alerts(), self.status()["execution"]), ([], None))


if __name__ == "__main__":
    unittest.main()
