"""Complexity and size limits of the code a task changes: real Git and Ruff, through the gate CLI."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CATALOG = "quality-gates/project.json"
BACKLOG = "docs/TASKS.md"
GATE = {"id": "code-limits", "verifier": "code-limits", "stages": ["task"]}


def function(complexity):
    """A function whose McCabe complexity is `complexity`: one `if` adds one branch to the base path."""
    branches = "".join(f"    if value == {number}:\n        return {number}\n" for number in range(complexity - 1))
    return f"def measured(value):\n{branches}    return 0\n"


class CodeLimitsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="flexus-limits-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve() / "project"
        self.root.mkdir()
        self.git("init", "-qb", "main")
        for key, value in (("user.name", "Flexus Test"), ("user.email", "flexus@example.invalid"),
                           ("commit.gpgsign", "false"), ("maintenance.auto", "false")):
            self.git("config", key, value)
        self.write(BACKLOG, "| T001 | TODO | — | first | evidence |\n")
        self.write(CATALOG, json.dumps({"version": "0.1.0", "gates": [GATE]}))
        self.git("add", ".")
        self.git("commit", "-qm", "chore: fixture")
        self.base = self.git("rev-parse", "HEAD")

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True, check=True).stdout.strip()

    def write(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def commit(self, path, text):
        self.write(path, text)
        self.git("add", ".")
        self.git("commit", "-qm", "chore: fixture")

    def run_stage(self):
        return subprocess.run(
            [sys.executable, "-B", "-m", "runner.gates", "--project-dir", str(self.root), "--stage", "task",
             "--base", self.base, "--catalog", CATALOG],
            cwd=ROOT, capture_output=True, text=True, timeout=120)

    def test_new_function_passes_at_ten_and_fails_at_eleven(self):
        self.commit("src/limits.py", function(10))
        result = self.run_stage()
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        self.assertRegex(output, r"(?m)^PASS +code-limits")
        self.commit("src/limits.py", function(11))
        result = self.run_stage()
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, output)
        self.assertRegex(output, r"(?m)^FAIL +code-limits · .*src/limits\.py.*measured.*11.*10")


if __name__ == "__main__":
    unittest.main()
