"""Roteiro de ciclos e promoções com a CLI, versões reais do runtime, sinais e agentes simulados."""
from contextlib import contextmanager
import fcntl
import json
import signal
import subprocess
import unittest

from tick_case import TickCase
from worktree_case import BACKLOG, CATALOG, GATE, ROLES


class RunbookTests(TickCase):
    """Os passos autorizados de uma vez, do primeiro ciclo ao fim."""

    def setUp(self):
        super().setUp()
        # T001 breaks the candidate runtime in this fixture, so the runbooks use the others.
        self.write(BACKLOG, "".join(f"| {task} | TODO | — | {task} | evidence |\n" for task in ("T002", "T003", "T004")))
        self.first = self.commit("backlog do roteiro")
        self.git(self.dev, "tag", "-f", "stable-1")

    def runbook(self, *args, code=0):
        return self.cli(self.runtime, "runbook", *args, code=code)

    def plan(self, *steps, harness="codex"):
        self.runbook("set", "--harness", harness, *steps)

    def record(self):
        return json.loads((self.dev / ".git/flexus-runbook/current.json").read_text())["authorized"]

    def outcome(self):
        record = self.record()
        return record["state"], record["reason"], [step["state"] for step in record["steps"]]

    def sessions(self, task):
        return sum(f"Tarefa: {task}\n" in record["prompt"] for record in self.prompts())

    def active(self):
        return self.git(self.runtime, "rev-parse", "HEAD")

    def subscribe(self):
        sink = self.root / "avisos.ndjson"
        policy = self.user / ".config/flexus/notifications.json"
        policy.parent.mkdir(parents=True)
        policy.write_text(json.dumps({"version": "0.1.0", "command": ["/bin/sh", "-c", 'cat >> "$0"', str(sink)],
                                      "events": ["stop", "human", "end"]}), encoding="utf-8")
        return lambda: [notice["event"] for notice in map(json.loads, sink.read_text().splitlines()
                                                          if sink.exists() else [])
                        if notice["reason"] == "runbook"]

    def git_files(self):
        return {str(path): path.read_bytes() for path in (self.dev / ".git").rglob("*") if path.is_file()}

    @contextmanager
    def held(self, *args):
        """Run an authorization up to its held session and never leave it behind."""
        (self.root / "hold").touch()
        log = self.root / "roteiro.log"
        with log.open("a") as output, subprocess.Popen(
                self.command(self.runtime, "runbook", *(args or ("authorize",))), cwd=self.root, env=self.env,
                stdout=output, stderr=subprocess.STDOUT, start_new_session=True) as controller:
            try:
                def opened():
                    self.assertIsNone(controller.poll(), log.read_text())
                    return (self.root / "prompts.jsonl").exists() and self.execution()["task"].get("process")

                self.until(opened, "a sessão não foi aberta")
                yield controller, log
            finally:
                if controller.poll() is None:
                    self.kill_held_cycle(controller, self.dev / ".git/flexus-state/current.json")

    def release(self, controller, code, log):
        (self.root / "resume").touch()
        (self.root / "hold").unlink()
        self.ended(controller, code, log)
        (self.root / "resume").unlink()

    def test_show_writes_nothing_and_only_the_authorized_list_runs(self):
        self.init()
        received = self.subscribe()
        self.plan("cycle:T002")
        before = self.git_files()
        self.assertIn("ciclo T002", self.runbook("show"))
        self.assertEqual(self.git_files(), before)
        self.assertFalse((self.root / "prompts.jsonl").exists())
        with self.held() as (controller, log):
            self.plan("cycle:T003")
            self.release(controller, 0, log)
        self.assertEqual((self.outcome(), self.sessions("T003")), (("finished", None, ["done"]), 0))
        self.runbook("authorize")
        self.assertEqual(self.sessions("T003"), len(ROLES))
        self.assertEqual(received(), ["end", "end"])
        # Once it has ended, a run by itself works again.
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T004")

    def test_the_step_after_a_promotion_runs_on_the_new_version(self):
        self.init()
        module = "runner/machine/runbook_run.py"
        path = self.dev / module
        self.write(module, path.read_text().replace(": concluído.", ": concluído. (candidata)"))
        self.commit("candidata")
        self.plan("cycle:T002", "promote", "cycle:T003")
        output = self.runbook("authorize")
        self.assertIn("Passo 3: concluído. (candidata)", output)
        self.assertNotIn("Passo 1: concluído. (candidata)", output)
        promoted = self.active()
        self.assertNotEqual(promoted, self.first)
        self.assertEqual(self.execution()["cycle"]["runtime"], promoted)
        self.assertEqual(self.outcome(), ("finished", None, ["done"] * 3))

    def test_tick_continues_after_the_executor_dies_between_steps(self):
        module = "runner/machine/runbook_command.py"
        marker = self.root / "die"
        self.write(module, (self.dev / module).read_text() + (
            "\n\n_real_replace = _replace\n\n\ndef _replace(worktrees, project):\n"
            f"    if Path({str(marker)!r}).exists():\n        Path({str(marker)!r}).unlink()\n"
            "        os.kill(os.getpid(), signal.SIGKILL)\n    _real_replace(worktrees, project)\n"))
        self.first = self.commit("executor que morre")
        self.git(self.dev, "tag", "-f", "stable-1")
        self.init()
        for following in ("cycle:T003", "promote"):
            with self.subTest(following=following):
                self.fresh()
                self.git(self.dev, "update-ref", "-d", "refs/flexus/completed/T002")
                (self.dev / ".git/flexus-runbook/current.json").unlink(missing_ok=True)
                self.plan("cycle:T002", following)
                marker.touch()
                self.runbook("authorize", code=-signal.SIGKILL)
                self.assertEqual(self.outcome()[2], ["done", "pending"])
                self.cli(self.runtime, "tick")
                self.assertEqual(self.outcome(), ("finished", None, ["done", "done"]))
                self.assertEqual(self.sessions("T002"), len(ROLES))
                self.assertEqual(self.sessions("T003"), len(ROLES) if following != "promote" else 0)
        self.assertEqual(self.active(), self.git(self.dev, "rev-parse", "HEAD"))

    def test_a_promotion_needs_the_state_of_the_last_cycle_and_the_release_gates(self):
        broken = self.root / "fail-release"
        self.write(CATALOG, json.dumps([
            {"id": "stable", "python": ["-c", GATE]},
            {"id": "release", "python": ["-c", f"from pathlib import Path; assert not Path({str(broken)!r}).exists()"]}]))
        self.first = self.commit("gate de release")
        self.git(self.dev, "tag", "-f", "stable-1")
        self.init()
        received = self.subscribe()
        self.plan("cycle:T002", "wait", "promote")
        self.runbook("authorize", code=2)
        delivered = self.git(self.dev, "rev-parse", "HEAD")

        def refused(reason):
            self.assertIn(reason, self.runbook("resume", code=1))
            self.assertEqual((self.active(), self.outcome()[0]), (self.first, "stopped"))

        (self.dev / "sujo.txt").write_text("x\n")
        refused("alterações locais")
        (self.dev / "sujo.txt").unlink()
        self.write("fora.txt", "x\n")
        self.commit("commit de fora")
        refused("não é o commit")
        self.git(self.dev, "reset", "-q", "--hard", delivered)
        broken.touch()
        refused("a promoção falhou")
        broken.unlink()
        self.runbook("resume")
        self.assertEqual((self.active(), self.outcome()[0]), (delivered, "finished"))
        records = "".join(path.read_text() for path in (self.dev / ".git/flexus-promotions").glob("*.events.ndjson"))
        self.assertIn('"release"', records)
        self.assertEqual(received(), ["human", "stop", "stop", "stop", "end"])
        # A repeated tick has nothing to do and sends nothing again.
        self.cli(self.runtime, "tick")
        self.assertEqual(len(received()), 5)

    def test_stop_close_and_resume_with_a_held_session(self):
        self.init()
        self.plan("cycle:T002", "cycle:T003")
        with self.held() as (controller, log):
            for extra in ((), ("--worktree",), ("--parallel", "2")):
                with self.subTest(extra=extra):
                    refused = self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T004", *extra, code=1)
                    self.assertIn("passo 1", refused)
            # A second authorization only records, as there is an executor.
            self.assertIn("Já há um executor", self.runbook("authorize"))
            self.assertIn("depois do passo atual", self.runbook("stop"))
            self.release(controller, 0, log)
        self.assertEqual(self.outcome(), ("stopped", "stop_requested", ["done", "pending"]))
        self.assertEqual(self.sessions("T003"), 0)
        (self.root / "prompts.jsonl").unlink()
        with self.held("resume") as (controller, log):
            self.runbook("close")
            self.assertEqual(self.execution()["state"], "running")
            self.release(controller, 0, log)
        self.assertEqual((self.outcome()[0], self.execution()["state"], self.sessions("T003")),
                         ("closed", "finished", len(ROLES)))

    def test_pause_cancel_and_a_failed_session_stop_the_step(self):
        self.init()
        for command, reason, resumed in ((("pause", "--now"), "paused", True),
                                         (("cancel", "--reason", "quality"), "cancelled", False)):
            with self.subTest(command=command):
                self.plan("cycle:T002" if resumed else "cycle:T003")
                with self.held() as (controller, log):
                    self.cli(self.runtime, *command)
                    self.ended(controller, 130, log)
                    (self.root / "hold").unlink()
                self.assertEqual(self.outcome(), ("stopped", reason, ["running"]))
                if resumed:
                    self.runbook("resume")
                    self.assertEqual(self.outcome()[0], "finished")
                (self.root / "prompts.jsonl").unlink()
        self.runbook("close")
        self.fresh()
        self.plan("cycle:T004")
        (self.root / "crash").write_text("T004 developer")
        self.runbook("authorize", code=1)
        (self.root / "crash").unlink()
        self.assertEqual(self.outcome(), ("stopped", "failed", ["running"]))
        # What the earlier roles delivered stays.
        self.assertTrue((self.dev / "tests/T004").is_file())
        self.runbook("resume")
        self.assertEqual(self.outcome()[0], "finished")

    def test_a_quota_wait_is_crossed_by_tick_to_the_end(self):
        self.simulate_clock()
        self.plan("cycle:T002", "cycle:T003", harness="claude-code")
        (self.root / "quota").write_text("T002 developer")
        self.runbook("authorize", code=3)
        (self.root / "quota").unlink()
        self.assertEqual(self.outcome(), ("open", None, ["running", "pending"]))
        self.assertIn("passo 1", self.cli(self.runtime, "run", "--harness", "claude-code", "--tasks", "T004", code=1))
        # A preview is not refused by the runbook. The backlog of the open cycle still refuses it, as before.
        self.assertNotIn("roteiro", self.cli(self.runtime, "run", "--harness", "claude-code", "--tasks", "T004",
                                             "--dry-run", code=1))
        self.assertIn("espera", self.cli(self.runtime, "tick", code=3))
        self.advance(minutes=62)
        self.cli(self.runtime, "tick")
        self.assertEqual(self.outcome(), ("finished", None, ["done", "done"]))
        # The resumption reopened only the role that waited.
        self.assertEqual((self.sessions("T002"), self.sessions("T003")), (len(ROLES) + 1, len(ROLES)))

    def test_a_busy_project_waits_for_tick_and_paid_usage_stops(self):
        self.init()
        self.plan("cycle:T002", "cycle:T003", harness="claude-code")
        with (self.dev / ".git/flexus-runtime.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.runbook("authorize")
        self.assertEqual(self.outcome(), ("open", None, ["pending", "pending"]))
        self.assertFalse((self.root / "prompts.jsonl").exists())
        (self.root / "overage").write_text("T002 developer")
        self.cli(self.runtime, "tick", code=1)
        self.assertEqual(self.outcome()[:2], ("stopped", "overage"))
        self.assertEqual(self.sessions("T003"), 0)


if __name__ == "__main__":
    unittest.main()
