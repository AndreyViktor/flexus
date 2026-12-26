"""Gates of the cycle, recoveries, raw output and the evidence they require."""
import json
from datetime import date, timedelta
import os
import re
import signal
import subprocess
import time
import unittest

from panel.source import Source
from runner import telemetry
from runner.status import open_round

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

    def test_planning_document_commit_reuses_the_promoted_pass(self):
        # T101 C1 and C3: a commit that only changes a planning document reuses the PASS of the promoted commit.
        self.init()
        self.write("docs/ROADMAP.md", "roteiro\n")
        self.commit("docs(T101): planejar")

        output = self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001")

        before = output.split("] T001", 1)[0]
        self.assertEqual(re.findall(r"PASS reaproveitado de ([0-9a-f]{12})", before), [self.first[:12]])

    def timed_consumers(self, count):
        """Consumers whose gate records its rounds and holds those of the projects listed in gate-hold."""
        self.rounds, hold = self.root / "rounds", self.root / "gate-hold"
        hold.write_text("")
        code = (f"import os, time; from pathlib import Path; hold = Path({str(hold)!r}); "
                f"log = Path({str(self.rounds)!r}); log.open('a').write(f'start {{os.getcwd()}}\\n'); "
                "[time.sleep(0.05) for _ in range(600) if os.getcwd() in hold.read_text().splitlines()]; "
                f"log.open('a').write(f'end {{os.getcwd()}}\\n'); {GATE}")
        self.init()
        return [self.consumer(catalog=json.dumps([{"id": "stable", "python": ["-c", code]}])) for _ in range(count)]

    def started(self):
        return self.rounds.read_text().splitlines() if self.rounds.exists() else []

    def waits(self, root):
        return [event for path in (root / ".git/flexus-runs").glob("*.events.ndjson")
                for event in telemetry.load_events(path) if event["event"] == "gate_wait"]

    def test_rounds_of_gates_of_different_executions_take_turns(self):
        first, second = self.timed_consumers(2)
        (self.root / "gate-hold").write_text(str(first))
        with self.background(first) as (holder, _):
            self.until(lambda: f"start {first}" in self.started(), "o gate do primeiro não começou")
            with self.background(second) as (waiter, log):
                self.until(lambda: "Aguardando vez" in log.read_text(), "o segundo não esperou a vez")
                self.assertNotIn(f"start {second}", self.started())
                time.sleep(1)
                (self.root / "gate-hold").write_text("")
                self.assertEqual((holder.wait(timeout=30), waiter.wait(timeout=30)), (0, 0), log.read_text())
        lines = self.started()
        for start, end in zip(lines[::2], lines[1::2]):
            self.assertEqual(start.replace("start", "end", 1), end, lines)
        waited = self.waits(second)[0]
        self.assertGreaterEqual(waited["duration_seconds"], 1)
        events, = (second / ".git/flexus-runs").glob("*.events.ndjson")
        first_gate = next(event for event in telemetry.load_events(events)
                          if event["event"] == "gate" and event["gate"] == "stable")
        self.assertLess(first_gate["duration_seconds"], waited["duration_seconds"])

    def test_a_higher_limit_runs_rounds_together_and_a_lone_execution_records_no_wait(self):
        first, second = self.timed_consumers(2)
        self.cli(self.runtime, "limits", "--gates", "2")
        (self.root / "gate-hold").write_text(f"{first}\n{second}")
        with self.background(first) as (one, _), self.background(second) as (two, _):
            self.until(lambda: {f"start {first}", f"start {second}"} <= set(self.started()),
                       "as rodadas não se cruzaram")
            self.assertFalse([line for line in self.started() if line.startswith("end")])
            (self.root / "gate-hold").write_text("")
            self.assertEqual((one.wait(timeout=30), two.wait(timeout=30)), (0, 0))
        self.assertEqual(self.waits(first) + self.waits(second), [])

    def test_an_abrupt_end_frees_the_turn_of_gates(self):
        first, second, third = self.timed_consumers(3)
        hold = self.root / "gate-hold"
        hold.write_text(str(first))
        try:
            with self.background(first) as (holder, _):
                self.until(lambda: f"start {first}" in self.started(), "o gate do primeiro não começou")
                with self.background(second) as (waiter, log):
                    self.until(lambda: "Aguardando vez" in log.read_text(), "o segundo não esperou a vez")
                    os.killpg(waiter.pid, signal.SIGKILL)
                    waiter.wait()
                # The process of the gate has its own session and outlives the Runner that held the turn.
                os.killpg(holder.pid, signal.SIGKILL)
                holder.wait()
                self.assertNotIn(f"end {first}", self.started())
                self.run_consumer(third, code=0)
                self.assertNotIn(f"end {first}", self.started())
        finally:
            hold.write_text("")

    def test_an_open_round_is_recorded_while_its_gate_is_held(self):
        # C1: the opening of the round is in the cycle file while its gate is still held after the planner.
        self.init()
        hold, started = self.root / "gate-hold", self.root / "gate-started"
        hold.write_text("")
        code = (f"import time; from pathlib import Path; hold = Path({str(hold)!r}); "
                f"handoff = Path('docs/handoffs/T001/1-technical_planner.json'); "
                f"handoff.exists() and Path({str(started)!r}).touch()\n"
                "while hold.exists() and handoff.exists(): time.sleep(0.05)\n" + GATE)
        consumer = self.consumer(catalog=json.dumps([{"id": "stable", "python": ["-c", code]}]))
        with self.background(consumer) as (controller, log):
            self.until(started.exists, "o gate não começou")
            commit = self.git(consumer, "rev-parse", "HEAD")
            records = [json.loads(line) for path in (consumer / ".git/flexus-runs").glob("*.events.ndjson")
                       for line in path.read_text(encoding="utf-8").splitlines()]
            opened = [(record["gate_stage"], record["commit"], record["gates"])
                      for record in records if record["event"] == "gates_open"]
            if not opened:
                self.fail("a abertura da rodada não foi gravada enquanto o gate estava preso")
            # The round of the initial commit also recorded its opening, flushed when the task opened.
            self.assertEqual(opened[-1], ("task", commit, ["stable"]))
            # The first round held after the planner is the confirmation of RED.
            self.assertEqual((records[-1]["event"], records[-1]["red"]), ("gates_open", True))
            hold.unlink()
            self.assertEqual(controller.wait(timeout=30), 0, log.read_text())


    def rounds_of(self, root):
        return [event for path in (root / ".git/flexus-runs").glob("*.events.ndjson")
                for event in telemetry.load_events(path)]

    def panel_cycles(self, root):
        source = Source(root)
        source.refresh()
        return source.status()["cycles"]

    def held_consumer_gates(self, extra=""):
        """A consumer with a quick gate and the one of RED held while the developer handoff exists and the hold remains."""
        self.init()
        self.hold = self.root / "gate-hold"
        self.hold.write_text("")
        code = (f"import time; from pathlib import Path; hold = Path({str(self.hold)!r}); "
                "developed = any(Path('docs/handoffs/T001').glob('*-developer.json'))\n"
                "while hold.exists() and developed: time.sleep(0.05)\n" + extra + GATE)
        return self.consumer(catalog=json.dumps([{"id": "stable", "python": ["-c", code]},
                                                  {"id": "quick", "python": ["-c", "pass"]}]))

    def test_status_and_panel_show_what_is_missing_in_a_held_round(self):
        # T072 C2 and C3
        consumer = self.held_consumer_gates()

        def held():
            found = open_round(self.rounds_of(consumer))
            return found and not found["red"] and found["pending"] == ["stable"]

        with self.background(consumer) as (controller, log):
            self.until(held, "o gate rápido não terminou com o outro preso", 40)
            events = self.rounds_of(consumer)
            opening = max(i for i, event in enumerate(events) if event["event"] == "gates_open")
            self.assertEqual({event["event"] for event in events[opening + 1:]}, {"gate_provisional"})
            line = "faltam: stable · provisórios: diff-check PASS · task-evidence PASS · quick PASS"
            self.assertIn(line, self.cli(self.runtime, "status", "--project-dir", str(consumer)))
            follow = self.root / "follow.log"
            with follow.open("w") as output, subprocess.Popen(
                    self.command(self.runtime, "status", "--follow", "--project-dir", str(consumer)), cwd=self.root,
                    env=self.env, stdout=output, stderr=subprocess.STDOUT) as watcher:
                try:
                    self.until(lambda: line in follow.read_text(), "o acompanhamento não mostrou a rodada")
                finally:
                    watcher.kill()
            status = json.loads(self.cli(self.runtime, "status", "--json", "--project-dir", str(consumer)))
            shown, = self.panel_cycles(consumer)
            for found in (status["execution"]["round"], shown["round"]):
                self.assertEqual((found["pending"], found["opened_at"]), (["stable"], events[opening]["at"]))
            self.hold.unlink()
            self.assertEqual(controller.wait(timeout=30), 0, log.read_text())
        self.assertNotIn("faltam:", self.cli(self.runtime, "status", "--project-dir", str(consumer)))

    def test_a_round_that_changes_the_project_leaves_no_result(self):
        # T072 C2
        consumer = self.held_consumer_gates(
            "developed and Path('docs/TASKS.md').open('a').write('x')\n")
        self.hold.unlink()
        self.run_consumer(consumer)
        events = self.rounds_of(consumer)
        opening = max(i for i, event in enumerate(events) if event["event"] == "gates_open")
        after = [event["event"] for event in events[opening + 1:]]
        self.assertEqual(after.count("gate_provisional"), 4, after)
        self.assertNotIn("gate", after)
        self.assertNotIn("faltam:", self.cli(self.runtime, "status", "--project-dir", str(consumer)))
        shown, = self.panel_cycles(consumer)
        self.assertIsNone(shown["round"])

if __name__ == "__main__":
    unittest.main()
