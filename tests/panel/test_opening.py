"""The check before the first task in the panel: its own card and the box of the first diagram of the cycle."""
import datetime
import os
import tempfile
import unittest
from unittest import mock

from panel_case import BASE, DEVELOPER, repository

from panel.source import Source
from runner.gates.gates import FAIL, PASS, Gate, Result
from runner.machine import state
from runner.records import moments, telemetry

BACKLOG = "| T001 | TODO | — | um | evidência |\n| T002 | TODO | — | dois | evidência |\n"


def at(minute):
    return f"2026-12-23T02:{minute:02d}:00Z"


def seconds(minute):
    return state.datetime.datetime.strptime(at(minute), state.MOMENT).replace(
        tzinfo=state.datetime.timezone.utc).timestamp()


class OpeningPanelTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = repository(directory.name)
        (self.project / "docs").mkdir()
        (self.project / "docs/TASKS.md").write_text(BACKLOG, encoding="utf-8")

    def record(self, name, minute, *tasks, status=None, running=False):
        """A cycle that checks the project for two minutes and then opens the tasks, or stops there."""
        records = telemetry.Telemetry(self.project / ".git" / telemetry.DIRECTORY)
        records.name = name
        with mock.patch.object(moments, "now", lambda: at(minute)):
            records.start("implementation", "principal", state.current_process(), None, "T001", 2)
            records.gates_open("task", BASE, False, ["stable"])
        if running:
            records._events.close()
            return
        with mock.patch.object(moments, "now", lambda: at(minute + 2)):
            records.gate("task", BASE, Result(Gate("stable", "stable", None, None, True), status or PASS, "",
                                              duration=120.0, started=seconds(minute), finished=seconds(minute + 2)))
            for task in tasks:
                records.begin(task)
                records.session(DEVELOPER, 3, 1, 1)
                records.task_end("done", BASE)
            with self.assertRaises(RuntimeError) if status == FAIL else mock.MagicMock():
                with records:
                    if status == FAIL:
                        raise RuntimeError("Gate stable falhou")

    def status(self):
        source = Source(self.project)
        source.refresh()
        return source.status()

    def test_a_running_check_has_its_card_and_the_box_of_the_next_task(self):
        # The panel finds the process by the name of the cycle, which has its moment and number.
        self.record(f"{datetime.datetime.now():%Y%m%dT%H%M%S}-{os.getpid()}", 0, running=True)
        with mock.patch.object(moments, "now", lambda: at(1)):
            found = self.status()
        check, = found["checks"]
        self.assertEqual((check["state"], check["task"], check["pending"], check["seconds"]),
                         ("running", "T001", ["stable"], 60))
        box = check["diagram"]["steps"][0]
        self.assertEqual((box["id"], box["state"], check["diagram"]["at"], check["diagram"]["since"]),
                         ("check", "now", "check", at(0)))
        self.assertEqual(found["cycles"], [])

    def test_a_stopped_check_stays_until_another_cycle(self):
        self.record("20261223T020000-1", 0, status=FAIL)
        check, = self.status()["checks"]
        self.assertEqual((check["state"], check["failed"], check["diagram"]["steps"][0]["state"]),
                         ("stopped", ["stable"], "stopped"))
        self.record("20261223T021000-2", 10, "T001")
        self.assertEqual(self.status()["checks"], [])

    def test_only_the_first_task_of_the_cycle_starts_with_the_check(self):
        self.record("20261223T020000-1", 0, "T001", "T002")
        found = self.status()
        entries = {entry["task"]: entry for entry in [*found["cycles"], *found["previous"]]}
        first = entries["T001"]["diagram"]["steps"][0]
        self.assertEqual((first["id"], first["state"], first["seconds"]), ("check", "done", 120))
        self.assertNotEqual(entries["T002"]["diagram"]["steps"][0]["id"], "check")
        self.assertEqual(found["checks"], [])


if __name__ == "__main__":
    unittest.main()
