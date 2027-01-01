"""The Status screen during and after the round of gates that a resumption runs before its first session."""
from __future__ import annotations

import datetime
import os
import tempfile
import unittest
from unittest import mock

from panel_case import BASE, at, repository, runner_cycle

from panel.source import Source
from providers.contract import Waiting
from runner.machine import state
from runner.records import moments, telemetry

FIRST = "20261222T232930-14700"


class ResumedRoundTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = repository(directory.name)
        (self.project / "docs").mkdir()
        (self.project / "docs/TASKS.md").write_text("| T001 | IN_PROGRESS | — | um | evidência |\n", encoding="utf-8")
        # A cycle stopped for quota, and the one that resumes it, whose process is this one.
        runner_cycle(self.project, Waiting("sem cota", "quota", "claude-code", at(50), 1), name=FIRST)
        self.name = f"{datetime.datetime.now():%Y%m%dT%H%M%S}-{os.getpid()}"

    def resume(self, error=None, closed=True):
        """Adopt the record and open the round of gates, as the Runner does before the pending session."""
        common = self.project / ".git"
        records = telemetry.Telemetry(common / telemetry.DIRECTORY)
        records.name = self.name
        recorded = state.Execution(common / state.DIRECTORY).load()
        execution = state.Execution(common / state.DIRECTORY,
                                    dict(recorded["cycle"]), settled=records.request)
        with mock.patch.object(moments, "now", lambda: at(20)):
            execution.adopt(recorded)
            records.begin("T001", execution.document, recorded)
            records.gates_open("task", BASE, False, ["unit"])
            records.gate_start("task", BASE, "unit")
            if not closed:
                records._events.close()
                return
            try:
                with records, execution:
                    if error:
                        raise error
            except RuntimeError as found:
                if found is not error:
                    raise

    def status(self):
        source = Source(self.project)
        source.refresh()
        return source.status()

    def gates(self, found):
        entry = next(item for item in found["cycles"] if item["cycle"] == self.name)
        return entry, next(step for step in entry["diagram"]["steps"] if step["id"] == "gates")

    def test_the_resumed_cycle_runs_its_gates_and_the_earlier_wait_is_gone(self):
        # T136 C2
        self.assertIn("ready", [item["kind"] for item in self.status()["attention"]])
        self.resume(closed=False)
        found = self.status()
        entry, step = self.gates(found)
        self.assertEqual([item["cycle"] for item in found["cycles"] if item["state"] == "running"], [self.name])
        self.assertEqual([(item["gate"], item["state"]) for item in entry["round"]["gates"]], [("unit", "running")])
        self.assertEqual((entry["diagram"]["at"], step["state"]), ("gates", "now"))
        self.assertEqual([item["kind"] for item in found["attention"]], [])

    def test_a_round_that_fails_or_a_dead_runner_shows_the_new_stop(self):
        # T136 C3
        for kind, options in (("stopped", {"error": RuntimeError("Gate unit falhou")}), ("lost", {"closed": False})):
            with self.subTest(kind):
                self.setUp()
                self.resume(**options)
                # The dead Runner is this process under another moment of start.
                with mock.patch.object(state, "process_identity", lambda pid: None) if kind == "lost" \
                        else mock.MagicMock():
                    found = self.status()
                self.assertEqual([item["kind"] for item in found["attention"]], [kind])


if __name__ == "__main__":
    unittest.main()
