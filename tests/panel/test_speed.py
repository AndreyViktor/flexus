"""Status without repeated calculations, and screens that do not wait for each other."""
from __future__ import annotations

import json
import threading
import unittest
from unittest import mock

from panel_case import CYCLE
from test_source import Case

from panel.__main__ import Panel
from panel.records import sessions
from panel.source import Source
from runner import report

OTHER, TRIAL = "20261225T000000-1", "20261224T000000-1"
# Only detects a hang: the tests wait for events.
HANG = 30


class PartsTest(Case):
    def setUp(self):
        super().setUp()
        self.cycle(CYCLE, "implementation")
        self.cycle(TRIAL, "experiment")
        self.cycle(OTHER, "implementation", task="T002")
        self.source = Source(self.project)

    def built(self):
        """The tasks of each report built by a new reading of Status."""
        with mock.patch.object(report, "build", wraps=report.build) as build:
            self.source.reading().status()
        return [{record["task"] for record in call.args[0]["records"]} for call in build.call_args_list]

    def test_a_reading_without_a_change_calculates_nothing(self):
        # T137 C2
        self.assertTrue(self.built())
        self.assertEqual(self.built(), [])

    def test_a_change_calculates_only_its_task(self):
        # T137 C2
        self.built()
        self.cycle(OTHER, "implementation", 3, task="T002")
        self.assertEqual(self.built(), [{"T002"}])
        self.assertEqual([row["number"] for row in self.source.rows if row["task"] == "T002"], [1, 2, 3])
        self.assertEqual(self.built(), [])

    def test_the_backlog_changes_no_part(self):
        self.built()
        self.backlog.write_text("| T001 | DONE | — | Primeira entrega | Faz algo. |\n")
        self.assertEqual(self.built(), [])
        self.assertEqual(self.source.status()["states"], {"DONE": 1})

    def test_the_parts_are_the_ones_of_the_whole_report(self):
        # T137 C4
        # A second attempt, a correction and a task with sessions and no events.
        path = self.runs / f"{OTHER}.events.ndjson"
        lines = [json.loads(line) for line in path.read_text().splitlines()]
        again = [{**lines[0], "cycle": "20261226T000000-1", "task_attempt": 2, "previous_attempt": 1, "reason": "scope"},
                 *({**line, "cycle": "20261226T000000-1"} for line in lines[1:])]
        (self.runs / "20261226T000000-1.events.ndjson").write_text("".join(json.dumps(line) + "\n" for line in again))
        self.cycle("20261227T000000-1", "implementation", task="T000")
        (self.runs / "20261227T000000-1.events.ndjson").unlink()
        self.source.refresh()
        inputs = self.source.reader.collect()
        own = {key: [item for item in inputs[key] if item["cycle"] != TRIAL] for key in ("records", "events")}
        whole = report.build({**inputs, **own})
        self.assertEqual(self.source.rows, sessions(report.build(inputs), inputs["records"], inputs["prices"]))
        self.assertEqual(self.source.qualities, {task: found["quality"] for task, found in whole["tasks"].items()})
        self.assertEqual({key: self.source.document[key] for key in whole}, whole)
        self.assertEqual([row["total"] is None for row in whole["time"]], [False, False, False, True])
        with self.assertRaises(KeyError):
            self.source.document["ausente"]


class TogetherTest(Case):
    def setUp(self):
        super().setUp()
        self.cycle(CYCLE, "implementation")
        self.panel = Panel([self.project])

    def test_a_slow_screen_does_not_hold_the_others(self):
        # T137 C3
        entered, release, found = threading.Event(), threading.Event(), {}

        def slow(*_):
            entered.set()
            release.wait(HANG)
            return {"slow": True}

        def ask(name):
            found[name] = self.panel.get(f"/api/projects/projeto/{name}")

        with mock.patch.object(Source, "workflows", slow):
            threads = [threading.Thread(target=ask, args=(name,), daemon=True) for name in ("workflows", "status")]
            self.addCleanup(release.set)
            threads[0].start()
            self.assertTrue(entered.wait(HANG))
            threads[1].start()
            threads[1].join(HANG)
            self.assertEqual(list(found), ["status"])
            release.set()
            threads[0].join(HANG)
        self.assertEqual(found["workflows"], {"slow": True})

    def test_a_reading_keeps_its_records_when_another_one_finds_more(self):
        source = self.panel.sources["projeto"]
        before = source.reading()
        self.cycle(CYCLE, "implementation", 3)
        after = source.reading()
        self.assertEqual([len(found.rows) for found in (before, after)], [2, 3])
        self.assertEqual([len(found.document["sessions"]) for found in (before, after)], [2, 3])


if __name__ == "__main__":
    unittest.main()
