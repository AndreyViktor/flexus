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

from providers.codex import CodexTranscript
from runner import report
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
            if isinstance(step, str):
                transcript.read(command(step))
            else:
                self.write(step)
        with contextlib.redirect_stdout(io.StringIO()), telemetry.Telemetry(self.metrics, prices=test_report.TABLE) as records:
            records.record(telemetry.Record("T900", "developer", 1, "codex", MODEL, None, transcript.measure(1.0),
                                            "accepted", session=1))
        [record] = telemetry.load(next(self.metrics.glob("*.jsonl")))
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


if __name__ == "__main__":
    unittest.main()
