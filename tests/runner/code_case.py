"""Repositório temporário com Git real e a CLI do gate, comum aos módulos que julgam o código da entrega."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runner.gates import code_limits

CATALOG = "quality-gates/project.json"
BACKLOG = "docs/TASKS.md"
GATE = {"id": "code-limits", "verifier": "code-limits", "stages": ["task"]}


class CodeCase(unittest.TestCase):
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
            cwd=ROOT, capture_output=True, text=True, timeout=120, check=False)

    def start(self, files):
        """Commit the state that the task starts from and compare with it."""
        for path, text in files.items():
            self.write(path, text)
        self.git("add", "-A")
        self.git("commit", "-qm", "chore: start", "--allow-empty")
        self.base = self.git("rev-parse", "HEAD")

    def judge(self, files, removed=()):
        """Code and output of the stage for a delivery on top of the start, which is restored afterwards."""
        for path in removed:
            (self.root / path).unlink()
        for path, text in files.items():
            self.write(path, text)
        self.git("add", "-A")
        self.git("commit", "-qm", "chore: delivery", "--allow-empty")
        result = self.run_stage()
        self.git("reset", "-q", "--hard", self.base)
        return result.returncode, result.stdout + result.stderr

    def notices(self, files, removed=()):
        """What a delivery on top of the start would tell the review. The start is restored afterwards."""
        for path in removed:
            (self.root / path).unlink()
        for path, text in files.items():
            self.write(path, text)
        found = code_limits.notices(self.root, self.base)
        self.git("add", "-A")
        self.git("reset", "-q", "--hard", self.base)
        return found

    def passes(self, files, removed=()):
        code, output = self.judge(files, removed)
        self.assertEqual(code, 0, output)
        return output

    def fails(self, files, *expected, removed=()):
        code, output = self.judge(files, removed)
        self.assertEqual(code, 1, output)
        for pattern in expected:
            self.assertRegex(output, pattern)
        return output
