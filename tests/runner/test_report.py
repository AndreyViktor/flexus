"""The baseline report gives the same bytes for the same records, in Markdown and JSON."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from runner import prices, report, telemetry

CHECKOUT = Path(__file__).resolve().parents[2]
# A session record without version, so the test needs no other fixture.
RECORD = {"task": "T900", "role": "developer", "attempt": 1, "harness": "codex", "model": "gpt-6.2-sol",
          "duration_seconds": 2.0, "input_tokens": 17, "cached_input_tokens": 4, "output_tokens": 2,
          "cost_usd": None, "denials": None, "result": "accepted"}


class ReportTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.root)], check=True)
        runs = self.root / ".git" / "flexus-runs"
        runs.mkdir()
        (runs / "c1.jsonl").write_text(json.dumps(RECORD) + "\n")

    def generate(self, *options):
        result = subprocess.run(
            [sys.executable, "-B", "-m", "runner.report", "--project-dir", str(self.root), *options],
            cwd=CHECKOUT, capture_output=True)
        self.assertEqual(result.returncode, 0)
        return result.stdout

    def test_the_same_records_give_the_same_bytes(self):
        for options in ((), ("--json",)):
            with self.subTest(options=options):
                self.assertEqual(self.generate(*options), self.generate(*options))

    def test_generation_uses_no_network_nor_home(self):
        def refuse(*arguments, **options):
            raise AssertionError("o relatório abriu um socket")
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, {"HOME": home}), \
                mock.patch("socket.socket", refuse):
            document = report.build(report.collect(self.root))
        self.assertEqual(document["sessions"][0]["task"], "T900")
        self.assertEqual(document["sessions"][0]["cycle"], "c1")




TABLE = prices.load_table()
PATHS = report.load_paths()


def record(task, role, session, cycle="c1", **values):
    base = {key: None for key in telemetry.KEYS}
    base.update(version=telemetry.VERSION, cycle=cycle, task=task, role=role, stage=session, session=session,
                attempt=1, harness="claude-code", model="m1", effort="low", duration_seconds=10.0,
                input_tokens=100, output_tokens=10, partial=False, result="accepted")
    base.update(values)
    return base


def event(name, at, task="T900", cycle="c1", **values):
    base = dict.fromkeys((*telemetry.EVENT_COMMON, *telemetry.EVENT_KEYS[name]))
    base.update(version=telemetry.EVENT_VERSION, event=name, at=at, cycle=cycle, task=task, **values)
    return base


def inputs(records, events=(), tasks=None, commits=()):
    return {"records": list(records), "events": list(events), "tasks": tasks or {}, "prices": TABLE,
            "paths": PATHS, "commits": list(commits)}


class BuildTests(unittest.TestCase):
    def test_order_of_records_and_events_does_not_change_the_document(self):
        records = [record("T900", "developer", 1), record("T900", "reviewer", 2, model="m2")]
        events = [event("task_start", "2026-01-01T00:00:00Z", task_attempt=1, purpose="implementation"),
                  event("task_end", "2026-01-01T00:01:00Z")]
        first = report.build(inputs(records, events))
        second = report.build(inputs(records[::-1], events[::-1]))
        self.assertEqual(json.dumps(first, sort_keys=True), json.dumps(second, sort_keys=True))
        self.assertEqual(report.markdown(first), report.markdown(second))

    def test_groups_count_records_and_missing_values(self):
        records = [record("T900", "developer", 1, cycle=None), record("T901", "tester", 1, input_tokens=None)]
        document = report.build(inputs(records))
        self.assertEqual(set(document["groups"]["role"]), {"developer", "tester"})
        self.assertEqual(document["groups"]["task_attempt"]["null"]["records"], 2)
        tokens = document["groups"]["model"]["m1"]["input_tokens"]
        self.assertEqual((tokens["value"], tokens["sessions"], tokens["of"]), (100, 1, 2))
        self.assertEqual(document["groups"]["model"]["m1"]["missing"]["input_tokens"], 1)

    def test_time_is_split_by_part_and_absent_without_events(self):
        records = [record("T900", "developer", 1, duration_seconds=20.0), record("T901", "developer", 1, cycle="c2")]
        events = [event("task_start", "2026-01-01T00:00:00Z", task_attempt=1),
                  event("gate", "2026-01-01T00:00:30Z", gate="runner", duration_seconds=5.0),
                  event("gate", "2026-01-01T00:00:40Z", gate="config", duration_seconds=3.0),
                  event("red", "2026-01-01T00:00:50Z", gate="runner", duration_seconds=2.0),
                  event("task_end", "2026-01-01T00:01:40Z")]
        rows = {row["task"]: row for row in report.build(inputs(records, events))["time"]}
        self.assertEqual((rows["T900"]["total"], rows["T900"]["sessions"], rows["T900"]["red"]), (100.0, 20.0, 2.0))
        self.assertEqual(rows["T900"]["gates"], {"config": 3.0, "runner": 5.0})
        self.assertEqual(rows["T900"]["runner"], 70.0)
        self.assertEqual(rows["T901"]["origin"], report.ABSENT)

    def test_quality_and_insufficient_sample(self):
        events = []
        for index in range(report.MINIMUM_TASKS):
            task = f"T9{index:02d}"
            events.append(event("review", f"2026-01-01T00:0{index}:00Z", task=task, round=1,
                                verdict="approved" if index else "changes_requested",
                                category={"regression": 1}, origin={"testing": 1}))
        events.append(event("task_start", "2026-01-01T00:00:00Z", task="T900", task_attempt=2, previous_attempt=1,
                            reason="quality"))
        events.append(event("task_start", "2026-01-01T00:09:00Z", task="T900", task_attempt=2, previous_attempt=1,
                            reason="quality"))
        records = [record(f"T9{index:02d}", "reviewer", 1) for index in range(report.MINIMUM_TASKS)]
        quality = report.build(inputs(records, events))["quality"]
        self.assertEqual(quality["first_review"]["percent"], 80.0)
        self.assertEqual(quality["restarts"], {"quality": 1})
        self.assertEqual(quality["findings"]["category"], {"regression": report.MINIMUM_TASKS})
        few = report.build(inputs(records[:1], events[:1]))["quality"]
        self.assertEqual(few["first_review"]["percent"], report.INSUFFICIENT)
        self.assertEqual(report.build(inputs(records[:1]))["quality"]["unclassified_reviews"], 1)

    def test_size_and_cost_per_thousand_lines(self):
        commits = [{"hash": "a" * 40, "subject": "feat(T900): x",
                    "files": [["15", "1", "runner/x.py"], ["5", "0", "tests/x.py"], ["50", "0", "docs/x.md"],
                              ["9", "0", "other/x"], ["-", "-", "img.png"]]},
                   {"hash": "b" * 40, "subject": "feat(T901): y", "files": [["19", "0", "runner/y.py"]]}]
        document = report.build(inputs([record("T900", "developer", 1), record("T901", "developer", 1)],
                                       commits=commits))
        size = document["tasks"]["T900"]["size"]
        self.assertEqual((size["product"]["added"], size["tests"]["added"], size["documentation"]["added"],
                          size["unclassified"]["added"], size["binary"]), (15, 5, 50, 9, 1))
        self.assertEqual(size["commits"], ["a" * 40])
        self.assertEqual(document["tasks"]["T900"]["per_thousand_lines"]["input_tokens"], 5000.0)
        self.assertEqual(document["tasks"]["T901"]["per_thousand_lines"], report.INSUFFICIENT)

    def test_path_table_classifies_and_refuses_unknown_category(self):
        expected = {"tests/x.py": "tests", "docs/x.md": "documentation", "methodology/x.md": "documentation",
                    "README.md": "documentation", "runner/x.py": "product", "schemas/x.json": "product",
                    "quality-gates/x.json": "product", "defaults/x.json": "product", "templates/x.md": "product",
                    "agents/x.md": "product", "other/x": report.UNCLASSIFIED}
        self.assertEqual({path: report.classify(path, PATHS) for path in expected}, expected)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "paths.json"
            path.write_text(json.dumps({"version": "x", "rules": [{"prefix": "a/", "category": "other"}]}))
            with self.assertRaises(ValueError):
                report.load_paths(path)

    def test_indicator_separates_states_and_reports_notices(self):
        records = [record(task, "developer", 1) for task in ("T900", "T901", "T902", "T903")]
        tasks = {"T900": ["DONE", None], "T901": ["DONE", "ACEITE_PENDENTE"], "T902": ["DONE", "ACEITO"],
                 "T903": ["TODO", None]}
        document = report.build(inputs(records, tasks=tasks))
        self.assertEqual({name: row["tasks"] for name, row in document["indicator"].items()},
                         {"DONE": ["T900"], "DONE + ACEITE_PENDENTE": ["T901"], "DONE + ACEITO": ["T902"]})
        for notice in report.NOTICES:
            self.assertIn(notice, report.markdown(document))
            self.assertIn(notice, document["notices"])


if __name__ == "__main__":
    unittest.main()
