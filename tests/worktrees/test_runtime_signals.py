"""Signals of the controller, the shared lock and orphan sessions."""
from contextlib import suppress
import json
import os
import signal
import subprocess
import sys
import time
import unittest

from runner.state import process_identity

from worktree_case import CATALOG, GATE, WorktreeCase


def ignore_sigint():
    """Runs in the child before exec, as a launch in the background leaves SIGINT."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)


class SignalTests(WorktreeCase):
    """Signals of the controller, the shared lock and orphan sessions."""

    def wait_for_held_harness(self):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if (self.root / "prompts.jsonl").exists() and self.prompts():
                task = self.execution()["task"]
                if task.get("process"):
                    return task["process"], self.prompts()[-1]["worker"]
            time.sleep(0.02)
        self.fail("o harness simulado não foi registrado")

    def test_controller_signals_wait_for_harness(self):
        self.init()
        for kind in (signal.SIGINT, signal.SIGTERM):
            with self.subTest(signal=kind):
                self.fresh()
                (self.root / "hold").touch()
                with self.start_held_cycle() as controller:
                    try:
                        process, _ = self.wait_for_held_harness()
                        self.assertEqual(process_identity(process["pid"]), process["identity"])
                        controller.send_signal(kind)
                        self.assertEqual(controller.wait(timeout=12), 130)
                        self.assertIsNone(process_identity(process["pid"]))
                        document = self.execution()
                        self.assertEqual((document["state"], document["cause"]), ("interrupted", "interrupted"))
                        self.assertEqual(len(self.prompts()), 1)
                    finally:
                        if controller.poll() is None:
                            self.kill_held_cycle(controller, self.dev / ".git/flexus-state/current.json")

    def test_controller_signals_wait_for_harness_launched_as_subprocess(self):
        launcher = self.root / "codex"
        launcher.rename(self.root / "codex-child")
        launcher.write_text(f"#!{sys.executable}\n"
                            "import subprocess, sys\n"
                            "raise SystemExit(subprocess.call([sys.argv[0] + '-child', *sys.argv[1:]]))\n")
        launcher.chmod(0o700)
        self.change_agent("prompt = sys.stdin.read()", """import signal

def delayed_exit(*_):
    time.sleep(0.3)
    raise SystemExit(0)

signal.signal(signal.SIGTERM, delayed_exit)
prompt = sys.stdin.read()""")
        self.init()
        for kind in (signal.SIGINT, signal.SIGTERM):
            with self.subTest(signal=kind):
                self.fresh()
                (self.root / "hold").touch()
                with subprocess.Popen([sys.executable, "-c", "import time; time.sleep(25)"]) as unrelated:
                    try:
                        with self.start_held_cycle() as controller:
                            child = None
                            try:
                                launcher_process, _ = self.wait_for_held_harness()
                                child = self.prompts()[-1]["pid"]
                                self.assertNotEqual(launcher_process["pid"], child)
                                self.assertIsNotNone(process_identity(child))
                                controller.send_signal(kind)
                                self.assertEqual(controller.wait(timeout=12), 130)
                                self.assertIsNone(process_identity(launcher_process["pid"]))
                                self.assertIsNone(process_identity(child))
                                self.assertIsNone(unrelated.poll())
                                document = self.execution()
                                self.assertEqual((document["state"], document["cause"]),
                                                 ("interrupted", "interrupted"))
                                self.assertEqual(len(self.prompts()), 1)
                            finally:
                                if child is not None and process_identity(child) is not None:
                                    os.kill(child, signal.SIGKILL)
                                if controller.poll() is None:
                                    self.kill_held_cycle(controller, self.dev / ".git/flexus-state/current.json")
                    finally:
                        unrelated.kill()

    def test_promote_started_with_sigint_ignored_stops_on_sigint_without_activation(self):
        # C2: promote stops on SIGINT with code 130 even when it was started with SIGINT ignored.
        self.init()
        marker = self.root / "held-started"
        held = f"import os, time; open({str(marker)!r}, 'w').write(str(os.getpid())); time.sleep(30)"
        self.write(CATALOG, json.dumps([{"id": "stable", "python": ["-c", GATE]},
                                        {"id": "held", "python": ["-c", held]}]))
        self.commit("candidato com gate que dorme")
        process = subprocess.Popen(self.command(self.runtime, "promote"), cwd=self.root, env=self.env,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   start_new_session=True, preexec_fn=ignore_sigint)
        try:
            deadline = time.monotonic() + 20
            while not (marker.exists() and marker.read_text()) and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertTrue(marker.exists() and marker.read_text(), "o gate do candidato não iniciou")
            process.send_signal(signal.SIGINT)
            self.assertEqual(process.wait(10), 130)
            self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), self.first)
        finally:
            if process.poll() is None:
                with suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)
                process.wait()
            if marker.exists() and marker.read_text():
                with suppress(ProcessLookupError):
                    os.kill(int(marker.read_text()), signal.SIGKILL)

    def test_orphan_holds_the_lock_and_pid_reuse_allows_resumption(self):
        self.init()
        (self.root / "hold").touch()
        with self.start_held_cycle() as controller:
            try:
                process, worker = self.wait_for_held_harness()
                os.kill(worker, signal.SIGKILL)
                controller.wait(timeout=10)
                self.write("loose.txt", "parcial")
                before = self.footprint()
                self.assertIn("ocupado", self.cli(self.runtime, "run", "--resume", "--confirm-partial", code=1))
                self.assertEqual(self.footprint(), before)
                self.assertEqual(process_identity(process["pid"]), process["identity"])
            finally:
                self.kill_held_cycle(controller, self.dev / ".git/flexus-state/current.json")
        (self.root / "hold").unlink()
        deadline = time.monotonic() + 10
        while process_identity(process["pid"]) is not None and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertIsNone(process_identity(process["pid"]))

        with subprocess.Popen([sys.executable, "-c", "import time; time.sleep(25)"]) as unrelated:
            try:
                document = self.execution()
                document["task"]["process"]["pid"] = unrelated.pid
                self.keep(document)
                self.assertIn("loose.txt", self.cli(self.runtime, "run", "--resume", code=1))
                self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--resume", "--confirm-partial"))
                self.assertIsNone(unrelated.poll())
            finally:
                unrelated.kill()

    def test_run_holds_shared_lock_through_simulated_agent(self):
        self.init()
        (self.root / "hold").touch()
        with subprocess.Popen(self.command(self.runtime, "run", "--harness", "codex"), cwd=self.root, env=self.env,
                              text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as cycle:
            try:
                deadline = time.monotonic() + 10
                while not (self.root / "prompts.jsonl").exists() and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertTrue((self.root / "prompts.jsonl").exists())
                for checkout, command in ((self.runtime, "promote"),
                                          (self.runtime, "rollback"),
                                          (self.runtime, "run"),
                                          (self.dev, "init")):
                    args = ("stable-1",) if command == "rollback" else ()
                    self.assertIn("runtime está ocupado", self.cli(checkout, command, *args, code=1))
                self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), self.first)
            finally:
                (self.root / "resume").touch()
                output, _ = cycle.communicate(timeout=20)
        self.assertEqual(cycle.returncode, 0, output)
        self.assertIn("T001: DONE", output)
        self.assertIn(self.first, self.cli(self.runtime, "status"))

    def test_status_during_held_cycle_shows_running_task(self):
        self.init()
        (self.root / "hold").touch()
        with subprocess.Popen(self.command(self.runtime, "run", "--harness", "codex", "--tasks", "T001"),
                              cwd=self.root, env=self.env, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as cycle:
            try:
                self.wait_for_held_harness()
                self.assertIn("T001", self.cli(self.runtime, "status"))
            finally:
                (self.root / "resume").touch()
                output, _ = cycle.communicate(timeout=20)
        self.assertEqual(cycle.returncode, 0, output)
        self.assertIn("T001: DONE", output)

    def test_each_project_has_its_own_lock_which_stays_with_an_orphan_harness(self):
        self.init()
        root = self.consumer()
        self.hold_in(root)
        with self.held_consumer(root) as controller:
            self.assertIn(f"projeto {root}.", self.run_consumer(root))
            self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001"))
            process = self.execution(root)["task"]["process"]
            os.killpg(controller.pid, signal.SIGKILL)
            controller.wait(timeout=10)
            try:
                self.assertEqual(process_identity(process["pid"]), process["identity"])
                self.assertIn(f"projeto {root}.", self.run_consumer(root))
                self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T002")
            finally:
                os.killpg(process["pid"], signal.SIGKILL)

    def test_without_a_maximum_three_executions_open_their_sessions_together(self):
        """C2: with no maximum configured, nothing holds back an execution that has a slot to take."""
        self.init()
        roots = [self.consumer() for _ in range(3)]
        self.hold_in(*roots)
        with self.held_consumer(roots[0]) as one, self.held_consumer(roots[1]) as two, \
                self.held_consumer(roots[2]) as three:
            self.release_held(one, two, three)

    def test_removing_the_maximum_takes_its_field_out_of_the_file(self):
        """C2: an earlier version refuses a null maximum, so without one the field is absent."""
        self.init()
        self.cli(self.runtime, "limits", "--executions", "2")
        self.assertIn("sem máximo", self.cli(self.runtime, "limits", "--executions", "none"))
        document = json.loads((self.dev / ".git/flexus-limits/config.json").read_text())
        self.assertNotIn("executions", document)

    def test_executions_beyond_the_maximum_wait_or_are_refused(self):
        self.init()
        self.cli(self.runtime, "limits", "--executions", "2")
        first, second, third = (self.consumer() for _ in range(3))
        self.hold_in(first, second)
        with self.held_consumer(first) as one, self.held_consumer(second) as two:
            with self.background(third) as (waiter, log):
                self.until(lambda: "Aguardando vez" in log.read_text(), "a terceira não esperou")
                self.assertEqual(len(self.prompts()), 2)
                waiter.send_signal(signal.SIGINT)
                self.assertEqual(waiter.wait(timeout=12), 130)
            self.run_consumer(third, "--dry-run", code=0)
            self.assertIn("excedente: wait", self.cli(self.runtime, "limits"))
            self.cli(self.runtime, "limits", "--excess", "refuse")
            self.assertIn("no máximo de 2 execuções", self.run_consumer(third, code=1))
            saved = (self.dev / ".git/flexus-limits/config.json").read_bytes()
            self.cli(self.runtime, "limits", "--executions", "0", code=1)
            self.assertEqual((self.dev / ".git/flexus-limits/config.json").read_bytes(), saved)
            self.assertEqual(len(self.prompts()), 2)
            self.cli(self.runtime, "limits", "--excess", "wait")
            with self.background(third) as (waiter, log):
                self.until(lambda: "Aguardando vez" in log.read_text(), "a terceira não esperou")
                self.release_held(one, two)
                self.assertEqual(waiter.wait(timeout=30), 0, log.read_text())

    def test_an_abrupt_end_frees_the_slot_of_the_execution(self):
        self.init()
        self.cli(self.runtime, "limits", "--executions", "1")
        first, second, third = (self.consumer() for _ in range(3))
        self.hold_in(first)
        try:
            with self.held_consumer(first) as holder:
                with self.background(second) as (waiter, log):
                    self.until(lambda: "Aguardando vez" in log.read_text(), "a segunda não esperou")
                    os.killpg(waiter.pid, signal.SIGKILL)
                    waiter.wait()
                harness = self.execution(first)["task"]["process"]
                os.killpg(holder.pid, signal.SIGKILL)
                holder.wait()
                # The orphan session keeps the lock of its project, not the slot of the machine.
                self.assertEqual(process_identity(harness["pid"]), harness["identity"])
                self.run_consumer(third, code=0)
        finally:
            (self.root / "resume").touch()


if __name__ == "__main__":
    unittest.main()
