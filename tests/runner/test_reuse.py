"""Decide when a PASS of a command gate is reused, with real Git repositories."""
import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from runner import gates, telemetry
from runner.delivery import failed_note

RUNTIME = "a" * 40


class ReuseTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="flexus-reuse-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.git("init", "-qb", "main")
        for key, value in (("user.name", "Flexus Test"), ("user.email", "flexus@example.invalid"),
                           ("commit.gpgsign", "false"), ("maintenance.auto", "false")):
            self.git("config", key, value)
        self.write("code.py", "x = 1\n")
        self.passed = self.commit()
        self.gate = gates.Gate("unit", gates.PROJECT, (sys.executable, "-c", "pass"), timeout=60)

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True, check=True).stdout.strip()

    def write(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-qm", "chore: fixture")
        return self.git("rev-parse", "HEAD")

    def events(self, status=gates.PASS, commit=None, attempt=1, gate=None):
        gate = gate or self.gate
        return [{"event": "task_start", "cycle": "c1", "task": "T001", "task_attempt": attempt},
                {"event": "gate", "cycle": "c1", "task": "T001", "gate": gate.id, "gate_stage": "task",
                 "status": status, "commit": commit or self.passed, "definition": gates.definition(gate, RUNTIME)}]

    def decide(self, events, gate=None, runtime=RUNTIME, attempt=1):
        gate = gate or self.gate
        return gates.reusable(self.root, gate, gates.definition(gate, runtime),
                              gates.task_passes(events, "T001", attempt), "T001")

    def test_tracking_files_of_the_task_reuse(self):
        self.write("docs/handoffs/T001/4-reviewer.json", "{}\n")
        self.write("docs/history/progress/T001.md", "x\n")
        self.write("docs/evidence/T001.md", "x\n")
        self.write("docs/TASKS.md", "x\n")
        self.write("docs/FINDINGS.md", "x\n")
        self.commit()
        self.assertEqual(self.decide(self.events()), self.passed)

    def test_other_paths_run_again(self):
        for path in ("code.py", "docs/handoffs/T002/1-technical_planner.json", "docs/evidence/T002.md"):
            with self.subTest(path=path):
                # Each path alone on top of the PASS, so no earlier change decides the case.
                self.git("reset", "-q", "--hard", self.passed)
                self.write(path, f"{path}\n")
                self.commit()
                self.assertIsNone(self.decide(self.events()))

    def test_another_definition_runs_again(self):
        self.write("docs/PROGRESS.md", "x\n")
        self.commit()
        changed = (gates.Gate("unit", gates.PROJECT, (sys.executable, "-c", "pass"), timeout=61),
                   gates.Gate("unit", gates.PROJECT, (sys.executable, "-c", "1"), timeout=60))
        for gate in changed:
            with self.subTest(gate=gate):
                self.assertIsNone(self.decide(self.events(), gate=gate))
        self.assertIsNone(self.decide(self.events(), runtime="b" * 40))

    def test_failures_dirty_trees_and_unrelated_commits_run_again(self):
        self.write("docs/PROGRESS.md", "x\n")
        self.commit()
        for status in (gates.FAIL, gates.BLOCKED):
            with self.subTest(status=status):
                self.assertIsNone(self.decide(self.events(status)))
        self.assertIsNone(self.decide([]))
        self.assertIsNone(self.decide(self.events(), attempt=2))
        self.assertIsNone(self.decide(self.events(commit="0" * 40)))
        self.git("checkout", "-qb", "other")
        self.write("docs/PROGRESS.md", "y\n")
        other = self.commit()
        self.git("checkout", "-q", "main")
        self.assertIsNone(self.decide(self.events(commit=other)))
        self.write("docs/handoffs/T001/x.json", "{}\n")
        self.assertIsNone(self.decide(self.events()))

    def test_execute_only_reuses_command_gates(self):
        verifier = gates.Gate("diff-check", gates.METHODOLOGY, verifier="diff-check")
        context = gates.Context(self.root, "HEAD", frozenset())
        with contextlib.redirect_stdout(io.StringIO()):
            results = gates.execute(context, "task", gates.Catalog((verifier, self.gate)), reuse=lambda gate: self.passed)
        self.assertEqual([(result.reused_from, result.duration is None) for result in results],
                         [(None, False), (self.passed, True)])

    def test_failure_lists_only_the_failed_test_identifiers(self):
        output = "".join(f"FAIL: test_{index} (tests.Case) token=sk-abcdefghijklmnop\n" for index in range(25))
        output += "Traceback (most recent call last):\n  secret_line\nERROR: test_0 (tests.Case)\n"
        code = f"import sys; sys.stdout.write({output!r}); sys.exit(1)"
        gate = gates.Gate("unit", gates.PROJECT, (sys.executable, "-c", code), timeout=60)
        context = gates.Context(self.root, "HEAD", frozenset())
        with contextlib.redirect_stdout(io.StringIO()):
            results = gates.execute(context, "task", gates.Catalog((gate,)), capture=lambda *_: None)
            with self.assertRaises(gates.GateFailure) as raised:
                gates.conclude(results, "task")
        self.assertEqual(len(raised.exception.tests), 20)
        note = failed_note(raised.exception)
        self.assertIn("test_0 (tests.Case)", note)
        self.assertNotIn("sk-", note)
        self.assertNotIn("secret_line", note)
        self.assertEqual(failed_note(gates.GateFailure("x")), "nenhum identificado")

    def test_gate_events_0_3_0_remain_readable(self):
        event = {key: None for key in (*telemetry.EVENT_COMMON, *telemetry.EVENT_KEYS["gate"])}
        event.update(version="0.3.0", event="gate")
        del event["definition"], event["reused_from"]
        path = self.root / "old.events.ndjson"
        path.write_text(json.dumps(event) + "\n", encoding="utf-8")
        self.assertEqual(telemetry.load_events(path)[0]["version"], "0.3.0")
        path.write_text(json.dumps({**event, "version": telemetry.EVENT_VERSION}) + "\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            telemetry.load_events(path)


class InstructionTests(unittest.TestCase):
    def test_developer_runs_only_the_red_test_and_affected_modules(self):
        # C6: the Runner runs the whole catalog, so the developer prompt never asks the session to.
        text = (Path(__file__).resolve().parents[2] / "agents/developer.md").read_text(encoding="utf-8")
        self.assertIn("run the RED test and the test modules affected by the change", text)
        self.assertNotIn("runner.gates", text)


if __name__ == "__main__":
    unittest.main()
