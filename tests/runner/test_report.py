"""The baseline report gives the same bytes for the same records, in Markdown and JSON."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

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


if __name__ == "__main__":
    unittest.main()
