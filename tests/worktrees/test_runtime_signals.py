"""Signals of the controller, the shared lock and orphan sessions."""
from contextlib import suppress
import json
import os
import signal
import subprocess
import sys
import time
import unittest

from runner.machine.state import process_identity

from worktree_case import BACKLOG, CATALOG, GATE, HANG_SECONDS, ORPHAN_SECONDS, WorktreeCase


def ignore_sigint():
    """Runs in the child before exec, as a launch in the background leaves SIGINT."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)


class SignalTests(WorktreeCase):
    """Signals of the controller, the shared lock and orphan sessions."""

    def wait_for_held_harness(self):
        self.until(lambda: (self.root / "prompts.jsonl").exists() and self.prompts()
                   and self.execution()["task"].get("process"), "o harness simulado não foi registrado")
        return self.execution()["task"]["process"], self.prompts()[-1]["worker"]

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
                        self.ended(controller, 130)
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
                with subprocess.Popen([sys.executable, "-c", f"import time; time.sleep({ORPHAN_SECONDS})"]) as unrelated:
                    try:
                        with self.start_held_cycle() as controller:
                            child = None
                            try:
                                launcher_process, _ = self.wait_for_held_harness()
                                child = self.prompts()[-1]["pid"]
                                self.assertNotEqual(launcher_process["pid"], child)
                                self.assertIsNotNone(process_identity(child))
                                controller.send_signal(kind)
                                self.ended(controller, 130)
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
        held = f"import os, time; open({str(marker)!r}, 'w').write(str(os.getpid())); time.sleep({ORPHAN_SECONDS})"
        self.write(CATALOG, json.dumps([{"id": "stable", "python": ["-c", GATE]},
                                        {"id": "held", "python": ["-c", held]}]))
        self.commit("candidato com gate que dorme")
        process = subprocess.Popen(self.command(self.runtime, "promote"), cwd=self.root, env=self.env,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   start_new_session=True, preexec_fn=ignore_sigint)
        try:
            self.until(lambda: marker.exists() and marker.read_text(), "o gate do candidato não iniciou")
            self.assertTrue(marker.exists() and marker.read_text(), "o gate do candidato não iniciou")
            process.send_signal(signal.SIGINT)
            self.ended(process, 130)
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
                controller.wait(timeout=HANG_SECONDS)
                self.write("loose.txt", "parcial")
                before = self.footprint()
                self.assertIn("ocupado", self.cli(self.runtime, "run", "--resume", "--confirm-partial", code=1))
                self.assertEqual(self.footprint(), before)
                self.assertEqual(process_identity(process["pid"]), process["identity"])
            finally:
                self.kill_held_cycle(controller, self.dev / ".git/flexus-state/current.json")
        (self.root / "hold").unlink()
        self.gone(process["pid"])
        self.assertIsNone(process_identity(process["pid"]))

        with subprocess.Popen([sys.executable, "-c", f"import time; time.sleep({ORPHAN_SECONDS})"]) as unrelated:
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
                              text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              start_new_session=True) as cycle:
            try:
                self.until((self.root / "prompts.jsonl").exists, "a sessão não foi aberta")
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
                try:
                    output, _ = cycle.communicate(timeout=HANG_SECONDS)
                finally:
                    if cycle.poll() is None:
                        self.kill_held_cycle(cycle, self.dev / ".git/flexus-state/current.json")
        self.assertEqual(cycle.returncode, 0, output)
        self.assertIn("T001: DONE", output)
        self.assertIn(self.first, self.cli(self.runtime, "status"))

    def test_status_during_held_cycle_shows_running_task(self):
        self.init()
        (self.root / "hold").touch()
        with subprocess.Popen(self.command(self.runtime, "run", "--harness", "codex", "--tasks", "T001"),
                              cwd=self.root, env=self.env, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True) as cycle:
            try:
                self.wait_for_held_harness()
                self.assertIn("T001", self.cli(self.runtime, "status"))
            finally:
                (self.root / "resume").touch()
                try:
                    output, _ = cycle.communicate(timeout=HANG_SECONDS)
                finally:
                    if cycle.poll() is None:
                        self.kill_held_cycle(cycle, self.dev / ".git/flexus-state/current.json")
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
            controller.wait(timeout=HANG_SECONDS)
            try:
                self.assertEqual(process_identity(process["pid"]), process["identity"])
                self.assertIn(f"projeto {root}.", self.run_consumer(root))
                self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T002")
            finally:
                os.killpg(process["pid"], signal.SIGKILL)
                self.gone(process["pid"])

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
                self.ended(waiter, 130)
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
                self.ended(waiter, 0, log)

    def test_an_abrupt_end_frees_the_slot_of_the_execution(self):
        self.init()
        self.cli(self.runtime, "limits", "--executions", "1")
        first, second, third = (self.consumer() for _ in range(3))
        self.hold_in(first)
        harness = None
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
            # The released session still writes and commits in its project, which the cleanup deletes.
            if harness:
                self.gone(harness["pid"])


class SharedGateTests(WorktreeCase):
    """Two executions of one consumer take turns at its gates, and the one that waits reuses the PASS of the first."""

    def start_execution(self, root, task):
        command = self.command(self.runtime, "run", "--project-dir", str(root), "--harness", "codex",
                               "--tasks", task, "--worktree")
        with (self.root / f"{task}.log").open("w") as log:
            return subprocess.Popen(command, cwd=self.root, env=self.env, stdout=log, stderr=subprocess.STDOUT,
                                    start_new_session=True)

    def waiting(self, root):
        # Counted in the text, so that a line still being written cannot fail the wait.
        return sum(path.read_text(encoding="utf-8").count('"event": "gates_waiting"')
                   for path in (root / ".git/flexus-runs").glob("*.events.ndjson"))

    def test_two_executions_of_one_consumer_run_its_initial_gate_once(self):
        # C1 e C5, com processos: a segunda execução espera a vez e reaproveita o PASS que a primeira grava.
        self.init()
        hold, rounds = self.root / "gate-hold", self.root / "rounds"
        hold.write_text("")
        code = (f"import time; from pathlib import Path; hold = Path({str(hold)!r}); "
                f"end = time.monotonic() + {ORPHAN_SECONDS}\n"
                f"with Path({str(rounds)!r}).open('a') as log: log.write('start\\n')\n"
                "while hold.exists() and time.monotonic() < end: time.sleep(0.05)\n")
        root = self.consumer(catalog=json.dumps([{"id": "stable", "python": ["-c", code]}]))
        backlog = "| T001 | TODO | — | one | evidence |\n| T003 | TODO | — | three | evidence |\n"
        (root / BACKLOG).write_text(backlog, encoding="utf-8")
        self.git(root, "commit", "-qam", "tarefas independentes")
        (self.root / "api-error").touch()
        first, second = self.start_execution(root, "T001"), None
        try:
            self.until(rounds.exists, "o gate da primeira execução não começou")
            second = self.start_execution(root, "T003")
            self.until(lambda: self.waiting(root) > 0, "a segunda execução não esperou a vez")
            hold.unlink()
            for process in (first, second):
                process.wait(timeout=HANG_SECONDS)
        finally:
            for process in (first, second):
                if process is not None and process.poll() is None:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
        self.assertEqual(len(rounds.read_text().splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
