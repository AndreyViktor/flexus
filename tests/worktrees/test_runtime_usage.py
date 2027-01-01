"""Paid overage, cost authorizations and partial usage of a session."""
import json
import os
import signal
import subprocess
import time
import unittest

from runner.context.context import HEADER
from runner.records import telemetry

from worktree_case import HANG_SECONDS, ROLES, USAGE, WorktreeCase


class UsageTests(WorktreeCase):
    """Paid overage, cost authorizations and partial usage of a session."""

    def test_overage_stop_is_resumed_only_with_a_new_authorization(self):
        self.init()
        (self.root / "overage").write_text("T001 technical_planner")
        self.cli(self.runtime, "run", "--harness", "claude-code", "--tasks", "T001", code=1)
        (self.root / "overage").unlink()
        self.assertTrue(self.execution()["cycle"]["overage"])
        before = self.footprint()
        self.assertIn("--allow-overage", self.cli(self.runtime, "run", "--resume", code=1))
        self.assertEqual(self.footprint(), before)
        self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--resume", "--allow-overage"))
        # The planner was accepted before the stop.
        self.assertEqual([record["role"] for record in self.prompts()], ROLES)
        self.assertTrue(self.execution()["cycle"]["authorizations"]["overage"])

    def test_resume_takes_cost_and_capture_authorizations_only_from_the_command(self):
        self.init()
        (self.root / "break-gate").touch()
        self.cli(self.runtime, "run", "--harness", "claude-code", "--tasks", "T001", "--recoveries", "0", code=1)
        (self.root / "break-gate").unlink()
        # A session can write the record, so it cannot be what authorizes paid usage or capture.
        document = self.execution()
        document["cycle"]["authorizations"].update(logs=True, overage=True)
        self.keep(document)
        (self.root / "overage").write_text("T001 developer")
        self.assertIn("--allow-overage", self.cli(self.runtime, "run", "--resume", code=1))
        self.assertEqual([record["role"] for record in self.prompts()], ROLES[:3] + ["developer"])
        runs = self.dev / ".git/flexus-runs"
        self.assertEqual(list(runs.glob("*.log")), [])
        self.assertEqual(self.execution()["cycle"]["authorizations"], {"recoveries": 0, "logs": False, "overage": False})
        (self.root / "overage").unlink()
        self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--resume", "--allow-overage", "--logs"))
        self.assertEqual(len(list(runs.glob("*.log"))), 1)
        self.assertEqual(self.execution()["cycle"]["authorizations"], {"recoveries": 0, "logs": True, "overage": True})

    def test_killed_cycle_keeps_paid_overage_received_before_session_result(self):
        self.init()
        # Send the usage notice before init. The persisted session ID proves both events were read in order.
        started = "print(json.dumps(events[0]), flush=True)"
        self.change_agent(started,
                          'if (Path(os.environ["FLEXUS_WORKTREE_FIXTURE"]) / "early-overage").exists():\n'
                          '    print(json.dumps({"type": "rate_limit_event", "rate_limit_info": '
                          '{"status": "allowed", "isUsingOverage": True}}), flush=True)\n' + started)
        (self.root / "early-overage").touch()
        (self.root / "hold").touch()
        command = self.command(self.runtime, "run", "--harness", "claude-code", "--tasks", "T001")
        with subprocess.Popen(command, cwd=self.root, env=self.env, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, start_new_session=True) as running:
            try:
                path = self.dev / ".git/flexus-state/current.json"
                self.until(lambda: path.exists() and self.execution()["task"]["session"],
                           "a sessão simulada não chegou ao evento de inicialização")
            finally:
                self.kill_held_cycle(running, path)
        (self.root / "hold").unlink()
        (self.root / "early-overage").unlink()
        document = self.execution()
        self.assertEqual((document["state"], document["task"]["stage"]), ("running", "technical_planner"))
        self.assertTrue(document["cycle"].get("overage"))
        before = self.footprint()
        self.assertIn("--allow-overage", self.cli(self.runtime, "run", "--resume", code=1))
        self.assertEqual(self.footprint(), before)
        self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--resume", "--allow-overage"))
        self.assertTrue(self.execution()["cycle"]["authorizations"]["overage"])

    def test_a_real_cycle_takes_the_changes_that_no_test_notices_to_the_review(self):
        self.init()
        handoff = 'path = Path(re.search(r"^Handoff a gravar:'
        self.change_agent(handoff, 'if role == "developer":\n'
                          '    Path("product.py").write_text("def double(value):\\n    return value * 2\\n")\n'
                          + handoff)
        self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--harness", "claude-code", "--tasks", "T001"))
        *others, review = [record["prompt"] for record in self.prompts()]
        self.assertIn("\nMudanças que nenhum teste nota: testadas: 0 · notadas: 0 · não notadas: 0 · deixadas de fora: 1",
                      review)
        self.assertIn("\nSem teste ligado: product.py:2\n", review)
        self.assertFalse([prompt for prompt in others if "\nMudanças que nenhum teste nota:" in prompt])

    def emit_usage(self):
        """Make the simulated Claude Code report the usage of two responses, one of them from a subagent."""
        started = "print(json.dumps(events[0]), flush=True)"
        self.change_agent(started, started + "\nif (fixture / \"usage\").exists():\n"
                          "    for identity, parent, model, usage in USAGE:\n"
                          "        print(json.dumps({\"type\": \"assistant\", \"parent_tool_use_id\": parent, \"message\": {\n"
                          "            \"id\": identity, \"model\": model, \"usage\": usage, \"content\": []}}), flush=True)")
        self.change_agent("fixture = Path(", f"USAGE = {USAGE!r}\nfixture = Path(")
        (self.root / "usage").touch()

    def assert_partial_usage(self, record):
        self.assertEqual((record["role"], record["partial"], record["calls"], record["input_tokens"],
                          record["cached_input_tokens"], record["uncached_input_tokens"], record["cache_write_tokens"],
                          record["cache_read_tokens"], record["output_tokens"], record["max_context_tokens"]),
                         ("technical_planner", True, 2, 115, 4, 110, 1, 4, 9, 15))
        self.assertEqual(record["models"], {
            "claude-opus-5-5": {"uncached_input_tokens": 10, "cache_write_tokens": 1, "cache_read_tokens": 4,
                                "output_tokens": 2},
            "claude-haiku-5-5": {"uncached_input_tokens": 100, "cache_write_tokens": 0, "cache_read_tokens": 0,
                                 "output_tokens": 7}})

    def test_stopped_session_keeps_its_last_known_usage_as_partial(self):
        self.init()
        self.emit_usage()
        path = self.dev / ".git/flexus-state/current.json"
        runs = self.dev / ".git/flexus-runs"
        for target in ("runner", "harness"):
            with self.subTest(target=target):
                self.fresh()
                (self.root / "hold").touch()
                command = self.command(self.runtime, "run", "--harness", "claude-code", "--tasks", "T001")
                with subprocess.Popen(command, cwd=self.root, env=self.env, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL, start_new_session=True) as running:
                    try:
                        self.until(lambda: any(len(file.read_text().splitlines()) >= 2 for file in runs.glob("*.jsonl")),
                                   "o consumo parcial não foi gravado")
                        if target == "harness":
                            process = json.loads(path.read_text())["task"]["process"]
                            os.killpg(process["pid"], signal.SIGKILL)
                            running.wait(timeout=HANG_SECONDS)
                    finally:
                        self.kill_held_cycle(running, path)
                (self.root / "hold").unlink()
                file, = runs.glob("*.jsonl")
                record, = telemetry.load(file)
                self.assert_partial_usage(record)
                self.assertEqual(record["result"], None if target == "runner" else "failed")
                file.unlink()

    def test_quota_after_usage_keeps_the_incremental_sum_as_partial(self):
        self.init()
        self.emit_usage()
        (self.root / "quota").touch()
        self.cli(self.runtime, "run", "--harness", "claude-code", "--tasks", "T001", code=3)
        record, = telemetry.load(next((self.dev / ".git/flexus-runs").glob("*.jsonl")))
        self.assert_partial_usage(record)
        self.assertEqual((record["result"], record["cause"]), ("failed", "quota"))

    def test_paid_overage_opens_no_other_session_without_authorization(self):
        self.init()
        for case, options, code, sessions, stage in (
            ("T001 technical_planner", (), 1, 1, ("stopped", "permission", "T001", "tester")),
            ("T001 reviewer", (), 1, 4, ("stopped", "permission", "T002", "technical_planner")),
            ("T002 reviewer", (), 0, 8, ("finished", None, "T002", "done")),
            ("T001 technical_planner", ("--allow-overage",), 0, 8, ("finished", None, "T002", "done")),
        ):
            with self.subTest(case=case, options=options):
                (self.root / "prompts.jsonl").unlink(missing_ok=True)
                for path in (self.dev / ".git/flexus-runs").glob("*"):
                    path.unlink()
                (self.root / "overage").write_text(case)
                output = self.cli(self.runtime, "run", "--harness", "claude-code", "--tasks", "T001", "T002", *options,
                                  code=code)
                self.assertEqual("--allow-overage" in output, code == 1)
                self.assertEqual(len(self.prompts()), sessions)
                document = json.loads(self.state_files()["current.json"])
                self.assertEqual((document["state"], document["cause"], document["task"]["id"],
                                  document["task"]["stage"]), stage)
                self.assertEqual(document["cycle"]["authorizations"]["overage"], bool(options))
                records = self.session_records()
                self.assertEqual([f"{item['task']} {item['role']}" for item in records if item["overage"]], [case])
                self.assertEqual({item["cause"] for item in records}, {None})
                self.git(self.dev, "reset", "-q", "--hard", self.first)


class ContextBuilderTests(WorktreeCase):
    """The context package: its default, the origin of each choice, resumption and previous attempts."""

    def package_line(self, output):
        lines = [line for line in output.splitlines() if line.startswith("Pacote de contexto:")]
        self.assertEqual(len(lines), 1, output)
        return lines[0]

    def assert_package(self, expected):
        """Every session of the last run has the package when it is on, and none of them has it when it is off."""
        flags = [f"## {HEADER}" in record["prompt"] for record in self.prompts()]
        self.assertTrue(flags)
        self.assertEqual(flags, [expected] * len(flags))

    def task_starts(self):
        return [json.loads(line) for path in (self.dev / ".git/flexus-runs").glob("*.events.ndjson")
                for line in path.read_text(encoding="utf-8").splitlines() if '"task_start"' in line]

    def test_package_is_on_by_default_in_flexus_and_in_consumers(self):
        self.init()
        output = self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001")
        self.assert_package(True)
        self.assertIs(self.execution()["cycle"]["context_builder"], True)
        self.assertTrue(self.package_line(output).startswith("Pacote de contexto: ligado (padrão)"))
        (self.root / "prompts.jsonl").unlink()
        root = self.consumer()
        self.run_consumer(root, code=0)
        self.assert_package(True)
        self.assertIs(self.execution(root)["cycle"]["context_builder"], True)

    def test_flexus_yaml_and_the_command_choose_the_package(self):
        self.init()
        cases = (
            (None, (), True, "padrão"),
            (False, (), False, "flexus.yaml"),
            (True, (), True, "flexus.yaml"),
            (False, ("--context-builder",), True, "--context-builder"),
            (True, ("--no-context-builder",), False, "--no-context-builder"),
            (None, ("--no-context-builder",), False, "--no-context-builder"),
        )
        for setting, options, expected, origin in cases:
            with self.subTest(setting=setting, options=options):
                (self.root / "prompts.jsonl").unlink(missing_ok=True)
                files = {} if setting is None else {
                    "flexus.yaml": f'runtime: "{self.first}"\ncontext_builder: {str(setting).lower()}\n'}
                root = self.consumer(files=files)
                state = "ligado" if expected else "desligado"
                for extra in (("--dry-run",), ()):
                    line = self.package_line(self.run_consumer(root, *options, *extra, code=0))
                    self.assertTrue(line.startswith(f"Pacote de contexto: {state} ("), line)
                    self.assertIn(f"({origin})", line)
                self.assert_package(expected)
                self.assertIs(self.execution(root)["cycle"].get("context_builder", False), expected)

    def test_the_recorded_choice_holds_on_resumption_and_the_command_is_refused(self):
        # A local flexus.yaml is ignored by Git, so a change to it does not alter the commit of the cycle.
        self.write(".gitignore", "flexus.yaml\n")
        self.first = self.commit("configuração local ignorada")
        self.git(self.dev, "tag", "-f", "stable-1")
        self.init()
        (self.root / "break-gate").touch()
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001", "--no-context-builder",
                 "--recoveries", "0", code=1)
        (self.root / "break-gate").unlink()
        self.assertNotIn("context_builder", self.execution()["cycle"])
        self.write("flexus.yaml", "context_builder: true\n")
        for option in ("--context-builder", "--no-context-builder"):
            with self.subTest(option=option):
                self.assertIn(option, self.cli(self.runtime, "run", "--resume", option, code=1))
        (self.root / "prompts.jsonl").unlink(missing_ok=True)
        line = self.package_line(self.cli(self.runtime, "run", "--resume", code=0))
        self.assertTrue(line.startswith("Pacote de contexto: desligado (ciclo registrado)"), line)
        self.assert_package(False)
        # The inverse: a cycle stopped with the package keeps it although flexus.yaml says false.
        self.fresh()
        self.write("flexus.yaml", "context_builder: false\n")
        (self.root / "break-gate").touch()
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001", "--context-builder", "--recoveries", "0",
                 code=1)
        (self.root / "break-gate").unlink()
        (self.root / "prompts.jsonl").unlink(missing_ok=True)
        line = self.package_line(self.cli(self.runtime, "run", "--resume", code=0))
        self.assertTrue(line.startswith("Pacote de contexto: ligado (ciclo registrado)"), line)
        self.assert_package(True)

    def test_previous_attempts_need_context_builder_and_mark_the_task_not_comparable(self):
        self.init()
        self.assertIn("--context-builder", self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001",
                                                    "--previous-attempts", code=1))
        self.assertIn("--previous-attempts", self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001",
                                                      "--previous-attempts", "--no-context-builder", code=1))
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
        self.assertIn(False, [start["comparable"] for start in self.task_starts()])

    def test_previous_attempts_without_the_option_keep_the_task_comparable(self):
        self.init()
        self.git(self.dev, "update-ref", "refs/flexus/attempts/T001-1", self.first)
        (self.root / "break-gate").touch()
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001", "--recoveries", "0", code=1)
        (self.root / "break-gate").unlink()
        self.assertFalse(self.execution()["cycle"].get("previous_attempts"))
        self.assertFalse(any("consulta autorizada" in record["prompt"] for record in self.prompts()))
        starts = self.task_starts()
        self.assertTrue(starts)
        self.assertEqual({start["comparable"] for start in starts}, {True})


if __name__ == "__main__":
    unittest.main()
