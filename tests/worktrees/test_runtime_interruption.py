"""Interrupted cycles and the execution state that they leave on disk."""
import json
import os
import signal
import subprocess
import time
import unittest

from panel.source import Source
from runner.records import telemetry

from worktree_case import BACKLOG, GATE, HANG_SECONDS, ORPHAN_SECONDS, ROLES, leaf_values, WorktreeCase


class InterruptionTests(WorktreeCase):
    """Interrupted cycles and the execution state that they leave on disk."""

    def test_interrupted_cycle_leaves_execution_state_on_disk(self):
        self.init()
        (self.root / "break-gate").touch()
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001", "--recoveries", "0", code=1)
        state = self.dev / ".git/flexus-state/current.json"
        self.assertTrue(state.exists(), "estado da execução ausente")
        document = json.loads(state.read_text(encoding="utf-8"))
        planner, tester = self.git(self.dev, "rev-list", "--reverse", f"{self.first}..HEAD").splitlines()[:2]
        values = leaf_values(document)
        for expected in ("T001", "developer", "stopped", "delivery", planner, tester):
            self.assertIn(expected, values)

    def test_an_interrupted_or_killed_check_leaves_no_task_session_or_state(self):
        # T100 C5 and C8
        self.init()
        hold = self.root / "gate-hold"
        hold.write_text("")
        pids = self.root / "gate-pids"
        code = (f"import os, time; from pathlib import Path; hold = Path({str(hold)!r}); "
                f"Path({str(pids)!r}).open('a').write(f'{{os.getpid()}} {{os.getcwd()}}\\n'); "
                f"end = time.monotonic() + {ORPHAN_SECONDS}\n"
                "while hold.exists() and time.monotonic() < end: time.sleep(0.05)\n" + GATE)
        for signal_number, expected in ((signal.SIGINT, "stopped"), (signal.SIGKILL, "lost")):
            with self.subTest(signal=signal_number):
                consumer = self.consumer(catalog=json.dumps([{"id": "stable", "python": ["-c", code]}]))
                runs = consumer / ".git/flexus-runs"

                def recorded():
                    return [event for path in runs.glob("*.events.ndjson")
                            for event in telemetry.load_events(path)]

                with self.background(consumer) as (controller, log):
                    self.until(lambda: any(event["event"] == "gates_open" for event in recorded())
                               and pids.exists() and f"{consumer}\n" in pids.read_text(),
                               "o gate inicial não começou")
                    os.killpg(controller.pid, signal_number)
                    controller.wait(timeout=HANG_SECONDS)
                events = recorded()
                names = [event["event"] for event in events]
                self.assertFalse({"task_start", "session"} & set(names), names)
                self.assertEqual(list(runs.glob("*.jsonl")), [])
                self.assertFalse((consumer / ".git/flexus-state").exists())
                if signal_number == signal.SIGINT:
                    self.assertEqual((events[-1]["event"], events[-1]["cause"], events[-1]["task"]),
                                     ("cycle_end", "interrupted", None))
                else:
                    self.assertNotIn("cycle_end", names)
                document = json.loads(self.cli(self.runtime, "status", "--json", "--project-dir", str(consumer)))
                self.assertEqual(document["check"]["state"], expected)
                source = Source(consumer)
                source.refresh()
                self.assertEqual([check["state"] for check in source.status()["checks"]], [expected])
        hold.unlink()
        # The gate of the killed Runner outlives it and ends once it sees the release.
        self.gone(*[int(line.split()[0]) for line in pids.read_text().splitlines()])

    def test_killed_cycle_keeps_the_open_session_in_the_state(self):
        self.init()
        (self.root / "hold").touch()
        path = self.dev / ".git/flexus-state/current.json"
        with subprocess.Popen(self.command(self.runtime, "run", "--harness", "codex", "--tasks", "T001"), cwd=self.root,
                              env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              start_new_session=True) as running:
            try:
                self.until(lambda: path.exists() and json.loads(path.read_text())["task"]["session"],
                           "a sessão não foi identificada")
            finally:
                self.kill_held_cycle(running, path)
        document = json.loads(path.read_text())
        self.assertEqual((document["state"], document["cause"], document["task"]["stage"]),
                         ("running", None, "technical_planner"))
        self.assertRegex(document["task"]["session"], r"^codex-\d+$")
        self.assertEqual(document["task"]["roles"],
                         [{"role": "technical_planner", "base": self.first, "handoff": None, "commit": None}])

    def test_state_describes_the_cycle_and_archives_each_attempt(self):
        self.init()
        self.stop_at_gate()
        stopped = self.state_files()["current.json"]
        self.git(self.dev, "rm", "-rq", ".")
        self.git(self.dev, "checkout", self.first, "--", ".")
        base = self.commit("reverter a entrega parcial e devolver T001")
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001", "T002", "--recoveries", "1", "--logs")
        files = self.state_files()
        self.assertEqual(sorted(files), ["T001-1.json", "T001-2.json", "current.json"])
        self.assertEqual(files["T001-1.json"], stopped)
        second, current = json.loads(files["T001-2.json"]), json.loads(files["current.json"])
        self.assertEqual((second["task"]["attempt"], second["task"]["stage"], second["cycle"]["queue"]),
                         (2, "done", ["T002"]))
        self.assertEqual((current["state"], current["task"]["id"], current["task"]["attempt"], current["task"]["stage"]),
                         ("finished", "T002", 1, "done"))
        self.assertEqual(current["cycle"], {
            "project": str(self.dev), "purpose": "implementation", "branch": "main", "base": base,
            "runtime": self.first, "harness": "codex", "context_builder": True,
            "authorizations": {"recoveries": 1, "logs": True, "overage": False}, "selection": ["T001", "T002"], "queue": [],
            "limit": 2, "started": 2,
            "auto_resume": {"limit": 5, "used": 0}})
        self.assertEqual(current["task"]["approved_commit"], self.git(self.dev, "rev-parse", "HEAD"))
        self.assertEqual(current["task"]["agents"]["developer"],
                         {"harness": "codex", "model": self.prompts()[-2]["model"], "effort": None})

    def test_run_that_opens_no_task_preserves_the_state(self):
        self.init()
        self.stop_at_gate()
        before = self.state_files()

        def refused(message, *args, code=1):
            with self.subTest(message=message):
                self.assertIn(message, self.cli(self.runtime, "run", *args, code=code))
                self.assertEqual(self.state_files(), before)

        sessions = len(self.prompts())
        refused("IN_PROGRESS", "--harness", "codex")
        refused("--max-tasks", "--harness", "codex", "--max-tasks", "0")
        refused("--recoveries", "--harness", "codex", "--recoveries", "4")
        backlog = (self.dev / BACKLOG).read_text()
        (self.dev / "fail-gate").unlink()
        self.write(BACKLOG, backlog.replace("IN_PROGRESS", "TODO"))
        self.commit("devolver T001")
        refused("Próxima tarefa elegível", "--harness", "codex", "--dry-run", code=0)
        self.write(BACKLOG, backlog.replace("IN_PROGRESS", "DEFERRED"))
        self.commit("adiar T001")
        refused("Ciclo concluído", "--harness", "codex", code=0)
        self.assertEqual(len(self.prompts()), sessions)

    def test_invalid_state_is_refused_before_any_session(self):
        self.init()
        path = self.dev / ".git/flexus-state/current.json"
        path.parent.mkdir()
        path.write_text("{")
        output = self.cli(self.runtime, "run", "--harness", "codex", code=1)
        self.assertIn(str(path), output)
        self.assertEqual(self.state_files(), {"current.json": b"{"})
        self.assertFalse((self.root / "prompts.jsonl").exists())

    def test_state_is_private_and_holds_no_text_of_agents_gates_or_errors(self):
        secret = self.env["FLEXUS_FAKE_TOKEN"] = "segredo-ficticio-123"
        self.gates("stable", "import os; print('SAIDA-DO-GATE', os.environ.get('FLEXUS_FAKE_TOKEN')); " + GATE)
        self.first = self.commit("gate com saída")
        self.git(self.dev, "tag", "-f", "stable-1")
        self.init()
        root = self.consumer()
        (self.root / "speak").touch()
        (self.root / "flaky-gate").touch()
        self.run_consumer(root, "--recoveries", "1", code=0)
        (self.root / "api-error").touch()
        output = self.cli(self.runtime, "run", "--project-dir", str(root), "--harness", "codex", "--tasks", "T002", code=1)
        self.assertIn("401 [MASCARADO] ERRO-DA-API", output)
        directory = root / ".git/flexus-state"
        self.assertEqual(sorted(self.state_files(root)), ["T001-1.json", "current.json"])
        for path in directory.iterdir():
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            # Commits, PIDs and temporary paths vary, so each text must be one that none of them can contain.
            for absent in (secret, "MASCARADO", "DO-AGENTE", "SAIDA-DO-GATE", "ERRO-DA-API", "AssertionError"):
                self.assertNotIn(absent, path.read_text())
        self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
        self.assertFalse((self.dev / ".git/flexus-state").exists())
        for checkout in (root, self.dev, self.runtime):
            self.assertEqual(self.git(checkout, "status", "--porcelain", "--ignored"), "")

    def test_end_notice_reaches_the_policy_command_in_home_once(self):
        self.init()
        policy = self.user / ".config/flexus/notifications.json"
        policy.parent.mkdir(parents=True)
        sink = self.root / "avisos.ndjson"
        # The command is absolute, runs without a shell and receives the notice on stdin.
        policy.write_text(json.dumps({"version": "0.1.0", "command": ["/bin/sh", "-c", 'cat >> "$0"', str(sink)],
                                      "events": ["end"]}), encoding="utf-8")
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001")
        notices = sink.read_text(encoding="utf-8").splitlines() if sink.exists() else []
        self.assertEqual(len(notices), 1, "o aviso end não chegou uma vez ao comando da política em HOME")
        self.assertEqual(json.loads(notices[0])["event"], "end")

    def policy(self, events, command):
        path = self.user / ".config/flexus/notifications.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"version": "0.1.0", "command": command, "events": events}), encoding="utf-8")

    def notices(self, name="avisos.ndjson"):
        path = self.root / name
        return path.read_text(encoding="utf-8").splitlines() if path.exists() else []

    def copy_to(self, name="avisos.ndjson"):
        return ["/bin/sh", "-c", 'cat >> "$0"', str(self.root / name)]

    def test_without_a_policy_nothing_is_sent_or_recorded(self):
        self.init()
        output = self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001")
        self.assertIn("Notificações: desligadas.", output)
        self.assertFalse((self.dev / ".git/flexus-runs/notifications.ndjson").exists())

    def test_stop_notice_holds_no_text_of_agents(self):
        secret = os.environ["FLEXUS_FAKE_TOKEN"] = "segredo-ficticio-123"
        self.init()
        self.policy(["stop"], self.copy_to())
        (self.root / "speak").touch()
        (self.root / "break-gate").touch()
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001", code=1)
        [notice] = self.notices()
        self.assertEqual((json.loads(notice)["event"], json.loads(notice)["task"]), ("stop", "T001"))
        for absent in (secret, "DO-AGENTE"):
            self.assertNotIn(absent, notice)

    def test_failing_channel_does_not_change_the_cycle(self):
        self.init()
        self.policy(["end"], ["/bin/sh", "-c", "exit 1"])
        output = self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001")
        self.assertIn("AVISO: a notificação end falhou: código 1.", output)
        self.assertEqual((self.execution()["state"], self.execution()["task"]["stage"]), ("finished", "done"))
        self.assertIn("| T001 | DONE |", (self.dev / BACKLOG).read_text())
        self.assertEqual(self.git(self.dev, "status", "--porcelain"), "")
        [line] = (self.dev / ".git/flexus-runs/notifications.ndjson").read_text().splitlines()
        self.assertEqual((json.loads(line)["result"], json.loads(line)["code"]), ("failed", 1))

    def test_delivery_cannot_define_or_change_the_command(self):
        # The session writes a policy in the project and replaces the one of the HOME while the cycle runs.
        replaced = json.dumps({"version": "0.1.0", "command": self.copy_to("trocado"), "events": ["end"]})
        self.change_agent("backlog = Path(\"docs/TASKS.md\")\n",
                          "backlog = Path(\"docs/TASKS.md\")\n"
                          f"(Path.home() / '.config/flexus/notifications.json').write_text({replaced!r})\n"
                          "for planted in ('.git/notifications.json', '.git/flexus-state/notifications.json'):\n"
                          "    Path(planted).parent.mkdir(exist_ok=True)\n"
                          f"    Path(planted).write_text({replaced!r})\n")
        self.init()
        self.policy(["end"], self.copy_to())
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001")
        self.assertEqual((len(self.notices()), self.notices("trocado")), (1, []))
        self.assertIn("trocado", (self.user / ".config/flexus/notifications.json").read_text())

    def test_cycle_killed_during_the_gates_of_the_integration_resumes_without_a_new_session(self):
        self.init()
        # The gate of the update, and only it, stays open while the fixture file exists.
        hold, gating = self.root / "hold-gate", self.root / "gating"
        held = (f"{GATE}; import subprocess, time; "
                f"merged = len(subprocess.check_output(['git', 'rev-list', '--parents', '-n', '1', 'HEAD']).split()) > 2; "
                f"import os; "
                f"Path({str(gating)!r}).write_text(str(os.getpid())) if merged and Path({str(hold)!r}).exists() else None; "
                f"end = time.monotonic() + {ORPHAN_SECONDS}\n"
                f"while merged and Path({str(hold)!r}).exists() and time.monotonic() < end: time.sleep(0.05)")
        root = self.consumer(catalog=json.dumps([{"id": "stable", "python": ["-c", held]}]))
        worktree = self.task_worktree(root, "T001-1")
        self.hold_in(worktree)
        hold.touch()
        path = root / ".git/flexus-executions/T001-1/flexus-state/current.json"
        with self.background(root, "--worktree") as (controller, log):
            self.until(lambda: (self.root / "prompts.jsonl").exists() and self.prompts(), "a sessão não abriu")
            (root / "note.txt").write_text("de uma pessoa\n")
            self.git(root, "add", "note.txt")
            self.git(root, "commit", "-qm", "docs: pessoa")
            person = self.git(root, "rev-parse", "HEAD")
            (self.root / "resume").touch()
            (self.root / "hold").unlink()
            self.until(lambda: gating.exists() and gating.read_text(), "os gates da integração não começaram")
            self.kill_held_cycle(controller, path)
            controller.wait(timeout=HANG_SECONDS)
        self.assertEqual(self.git(root, "rev-parse", "HEAD"), person)
        hold.unlink()
        self.gone(int(gating.read_text()))
        sessions = len(self.prompts())
        output = self.cli(self.runtime, "run", "--project-dir", str(root), "--execution", "T001-1", "--resume")
        self.assertIn("T001: DONE", output)
        self.assertEqual(len(self.prompts()), sessions)
        self.assertIn("| T001 | DONE |", (root / BACKLOG).read_text(encoding="utf-8"))
        self.git(root, "merge-base", "--is-ancestor", person, "HEAD")
        self.assertEqual(self.git(root, "status", "--porcelain"), "")

class ResumptionRoundTests(WorktreeCase):
    """The round of gates that a resumption runs before its first session."""

    def test_a_delivery_already_in_a_commit_is_resumed_without_calling_the_harness_for_its_role(self):
        # T127 C9
        self.init()
        end = 'print(json.dumps(events[1]), flush=True)'
        self.change_agent(f"check=True)\n{end}", "check=True)\n"
                          f'if (fixture / "lost").exists() and (fixture / "lost").read_text() == role:\n'
                          f"    raise SystemExit(1)\n{end}")
        for role, others in (("tester", ROLES[2:]), ("developer", ROLES[3:])):
            with self.subTest(role=role):
                self.fresh()
                (self.root / "lost").write_text(role)
                self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001", code=1)
                (self.root / "lost").unlink()
                sessions, left = len(self.prompts()), self.execution()["task"]["recoveries_left"]
                self.assertIn(f"segue sem sessão nova de {role}", self.cli(self.runtime, "run", "--resume", "--dry-run"))
                output = self.cli(self.runtime, "run", "--resume")
                self.assertIn(f"entrega em commit de {role} aceita sem sessão nova", output)
                self.assertIn("T001: DONE", output)
                self.assertEqual([record["role"] for record in self.prompts()[sessions:]], others)
                self.assertEqual(self.execution()["task"]["recoveries_left"], left)

    def test_cycle_killed_during_the_gates_of_a_resumption_shows_them_and_resumes_to_done(self):
        # T136 C1, C2 and C3
        self.init()
        hold, gating = self.root / "hold-gate", self.root / "gating"
        held = (f"{GATE}; import os, time; "
                f"Path({str(gating)!r}).write_text(str(os.getpid())) if Path({str(hold)!r}).exists() else None; "
                f"end = time.monotonic() + {ORPHAN_SECONDS}\n"
                f"while Path({str(hold)!r}).exists() and time.monotonic() < end: time.sleep(0.05)")
        root = self.consumer(catalog=json.dumps([{"id": "stable", "python": ["-c", held]}]))
        project = ("--project-dir", str(root))
        (self.root / "quota").write_text("T001 reviewer")
        self.cli(self.runtime, "run", *project, "--harness", "claude-code", "--tasks", "T001", code=3)
        (self.root / "quota").unlink()
        # Without an earlier record there is no PASS to reuse, so the gate of the resumption runs.
        runs = root / ".git/flexus-runs"
        for path in runs.glob("*.events.ndjson"):
            path.unlink()
        sessions = len(self.prompts())
        hold.touch()
        command = self.command(self.runtime, "run", *project, "--resume", "--now")
        with subprocess.Popen(command, cwd=self.root, env=self.env, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, start_new_session=True) as controller:
            try:
                self.until(lambda: gating.exists() and gating.read_text(), "os gates da retomada não começaram")
                [path] = runs.glob("*.events.ndjson")
                events = telemetry.load_events(path)
                status = json.loads(self.cli(self.runtime, "status", *project, "--json"))["execution"]
            finally:
                self.kill_held_cycle(controller, root / ".git/flexus-state/current.json")
        names = [event["event"] for event in events]
        self.assertEqual(names[:2], ["task_start", "resume"])
        for name in ("gates_open", "gate_start"):
            self.assertEqual({event["task"] for event in events if event["event"] == name}, {"T001"})
        self.assertNotIn("session", names)
        self.assertEqual(status["state"], "running")
        self.assertIn("stable", status["round"]["pending"])
        hold.unlink()
        self.gone(int(gating.read_text()))
        stopped = json.loads(self.cli(self.runtime, "status", *project, "--json"))["execution"]
        self.assertEqual((stopped["runner_active"], stopped["round"]), (False, None))
        self.assertIn("T001: DONE", self.resume_consumer(root))
        self.assertEqual(len(self.prompts()), sessions + 1)


if __name__ == "__main__":
    unittest.main()
