"""Gates of the cycle, recoveries, raw output and the evidence they require."""
import json
from datetime import date, timedelta
import unittest

from runner import telemetry

from worktree_case import BACKLOG, CATALOG, GATE, ROLES, WorktreeCase


class CycleGateTests(WorktreeCase):
    """Gates of the cycle, recoveries, raw output and the evidence they require."""

    def test_failed_pinned_gate_stops_before_next_session(self):
        self.init()
        (self.root / "break-gate").touch()
        output = self.cli(self.runtime, "run", "--harness", "codex", "--max-tasks", "2", code=1)
        self.assertIn("Gate stable falhou", output)
        self.assertEqual([record["role"] for record in self.prompts()], ROLES[:3])
        self.assertIn("T002 | TODO", (self.dev / BACKLOG).read_text())
        self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), self.first)
        retry = self.cli(self.runtime, "run", "--harness", "codex", code=1)
        self.assertIn("IN_PROGRESS", retry)
        self.assertEqual(len(self.prompts()), 3)

    def test_recoverable_developer_gate_failure_uses_authorized_session(self):
        self.init()
        (self.root / "flaky-gate").touch()
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001", "--recoveries", "1")
        self.assertEqual([record["role"] for record in self.prompts()],
                         ["technical_planner", "tester", "developer", "developer", "reviewer"])
        self.assertIn("| T001 | DONE |", (self.dev / BACKLOG).read_text())

    def test_repeated_gate_failure_stops_with_recoveries_left(self):
        self.init()
        (self.root / "break-gate").touch()
        output = self.cli(self.runtime, "run", "--harness", "codex", "--max-tasks", "2", "--recoveries", "3", code=1)
        self.assertIn("sem progresso", output)
        self.assertIn("T001 · developer · sessões 2 · recuperações 1", output)
        self.assertEqual([record["role"] for record in self.prompts()], ROLES[:3] + ["developer"])
        self.assertIn("T001 | IN_PROGRESS", (self.dev / BACKLOG).read_text())
        self.assertIn("T002 | TODO", (self.dev / BACKLOG).read_text())
        self.assertEqual(self.git(self.dev, "status", "--porcelain"), "")

    def test_recoveries_outside_the_limit_are_refused_before_any_session(self):
        self.init()
        for value in ("-1", "4"):
            output = self.cli(self.runtime, "run", "--harness", "codex", "--recoveries", value, code=1)
            self.assertIn("--recoveries deve estar entre 0 e 3", output)
        self.assertFalse((self.root / "prompts.jsonl").exists())

    def test_raw_output_needs_a_request_and_secrets_are_always_masked(self):
        secret = self.env["FLEXUS_FAKE_TOKEN"] = "segredo-ficticio-123"
        speaking = "import os; print('SAIDA-DO-GATE', os.environ.get('FLEXUS_FAKE_TOKEN')); "
        self.gates("stable", speaking + GATE)
        self.first = self.commit("gate com saída")
        self.git(self.dev, "tag", "-f", "stable-1")
        self.init()
        (self.root / "speak").touch()
        (self.root / "flaky-gate").touch()
        records = self.dev / ".git/flexus-runs"
        markers = ("MENSAGEM-DO-AGENTE", "STDERR-DO-AGENTE", "SAIDA-DO-GATE")

        output = self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001", "--recoveries", "1")
        metrics, = records.glob("*.jsonl")
        for marker in (*markers, secret):
            self.assertNotIn(marker, output + metrics.read_text())
        self.assertEqual(len(metrics.read_text().splitlines()), 5)
        events, = records.glob("*.events.ndjson")
        self.assertLessEqual({"gate", "red", "recovery", "task_end", "cycle_end"},
                             {event["event"] for event in telemetry.load_events(events)})

        output = self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T002", "--logs")
        log, = records.glob("*.log")
        self.assertIn(str(log), output)
        for marker in markers:
            self.assertNotIn(marker, output)
            self.assertIn(f"{marker} [MASCARADO]", log.read_text())
        self.assertNotIn(secret, output + log.read_text())

        self.write(BACKLOG, (self.dev / BACKLOG).read_text() + "| T003 | TODO | — | third | evidence |\n")
        self.commit("nova tarefa")
        (self.root / "api-error").touch()
        output = self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T003", "--logs", code=1)
        self.assertIn("401 [MASCARADO]", output)
        self.assertIn("T003 · technical_planner · sessões 1", output)
        for path in records.iterdir():
            self.assertNotIn(secret, path.read_text())
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        for path in records.glob("*.events.ndjson"):
            for absent in ("SAIDA-DO-GATE", "ERRO-DA-API", "MASCARADO"):
                self.assertNotIn(absent, path.read_text())
            self.assertEqual(telemetry.load_events(path)[-1]["event"], "cycle_end")
        self.assertEqual(records.stat().st_mode & 0o777, 0o700)
        self.assertNotIn(secret, (self.root / "prompts.jsonl").read_text())
        for checkout in (self.dev, self.runtime):
            self.assertEqual(self.git(checkout, "status", "--porcelain", "--ignored"), "")

    def test_gate_events_record_the_waiver_and_the_diagnostic_mode(self):
        expires = (date.today() + timedelta(days=30)).isoformat()
        failing = ["-c", "raise SystemExit(5)"]
        self.write(CATALOG, json.dumps({"version": "0.1.0", "gates": [
            {"id": "stable", "python": ["-c", GATE]},
            {"id": "flaky", "python": failing, "exceptions": "allowed"},
            {"id": "advisory", "python": failing + ["# diagnóstico"], "mode": "diagnostic"}],
            "exceptions": [{"gate": "flaky", "reason": "fornecedor fora do ar", "expires": expires}]}))
        self.first = self.commit("gates com exceção e diagnóstico")
        self.git(self.dev, "tag", "-f", "stable-1")
        self.init()
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001")
        events, = (self.dev / ".git/flexus-runs").glob("*.events.ndjson")
        gate_events = [event for event in telemetry.load_events(events)
                       if event["event"] == "gate" and event["gate"] in ("flaky", "advisory")]
        self.assertTrue(gate_events)
        for event in gate_events:
            expected = ((True, expires, True) if event["gate"] == "flaky" else (False, None, False))
            self.assertEqual((event["excused"], event["waiver_expires"], event["required"]), expected)
        self.assertEqual({event["gate"] for event in gate_events}, {"flaky", "advisory"})

    def test_missing_evidence_stops_before_next_session(self):
        self.init()
        (self.root / "omit-evidence").touch()
        for _ in range(2):
            output = self.cli(self.runtime, "run", "--harness", "codex", "--max-tasks", "2", code=1)
            self.assertIn("Gate task-evidence não encontrou", output)
            self.assertIn("T001", output)
            self.assertNotIn("T001: DONE", output)
            self.assertEqual(len(self.prompts()), 4)

    def test_prompt_lists_only_required_task_gates(self):
        passing = {"python": ["-c", "pass"]}
        self.write(CATALOG, json.dumps({"version": "0.1.0", "gates": [
            {"id": "stable", "python": ["-c", GATE]}, {"id": "hint", "mode": "diagnostic", **passing},
            {"id": "package", "stages": ["release"], **passing}]}))
        self.first = self.commit("catálogo completo")
        self.git(self.dev, "tag", "-f", "stable-1")
        self.init()
        output = self.cli(self.runtime, "run", "--harness", "codex")
        self.assertIn("Gates obrigatórios do runtime: diff-check, task-evidence, stable\n", self.prompts()[0]["prompt"])
        self.assertIn("fora da etapa task", output)

    def test_context_builder_is_off_by_default_and_recorded_when_chosen(self):
        self.init()
        self.stop_at_gate()
        plain = self.prompts()
        self.assertNotIn("context_builder", self.execution()["cycle"])
        self.assertTrue(all("## Contexto inicial do Runner" not in record["prompt"] for record in plain))
        self.assertIn("--context-builder", self.cli(self.runtime, "run", "--resume", "--context-builder", code=1))
        self.cli(self.runtime, "cancel", "--reason", "scope")
        (self.root / "prompts.jsonl").unlink()
        self.git(self.dev, "reset", "-q", "--hard", self.first)
        (self.root / "break-gate").touch()
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001", "--context-builder", code=1)
        (self.root / "break-gate").unlink()
        self.assertIs(self.execution()["cycle"]["context_builder"], True)
        packaged = self.prompts()
        self.assertEqual([record["role"] for record in packaged], [record["role"] for record in plain])
        # The planner starts from the same commit in both cycles, so its prompt only gains the package at the end.
        self.assertTrue(packaged[0]["prompt"].startswith(plain[0]["prompt"] + "\n\n## Contexto inicial do Runner\n"))
        for record in packaged:
            self.assertIn("## Contexto inicial do Runner", record["prompt"])
            self.assertIn("· regra obrigatória", record["prompt"])
    def test_previous_attempts_need_context_builder_and_mark_the_task_not_comparable(self):
        self.init()
        self.assertIn("--context-builder", self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001",
                                                    "--previous-attempts", code=1))
        self.stop_at_gate()
        self.assertIn("--previous-attempts", self.cli(self.runtime, "run", "--resume", "--previous-attempts", code=1))
        self.cli(self.runtime, "cancel", "--reason", "scope")
        (self.root / "prompts.jsonl").unlink()
        self.git(self.dev, "reset", "-q", "--hard", self.first)
        # The ref that a stop with partial work keeps for the first attempt.
        self.git(self.dev, "update-ref", "refs/flexus/attempts/T001-1", self.first)
        (self.root / "break-gate").touch()
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001", "--context-builder",
                 "--previous-attempts", code=1)
        (self.root / "break-gate").unlink()
        self.assertIs(self.execution()["cycle"]["previous_attempts"], True)
        for record in self.prompts():
            self.assertIn("refs/flexus/attempts/T001-1: tentativa anterior, consulta autorizada", record["prompt"])
        starts = [json.loads(line) for path in (self.dev / ".git/flexus-runs").glob("*.events.ndjson")
                  for line in path.read_text(encoding="utf-8").splitlines() if '"task_start"' in line]
        self.assertIn(False, [start["comparable"] for start in starts])


if __name__ == "__main__":
    unittest.main()
