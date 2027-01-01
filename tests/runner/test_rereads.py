"""A read is repeated only when one of its lines was already read in the same version of the file.

The tests go through the existing path: the transcript of a Codex session, the record written by Telemetry and the
document of report.build, in a temporary Git repository.
"""
import contextlib
import io
import subprocess
import tempfile
from pathlib import Path
import unittest

from panel import records as panel_records, session as detail
from providers.codex import CodexTranscript
from runner import experiment_report, report
from runner.records import telemetry
import test_report

MODEL = "gpt-6.2-sol"
# The reads of scripts/flexus-worktree.py in T115, in order, and the edit of the file before the last read.
T115 = [(458, 842), (1, 56), (110, 300), (350, 460), (56, 112), (300, 350), (842, 1025), (1500, 1636), (1470, 1500),
        (1358, 1385)]


def lines(count):
    return "".join(f"linha {number}\n" for number in range(1, count + 1))


def command(text):
    return {"type": "item.completed", "item": {"type": "command_execution", "command": text,
                                                "aggregated_output": "", "status": "completed"}}


class RereadTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.project = Path(temporary.name) / "projeto"
        self.metrics = Path(temporary.name) / "metricas"
        self.project.mkdir()
        self.metrics.mkdir()
        self.write(lines(1636))
        self.git("init", "-q")
        self.git("add", "a.md")
        self.git("commit", "-q", "-m", "inicial")

    def git(self, *arguments):
        subprocess.run(["git", "-c", "user.name=teste", "-c", "user.email=teste@example.invalid",
                        "-c", "commit.gpgsign=false", *arguments], cwd=self.project, check=True, capture_output=True)

    def write(self, text):
        (self.project / "a.md").write_text(text, encoding="utf-8")

    def repeated(self, steps):
        """The repeated reads that the report shows for one session. A string is a command, and a text rewrites a.md."""
        transcript = CodexTranscript(self.project, MODEL, lambda kind, text: None)
        transcript.read({"type": "thread.started", "thread_id": "sessao"})
        for step in steps:
            if step.startswith(("sed ", "cat ")):
                transcript.read(command(step))
            else:
                self.write(step)
        metrics = Path(tempfile.mkdtemp(dir=self.metrics))
        with contextlib.redirect_stdout(io.StringIO()), telemetry.Telemetry(metrics, prices=test_report.TABLE) as records:
            records.record(telemetry.Record("T900", "developer", 1, "codex", MODEL, None, transcript.measure(1.0),
                                            "accepted", session=1))
        [record] = telemetry.load(next(metrics.glob("*.jsonl")))
        [session] = report.build(test_report.inputs([record]))["sessions"]
        return session["repeated_reads"]

    def test_separate_parts_of_the_same_version_are_not_repeated(self):
        self.assertEqual(self.repeated(["sed -n 1,2p a.md", "sed -n 10,11p a.md"])["value"], 0)

    def test_t115_reads_count_the_five_that_share_a_line(self):
        steps = [f"sed -n {first},{last}p a.md" for first, last in T115]
        steps += [lines(1636).replace("linha 1\n", "mudou\n", 1), "sed -n 376,615p a.md"]
        self.assertEqual(self.repeated(steps)["value"], 5)

    def test_earlier_record_without_lines_is_not_measured(self):
        earlier = test_report.versioned("0.7.0", 1, reads={"a.md": ["x", "x"]})
        [session] = report.build(test_report.inputs([earlier]))["sessions"]
        self.assertEqual(session["repeated_reads"], {"value": None, "origin": report.ABSENT})

    def test_overlapping_and_equal_parts_are_repeated_only_in_the_same_version(self):
        for steps, expected in ((["sed -n 1,5p a.md", "sed -n 5,9p a.md"], 1), (["cat a.md", "cat a.md"], 1),
                                (["sed -n 1,2p a.md", lines(3), "sed -n 1,2p a.md"], 0)):
            with self.subTest(steps=steps):
                self.assertEqual(self.repeated(steps)["value"], expected)

    def test_report_experiment_and_panel_give_the_same_count(self):
        blob, other = "1" * 40, "2" * 40

        def session(number, cycle, blobs, shown):
            return record(number, reads={"a.py": blobs}, read_lines={"a.py": shown}, cycle=cycle)

        # A read without lines in the second session, and a second cycle with the same task and session numbers.
        raw = [session(1, "c1", [blob, blob, other], [[[1, 5]], [[5, 6]], [[1, 5]]]),
               session(2, "c1", [blob, blob], [[[2, 2]], None]),
               session(1, "c2", [blob], [[[1, 5]]])]
        events = [{"event": "task_start", "at": "2026-12-01T00:00:00Z", "cycle": cycle, "task": "T001",
                   "task_attempt": 1, "previous_attempt": None, "purpose": "experiment"} for cycle in ("c1", "c2")]
        events = [{**item, "session": None} for item in events]
        found = inputs(raw, events)
        document = report.build(found)
        self.assertEqual([item["repeated_reads"]["value"] for item in document["sessions"]], [1, 1, 0])
        self.assertEqual([item["unmeasured_reads"]["value"] for item in document["sessions"]], [0, 1, 0])
        rows = panel_records.sessions(document, found["records"], found["prices"])
        shown = [sum(item["repeated"] or 0 for item in detail.detail(one, row, {"session": {}}, self.project)["files"])
                 for one, row in zip(raw, rows)]
        self.assertEqual(shown, [1, 1, 0])
        execution = {"cycle": "c1", "task": "T001", "condition": "A", "repetition": 1, "started_at": "x",
                     "state": "finished"}
        row = experiment_report.metrics(execution, found)
        self.assertEqual(row["repeated_reads"], 2)
        self.assertEqual(experiment_report._condition([row])["repeated_reads"], 2)
        self.assertIsNone(experiment_report._condition([row, {**row, "repeated_reads": None}])["repeated_reads"])


def record(number, **extra):
    tokens = dict.fromkeys(("input_tokens", "output_tokens"), 1)
    return {**dict.fromkeys(telemetry.KEYS), "task": "T001", "role": "developer", "session": number,
            "harness": "codex", "model": MODEL, "duration_seconds": 1.0, "result": "accepted",
            "started_at": f"2026-12-01T00:0{number}:00Z", **tokens, **extra}


def inputs(records, events):
    return {**test_report.inputs(records), "events": events}


if __name__ == "__main__":
    unittest.main()
