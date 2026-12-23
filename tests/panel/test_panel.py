from __future__ import annotations

import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from panel.__main__ import server  # noqa: E402
from panel import data  # noqa: E402
from panel.data import Source, cycles, quality, runner_active, sessions, trials  # noqa: E402
from panel.timeline import DETAILS, timeline  # noqa: E402
from runner import report, telemetry  # noqa: E402

CYCLE = "20261222T232930-14700"


def event(name, second, **extra):
    return {"event": name, "at": f"2026-12-23T02:00:{second:02d}Z", "cycle": CYCLE, "task": "T001", "role": None, **extra}


OPEN = [event("task_start", 1, purpose="experiment"), event("gate", 2, gate="runner", status="FAIL"),
        event("gate", 3, gate="runner", status="PASS"), event("session", 4, role="tester")]


class CyclesTest(unittest.TestCase):
    def test_open_cycle_follows_the_process(self):
        for alive, expected in ((True, "running"), (False, "lost"), (None, "unknown")):
            with self.subTest(expected):
                found, = cycles(OPEN, [], lambda _: alive)
                self.assertEqual((found["state"], found["role"], found["task"]), (expected, "tester", "T001"))
                self.assertEqual(found["gates"], [{"gate": "runner", "status": "PASS"}])

    def test_ended_cycle_does_not_consult_the_process(self):
        ended = OPEN + [event("cycle_end", 5, result="stopped", cause="delivery")]
        found, = cycles(ended, [], lambda _: self.fail("processo consultado"))
        self.assertEqual((found["state"], found["cause"]), ("stopped", "delivery"))

    def test_linux_start_counts_ticks_since_the_boot(self):
        with mock.patch.object(data.sys, "platform", "linux"), \
                mock.patch.object(data.Path, "read_text", return_value="cpu 1 2\nbtime 1000\n"), \
                mock.patch.object(data.os, "sysconf", return_value=100):
            self.assertEqual(data.process_start("boot-id:2550"), 1025.5)

    def test_reused_process_number_is_not_the_runner(self):
        self.assertIs(runner_active(f"20200101T000000-{os.getpid()}"), False)
        self.assertIs(runner_active(f"20990101T000000-{os.getpid()}"), True)

    def test_invalid_name_is_unknown(self):
        self.assertIsNone(runner_active("sem-processo"))


class CostTest(unittest.TestCase):
    def row(self, reported, estimated):
        from panel.data import PLAIN, VALUES
        value = {"value": None}
        return sessions({"sessions": [{**dict.fromkeys(PLAIN), **dict.fromkeys(VALUES, value),
                                       "cost_usd": {"value": reported}, "estimated_cost_usd": {"value": estimated}}]})[0]

    def test_reported_cost_wins_and_missing_stays_null(self):
        for reported, estimated, expected in ((0.0, 2.0, (0.0, "harness")), (None, 2.0, (2.0, "estimated")),
                                              (None, None, (None, None))):
            row = self.row(reported, estimated)
            self.assertEqual((row["cost"], row["cost_origin"]), expected)


def gate(second, name, status, seconds, started=None):
    return event("gate", second, gate=name, status=status, duration_seconds=seconds,
                 started_at=started and f"2026-12-23T02:00:{started:02d}Z",
                 finished_at=started and f"2026-12-23T02:00:{started + seconds:02d}Z")


class TimelineTest(unittest.TestCase):
    def test_steps_in_order_with_start_and_duration(self):
        session = {"task": "T001", "cycle": CYCLE, "started_at": "2026-12-23T02:00:01Z", "role": "developer",
                   "model": "m", "effort": "low", "duration_seconds": 9.0, "cost": 1.0, "partial": False}
        steps = timeline([event("task_start", 1, purpose="implementation", task_attempt=1),
                          event("session", 1, role="developer"),
                          # Two gates together, from 10 to 30 and from 20 to 40.
                          gate(41, "a", "PASS", 20, 10), gate(41, "b", "FAIL", 20, 20),
                          event("correction", 42, round=1, findings=2),
                          event("wait_end", 55, cause="quota", started_at="2026-12-23T02:00:45Z", duration_seconds=10),
                          event("cycle_end", 55, result="finished", cause=None)],
                         [session, {**session, "task": "T002"}, {**session, "started_at": None}], "T001")
        self.assertEqual([step["kind"] for step in steps],
                         ["task_start", "session", "gates", "correction", "wait_end", "cycle_end"])
        self.assertEqual((steps[2]["duration_seconds"], steps[2]["passed"], steps[2]["of"], steps[2]["failed"]),
                         (30.0, 1, 2, ["b"]))
        self.assertEqual((steps[4]["at"], steps[4]["duration_seconds"]), ("2026-12-23T02:00:45Z", 10))

    def test_gate_without_start_uses_its_duration(self):
        step, = timeline([gate(30, "a", "PASS", 20)], [], "T001")
        self.assertEqual((step["at"], step["duration_seconds"]), ("2026-12-23T02:00:10Z", 20.0))


class RealRecordsTest(unittest.TestCase):
    """The versioned fixtures of the Runner, through the same report that the panel reads."""

    def inputs(self):
        directory = ROOT / "tests/runner/fixtures"
        events = [item for path in sorted((directory / "events").glob("*.ndjson")) for item in telemetry.load_events(path)]
        self.assertTrue(events)
        records = [{**dict.fromkeys(telemetry.KEYS), "cycle": CYCLE, "task": "T001", "session": number, "role": role,
                    "model": "claude-opus-5-5", "effort": "high", "started_at": f"2026-12-23T02:0{number}:00Z",
                    "duration_seconds": 60.0, "cost_usd": 1.5} for number, role in enumerate(("developer", "reviewer"), 1)]
        return {"records": records, "events": events, "tasks": {}, "corrections": {}, "supervision": [],
                "prices": report.prices.load_table(), "paths": report.load_paths(), "commits": []}

    def test_every_recorded_event_has_a_step(self):
        events = self.inputs()["events"]
        for task in {item["task"] for item in events if item["task"]}:
            timeline(events, [], task)
        self.assertEqual({item["event"] for item in events} - set(DETAILS),
                         {"session", "gate"})

    def test_quality_equals_the_report_without_the_experiment(self):
        inputs = self.inputs()
        inputs["events"] = [event("task_start", 1, purpose="implementation", task_attempt=1, previous_attempt=None,
                                  reason=None, comparable=True)]
        alone = report.build(inputs)
        trial = "20261224T000000-1"
        mixed = {**inputs, "events": [*inputs["events"], {**inputs["events"][0], "cycle": trial, "purpose": "experiment"},
                                      {**event("review", 2, round=1, verdict="approved"), "cycle": trial}],
                 "records": [*inputs["records"], {**inputs["records"][1], "cycle": trial}]}
        found = quality(mixed)
        for name, group in found["groups"].items():
            for key, value in group.items():
                self.assertEqual(value, alone["groups"]["configuration"][name][key], (name, key))
        self.assertIsNone(found["tasks"]["T001"]["first_review_approved"])

    def test_totals_equal_the_report(self):
        document = report.build(self.inputs())
        rows = sessions(document)
        for role, group in document["groups"]["role"].items():
            self.assertEqual(sum(row["cost"] for row in rows if row["role"] == role), group["cost_usd"]["value"])


class TrialsTest(unittest.TestCase):
    def test_conditions_stay_in_order_and_missing_is_null(self):
        found = trials([{"task": "T001", "condition": "B", "cycle": CYCLE, "state": "finished"},
                        {"task": "T001", "condition": "A", "cycle": None, "state": "stopped"}],
                       [event("review", 1, verdict="changes_requested"), event("correction", 1),
                        event("review", 2, verdict="approved")],
                       [{"cycle": CYCLE, "cost": 1.0, "duration_seconds": None}])
        self.assertEqual([(t["condition"], t["first_review"], t["corrections"], t["cost"], t["duration_seconds"])
                          for t in found], [("B", "changes_requested", 1, 1.0, None), ("A", None, 0, None, None)])


class SourceTest(unittest.TestCase):
    def test_report_is_rebuilt_only_after_a_change_and_nothing_is_written(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory).resolve()
            subprocess.run(["git", "init", "-q", directory], check=True)
            (project / "docs").mkdir()
            backlog = project / "docs/TASKS.md"
            backlog.write_text("| T001 | TODO | — | x | y |\n")
            runs = project / ".git/flexus-runs"
            runs.mkdir()
            with mock.patch.object(report, "commits", return_value=[]), \
                    mock.patch.object(report, "collect", wraps=report.collect) as collect:
                source = Source(project)
                before = {path: path.stat().st_mtime_ns for path in project.rglob("*")}
                source.read()
                source.read()
                source.task("T001")
                self.assertEqual(collect.call_count, 1)
                self.assertEqual({path: path.stat().st_mtime_ns for path in project.rglob("*")}, before)
                backlog.write_text("| T001 | DONE | — | x | y com mais texto |\n")
                self.assertEqual(source.read()["tasks"], {"T001": "DONE"})
                self.assertEqual(collect.call_count, 2)


class ServerTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = Path(directory.name)
        subprocess.run(["git", "init", "-q", str(self.project)], check=True)
        subprocess.run(["git", "-C", str(self.project), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "-c", "commit.gpgsign=false", "commit", "-q", "--allow-empty", "-m", "inicio"], check=True)
        self.server = server(Source(self.project), 0)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def request(self, path, method="GET", **headers):
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=10)
        self.addCleanup(connection.close)
        connection.request(method, path, headers=headers)
        response = connection.getresponse()
        return response.status, response.read()

    def test_project_without_records(self):
        status, body = self.request("/api/data")
        self.assertEqual(status, 200, body)
        found = json.loads(body)
        self.assertEqual((found["sessions"], found["cycles"]), ([], []))
        self.assertFalse((self.project / ".git/flexus-runs").exists())
        self.assertEqual(json.loads(self.request("/api/tasks/T001")[1]), [])

    def test_only_local_reading(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        self.assertEqual(self.request("/")[0], 200)
        self.assertEqual(self.request("/api/data", Host="example.invalid")[0], 403)
        for path in ("/../flexus.yaml", "/api/tasks/T1", "/api/tasks/T001/x"):
            self.assertEqual(self.request(path)[0], 404, path)
        self.assertEqual(self.request("/api/data", "POST")[0], 501)


if __name__ == "__main__":
    unittest.main()
