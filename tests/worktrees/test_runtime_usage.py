"""Paid overage, cost authorizations and partial usage of a session."""
import json
import os
import signal
import subprocess
import time
import unittest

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


if __name__ == "__main__":
    unittest.main()
