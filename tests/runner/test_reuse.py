"""Decide when a PASS of a command gate is reused, with real Git repositories."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from runner.delivery.delivery import failed_note
from runner.gates import gates, reuse
from runner.records import telemetry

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
                 "status": status, "commit": commit or self.passed, "definition": reuse.definition(gate, RUNTIME)}]

    def decide(self, events, gate=None, runtime=RUNTIME, attempt=1):
        gate = gate or self.gate
        return reuse.last_pass(self.root, gate, reuse.definition(gate, runtime),
                               reuse.task_passes(events, "T001", attempt), *reuse.tracking_files("T001"))

    def recorded(self, directory, cycle, status, at, commit=None, environment="v1", runtime=RUNTIME):
        """Write one gate event of a cycle or promotion without a task, as the Runner records it."""
        event = dict.fromkeys((*telemetry.EVENT_COMMON, *telemetry.EVENT_KEYS["gate"]))
        event.update(version=telemetry.EVENT_VERSION, event="gate", at=at, cycle=cycle, gate="unit", status=status,
                     commit=commit or self.passed, definition=reuse.definition(self.gate, runtime, environment))
        path = self.root / ".git" / directory / f"{cycle}.{telemetry.CYCLE_EVENTS}"
        path.parent.mkdir(exist_ok=True)
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(event) + "\n")
        return path

    def initial(self, environment="v1", runtime=RUNTIME, current=()):
        """The decision at the start of a new cycle."""
        events = reuse.recorded_gates(self.root / ".git", current)
        if events is None:
            return None
        return reuse.last_pass(self.root, self.gate, reuse.definition(self.gate, runtime, environment), events,
                               reuse.PLANNING_FILES, reuse.PLANNING_DIRECTORIES)

    def before(self, wider=(), environment="v1"):
        """The decision before a session, from the recorded results and the wider list of the case."""
        return reuse.before_session(self.root, self.gate, reuse.definition(self.gate, RUNTIME, environment),
                                    reuse.recorded_gates(self.root / ".git", []), list(wider),
                                    reuse.PLANNING_FILES, reuse.PLANNING_DIRECTORIES)

    def test_a_pass_of_head_from_any_origin_is_reused_before_a_session(self):
        # T103 C1: another cycle or task and a promotion, with no wider list.
        for directory in (telemetry.DIRECTORY, reuse.PROMOTIONS):
            with self.subTest(directory=directory):
                path = self.recorded(directory, "20260101T000000-1", gates.PASS, "2026-01-01T00:00:00Z")
                self.assertEqual(self.before(), self.passed)
                path.unlink()

    def test_what_stops_a_reuse_before_a_session(self):
        # T103 C2 and C3
        self.recorded(telemetry.DIRECTORY, "20260101T000000-1", gates.PASS, "2026-01-01T00:00:00Z")
        older = reuse.recorded_gates(self.root / ".git", [])
        self.assertIsNone(self.before(environment="v2"))
        self.write("code.py", "x = 2\n")
        self.assertIsNone(self.before())
        self.git("checkout", "-q", "--", "code.py")
        for number, status in enumerate((gates.FAIL, gates.BLOCKED), 2):
            with self.subTest(status=status):
                path = self.recorded(reuse.PROMOTIONS, f"20260101T00000{number}-1", status,
                                     f"2026-01-01T00:00:0{number}Z")
                # A later refusal at HEAD prevails over the earlier PASS that the wider list still holds.
                self.assertIsNone(self.before(older))
                path.unlink()
        self.write("docs/ROADMAP.md", "x\n")
        self.commit()
        # Another commit: only the wider list of the case decides.
        self.assertIsNone(self.before())
        self.assertEqual(self.before(older), self.passed)

    def test_planning_documents_reuse_at_the_start_of_a_cycle(self):
        # T101 C1: every listed document, and nothing with a similar name.
        self.assertIsNone(self.initial())
        self.recorded(reuse.PROMOTIONS, "20260101T000000-1", gates.PASS, "2026-01-01T00:00:00Z")
        for path in (*sorted(reuse.PLANNING_FILES), "docs/specs/a/b.md", "docs/design/c.md"):
            self.write(path, "x\n")
        self.commit()
        self.assertEqual(self.initial(), self.passed)
        self.assertIsNone(self.initial(environment="v2"))
        self.assertIsNone(self.initial(runtime="b" * 40))
        for path in ("docs/specs.md", "docs/TASKS.md.bak", "docs/evidence/T001.md", "docs/handoffs/T001/x.json"):
            with self.subTest(path=path):
                self.git("reset", "-q", "--hard", self.passed)
                self.write(path, "x\n")
                self.commit()
                self.assertIsNone(self.initial())

    def test_a_planning_document_renamed_outside_the_list_runs_again(self):
        self.write("docs/ROADMAP.md", "roteiro\n")
        self.passed = self.commit()
        self.recorded("flexus-runs", "20260101T000000-1", gates.PASS, "2026-01-01T00:00:00Z")
        self.git("mv", "docs/ROADMAP.md", "docs/roteiro.md")
        self.commit()
        self.assertIsNone(self.initial())

    def test_the_last_result_of_any_record_decides(self):
        # T101 C1: a later FAIL or BLOCKED of another record hides the PASS, and the order in the file breaks a tie.
        self.recorded("flexus-runs", "20260102T000000-1", gates.PASS, "2026-01-02T00:00:00Z")
        self.recorded(reuse.PROMOTIONS, "20260101T000000-1", gates.FAIL, "2026-01-01T00:00:00Z")
        self.assertEqual(self.initial(), self.passed)
        self.recorded(reuse.PROMOTIONS, "20260103T000000-1", gates.NOT_APPLICABLE, "2026-01-03T00:00:00Z")
        self.assertEqual(self.initial(), self.passed)
        for status in (gates.FAIL, gates.BLOCKED):
            with self.subTest(status=status):
                path = self.recorded(reuse.PROMOTIONS, "20260104T000000-1", status, "2026-01-02T00:00:00Z")
                self.assertIsNone(self.initial())
                path.unlink()
        self.recorded("flexus-runs", "20260102T000000-1", gates.FAIL, "2026-01-02T00:00:00Z")
        self.assertIsNone(self.initial())

    def test_dirty_trees_and_other_histories_run_again_at_the_start(self):
        # T101 C4
        self.recorded("flexus-runs", "20260101T000000-1", gates.PASS, "2026-01-01T00:00:00Z")
        self.write("docs/ROADMAP.md", "x\n")
        self.assertIsNone(self.initial())
        self.commit()
        self.assertEqual(self.initial(), self.passed)
        self.git("checkout", "-qb", "other", self.passed)
        self.write("docs/PROGRESS.md", "y\n")
        other = self.commit()
        self.git("checkout", "-q", "main")
        self.recorded("flexus-runs", "20260102T000000-1", gates.PASS, "2026-01-02T00:00:00Z", commit=other)
        self.assertIsNone(self.initial())

    def test_an_unreadable_record_runs_everything_and_names_only_the_file(self):
        # T101 C4
        self.recorded("flexus-runs", "20260101T000000-1", gates.PASS, "2026-01-01T00:00:00Z")
        broken = self.root / ".git/flexus-runs" / f"20250101T000000-1.{telemetry.CYCLE_EVENTS}"
        broken.write_text("{quebrado}\n", encoding="utf-8")
        with contextlib.redirect_stderr(io.StringIO()) as errors:
            self.assertIsNone(self.initial())
        self.assertIn(broken.name, errors.getvalue())
        self.assertNotIn(str(self.root), errors.getvalue())

    def test_another_version_of_each_tool_changes_the_definition(self):
        # T101 C4
        tools = self.root / "tools"
        tools.mkdir()

        def fake(name, version):
            (tools / name).write_text(f"#!/bin/sh\necho {version}\n", encoding="utf-8")
            (tools / name).chmod(0o700)

        fake("git", "git 1")
        fake("node", "v1")
        with mock.patch.dict(os.environ, {"PATH": str(tools)}):
            first = reuse.environment()
            self.assertEqual(reuse.environment(), first)
            with mock.patch.object(sys, "version", "outra"):
                self.assertNotEqual(reuse.environment(), first)
            for name in ("git", "node"):
                with self.subTest(name=name):
                    fake(name, "outra")
                    self.assertNotEqual(reuse.environment(), first)
                    fake(name, "git 1" if name == "git" else "v1")
            (tools / "node").unlink()
            absent = reuse.environment()
            self.assertNotEqual(absent, first)
            self.assertEqual(reuse.environment(), absent)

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
            results = gates.execute(context, "task", gates.Catalog((verifier, self.gate)), reuse=lambda: lambda gate: self.passed)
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
