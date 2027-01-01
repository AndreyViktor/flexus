"""Tick, quota windows, automatic resumption and the scheduled jobs."""
import fcntl
import hashlib
import json
import os
import plistlib
import shutil
import signal
from datetime import timedelta
from pathlib import Path
from shlex import quote as shlex_quote
import stat
import subprocess
import time
import unittest

from runner.machine.state import process_identity

from worktree_case import (BACKLOG, CATALOG, ENTRY, GATE, HANG_SECONDS, ORPHAN_SECONDS, ROLES,
                           WorktreeCase)


class TickTests(WorktreeCase):
    """Tick, quota windows, automatic resumption and the scheduled jobs."""

    def test_tick_without_a_recorded_execution_exits_zero_and_opens_no_session(self):
        self.init()
        head = self.git(self.dev, "rev-parse", "HEAD")
        # Nothing is recorded, so tick decides from the state and the clock alone and must not reach the harness.
        self.cli(self.runtime, "tick")
        self.assertFalse((self.root / "prompts.jsonl").exists())
        self.assertFalse((self.dev / ".git/flexus-state").exists())
        self.assertEqual(self.git(self.dev, "rev-parse", "HEAD"), head)

    def simulate_clock(self, install=None):
        """Install a runtime whose clock is a file. Production code has no option for that."""
        self.clock = self.root / "clock"
        self.clock.write_text(str(int(time.time())))
        self.write("runner/records/moments.py", (self.dev / "runner/records/moments.py").read_text() + (
            "\n\nfrom pathlib import Path\n\n\ndef now():\n"
            f"    seconds = int(Path({str(self.clock)!r}).read_text())\n"
            "    return datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc).strftime(MOMENT)\n"))
        self.change_agent("int(time.time()) + 3600", 'int((fixture / "clock").read_text()) + 3600')
        self.first = self.commit("relógio simulado")
        self.git(self.dev, "tag", "-f", "stable-1")
        install(self.first) if install else self.init()

    def advance(self, **delta):
        self.clock.write_text(str(int(self.clock.read_text()) + int(timedelta(**delta).total_seconds())))

    def wait_for_quota(self, *options, at="T001 technical_planner"):
        """Stop a cycle in a quota wait that renews in one hour."""
        (self.root / "quota").write_text(at)
        self.cli(self.runtime, "run", "--harness", "claude-code", *(options or ("--tasks", "T001", "--auto-resume", "1")),
                 code=3)
        (self.root / "quota").unlink()

    def events(self, root=None):
        path = (root or self.dev) / ".git/flexus-runs/events.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def test_model_without_access_schedules_nothing_and_tick_opens_no_session(self):
        self.simulate_clock()
        (self.root / "no-credits").write_text("T001 technical_planner")
        output = self.cli(self.runtime, "run", "--harness", "claude-code", "--tasks", "T001", "--auto-resume", "1",
                          code=1)
        self.assertIn("--accept-config", output)
        self.advance(days=8)
        self.cli(self.runtime, "tick")
        document = self.execution()
        self.assertEqual((document["state"], document["cause"], document["cycle"]["auto_resume"]["used"],
                          len(self.prompts())), ("stopped", "model_access", 0, 1))
        self.assertNotIn("wait", document)

    def test_three_tasks_cross_two_quota_windows_only_with_tick(self):
        self.write(BACKLOG, "| T001 | TODO | — | first | evidence |\n| T002 | TODO | T001 | second | evidence |\n"
                            "| T003 | TODO | T002 | third | evidence |\n")
        self.simulate_clock()
        self.wait_for_quota("--tasks", "T001", "T002", "T003", "--auto-resume", "2", "--recoveries", "0",
                            at="T001 developer")
        self.advance(minutes=61)
        self.assertIn("espera por quota até", self.cli(self.runtime, "tick"))
        self.assertEqual(len(self.prompts()), 3)
        self.advance(minutes=1)
        (self.root / "quota").write_text("T002 reviewer")
        self.assertIn("T001: DONE", self.cli(self.runtime, "tick", code=3))
        (self.root / "quota").unlink()
        document = self.execution()
        self.assertEqual((document["task"]["id"], document["task"]["stage"], document["cycle"]["auto_resume"]),
                         ("T002", "reviewer", {"limit": 2, "used": 1}))
        self.advance(minutes=62)
        self.assertIn("T003: DONE", self.cli(self.runtime, "tick"))
        self.assertEqual([record["role"] for record in self.prompts()],
                         ROLES[:3] + ROLES[2:] + ROLES + ROLES[3:] + ROLES)
        document = self.execution()
        self.assertEqual((document["state"], document["task"]["recoveries_left"], document["cycle"]["auto_resume"]),
                         ("finished", 0, {"limit": 2, "used": 2}))
        self.assertEqual([event["event"] for event in self.events()], ["wait", "resume", "resume"])
        # The cycle has ended, so another tick has nothing to do.
        before = self.footprint()
        self.cli(self.runtime, "tick")
        self.assertEqual(self.footprint(), before)

    def subscribe(self):
        sink = self.root / "avisos.ndjson"
        policy = self.user / ".config/flexus/notifications.json"
        policy.parent.mkdir(parents=True)
        policy.write_text(json.dumps({"version": "0.1.0", "command": ["/bin/sh", "-c", 'cat >> "$0"', str(sink)],
                                      "events": ["quota", "resume", "human"]}), encoding="utf-8")
        return lambda: [(notice["event"], notice["reason"], notice["resumes_at"] is not None)
                        for notice in map(json.loads, sink.read_text().splitlines() if sink.exists() else [])]

    def test_quota_wait_resumption_and_limit_reach_the_command_once(self):
        self.simulate_clock()
        received = self.subscribe()
        self.wait_for_quota(at="T001 developer")
        self.assertEqual(received(), [("quota", None, True)])
        self.advance(minutes=62)
        (self.root / "quota").write_text("T001 reviewer")
        self.cli(self.runtime, "tick", code=3)
        self.assertEqual(received()[1:], [("resume", None, False), ("quota", None, True)])
        self.advance(minutes=62)
        for _ in range(2):
            self.cli(self.runtime, "tick")
        self.assertEqual(received()[3:], [("human", "limit", False)])

    def test_tick_opens_nothing_without_a_wait_that_is_over_and_authorized(self):
        self.simulate_clock()
        self.wait_for_quota()
        for name in ("codex", "claude"):
            (self.root / name).write_text("#!/bin/sh\nexit 77\n")
        refs = self.git(self.dev, "for-each-ref")
        waiting = self.execution()
        unauthorized = json.loads(json.dumps(waiting))
        del unauthorized["cycle"]["auto_resume"]
        for name, document, hours in (("não vencida", waiting, 0), ("finished", {**waiting, "state": "finished"}, 2),
                                      ("cancelled", {**waiting, "state": "cancelled"}, 0),
                                      ("sem autorização", unauthorized, 0),
                                      ("pausada", {**waiting, "state": "paused"}, 0)):
            with self.subTest(name):
                self.advance(hours=hours)
                self.keep(document)
                state, head = self.state_files(), self.git(self.dev, "rev-parse", "HEAD")
                for _ in range(2):
                    self.cli(self.runtime, "tick")
                self.assertEqual((self.state_files(), self.git(self.dev, "rev-parse", "HEAD"), len(self.prompts())),
                                 (state, head, 1))
                self.assertEqual((self.git(self.dev, "for-each-ref"), self.git(self.dev, "status", "--porcelain")),
                                 (refs, ""))
        self.assertEqual([event["event"] for event in self.events()], ["wait", "refused"])

    def test_two_overruns_before_the_session_spend_a_scheduled_resumption_until_the_limit(self):
        # T103 C4 and C5
        slow, runs = self.root / "slow", self.root / "runs"
        code = (f"import time; from pathlib import Path; Path({str(runs)!r}).open('a').write('run\\n'); "
                f"time.sleep(30) if Path({str(slow)!r}).exists() else None; {GATE}")
        self.write(CATALOG, json.dumps({"version": "0.1.0", "gates": [
            {"id": "stable", "python": ["-c", code], "timeout": 10}]}))
        self.simulate_clock()
        self.wait_for_quota(at="T001 tester")
        waiting, sessions = self.execution(), len(self.prompts())
        slow.touch()
        runs.unlink()
        self.advance(hours=2)

        output = self.cli(self.runtime, "tick", code=1)

        self.assertIn("repetindo uma vez", output)
        self.assertEqual(len(runs.read_text().split()), 2)
        spent = self.execution()
        waiting["cycle"]["auto_resume"]["used"] = 1
        self.assertEqual((spent, len(self.prompts())), (waiting, sessions))
        self.assertEqual([(event["event"], event.get("used")) for event in self.events()][-1], ("refused", 1))
        self.cli(self.runtime, "tick")
        self.assertEqual((self.execution(), len(runs.read_text().split())), (spent, 2))
        self.assertEqual(self.events()[-1]["event"], "limit")
        # Status still shows the gate that the refused resumption repeated.
        status = json.loads(self.cli(self.runtime, "status", "--json"))
        self.assertIn(("stable", "FAIL", True), [(gate["gate"], gate["status"], gate["repeated"])
                                                 for gate in status["execution"]["gates"]])

    def test_tick_applies_a_pending_pause_instead_of_resuming(self):
        self.simulate_clock()
        self.wait_for_quota()
        self.advance(hours=2)
        self.request_file().write_text(json.dumps(
            {"version": "0.1.0", "action": "pause", "requested_at": "2026-12-14T10:00:00Z"}))
        self.cli(self.runtime, "tick")
        self.assertEqual((self.execution()["state"], len(self.prompts())), ("paused", 1))
        self.assertFalse(self.request_file().exists())

    def test_tick_refuses_what_a_resumption_refuses(self):
        self.simulate_clock()
        self.wait_for_quota(at="T001 developer")
        self.advance(hours=2)
        path = self.dev / ".git/flexus-state/current.json"
        saved, head = path.read_bytes(), self.git(self.dev, "rev-parse", "HEAD")
        accepted = "refs/flexus/accepted/T001/2-tester"
        commit = self.git(self.dev, "rev-parse", accepted)

        def forge(name):
            def change():
                document = self.execution()
                document["cycle"][name] = {"project": str(self.root / "outro"), "runtime": "0" * 40}[name]
                self.keep(document)
            return change

        def committed(file, text, message):
            def change():
                self.write(file, text)
                self.commit(message)
            return change

        def later_change():
            (self.dev / "loose.txt").write_text("x\n")
            moment = int(self.clock.read_text())
            os.utime(self.dev / "loose.txt", (moment, moment))

        def live_group():
            process = subprocess.Popen(["sleep", str(ORPHAN_SECONDS)], start_new_session=True)
            self.addCleanup(process.wait)
            self.addCleanup(process.kill)
            document = self.execution()
            document["task"]["process"] = {"pid": process.pid, "identity": process_identity(process.pid)}
            self.keep(document)

        for name, change, message in (
            ("projeto", forge("project"), "usa projeto"),
            ("runtime", forge("runtime"), "usa runtime"),
            ("branch", lambda: self.git(self.dev, "switch", "-qc", "outra"), "usa branch main"),
            ("agentes", committed("flexus.yaml", "agents:\n  developer:\n    model: efficient\n", "T001 modelo"),
             "os agentes de developer diferem"),
            ("título", committed("solto.txt", "x\n", "sem identificação"), "sem T001 no título"),
            ("aceite", lambda: self.git(self.dev, "update-ref", "-d", accepted), "não confirma o aceite"),
            ("alteração local", later_change, "--confirm-partial"),
            ("grupo ativo", live_group, "continua ativo"),
        ):
            with self.subTest(name):
                self.git(self.dev, "switch", "-qf", "main")
                self.git(self.dev, "reset", "-q", "--hard", head)
                self.git(self.dev, "clean", "-fdq")
                self.git(self.dev, "update-ref", accepted, commit)
                path.write_bytes(saved)
                (self.dev / ".git/flexus-runs/events.jsonl").unlink(missing_ok=True)
                change()
                before = path.read_bytes()
                for _ in range(2):
                    self.assertRegex(self.cli(self.runtime, "tick", code=1), message)
                self.assertEqual((path.read_bytes(), len(self.prompts())), (before, 3))
                event, = self.events()
                self.assertEqual((event["event"], event["used"]), ("refused", 0))

    def test_spent_authorization_leaves_the_execution_to_a_person(self):
        self.simulate_clock()
        self.wait_for_quota()
        self.advance(hours=2)
        self.wait_again()
        self.assertEqual(self.execution()["cycle"]["auto_resume"], {"limit": 1, "used": 1})
        self.advance(hours=2)
        for _ in range(2):
            self.assertIn("limite da retomada automática atingido", self.cli(self.runtime, "tick"))
        self.assertEqual(len(self.prompts()), 2)
        self.assertEqual([event["event"] for event in self.events()], ["resume", "limit"])
        self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--resume"))
        self.assertEqual(self.execution()["cycle"]["auto_resume"], {"limit": 1, "used": 1})

    def wait_again(self):
        (self.root / "quota").touch()
        self.cli(self.runtime, "tick", code=3)
        (self.root / "quota").unlink()

    def test_auto_resume_outside_the_limits_is_refused_before_any_session(self):
        self.init()
        for value in ("-1", "21"):
            self.assertIn("--auto-resume deve estar entre 0 e 20",
                          self.cli(self.runtime, "run", "--harness", "codex", f"--auto-resume={value}", code=1))
        self.assertIn("não aceita --auto-resume", self.cli(self.runtime, "run", "--resume", "--auto-resume", "1", code=1))
        self.assertFalse((self.root / "prompts.jsonl").exists())
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001", "--auto-resume", "0")
        self.assertNotIn("auto_resume", self.execution()["cycle"])

    def test_run_without_the_option_records_five_automatic_resumptions(self):
        self.init()
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001")
        self.assertEqual(self.execution()["cycle"].get("auto_resume"), {"limit": 5, "used": 0})

    def test_option_prevails_over_the_setting_of_the_project(self):
        self.init()
        for setting, options, expected in ((None, ("--auto-resume", "0"), None), (None, ("--auto-resume", "3"), 3),
                                           (7, (), 7), (0, (), None), (7, ("--auto-resume", "2"), 2),
                                           (7, ("--auto-resume", "0"), None)):
            with self.subTest(setting=setting, options=options):
                text = f'runtime: "{self.first}"\n' + ("" if setting is None else f"auto_resume: {setting}\n")
                root = self.consumer(files={"flexus.yaml": text})
                output = self.run_consumer(root, *options, "--dry-run", code=0)
                self.assertIn(f"Retomadas automáticas: {f'até {expected} no ciclo' if expected else 'desligadas'}.",
                              output)
                self.run_consumer(root, *options, code=0)
                self.assertEqual(self.execution(root)["cycle"].get("auto_resume"),
                                 {"limit": expected, "used": 0} if expected else None)

    def records(self):
        return sorted((self.dev / ".git/flexus-projects").glob("*.json"))

    def registered(self):
        return [json.loads(path.read_text())["project"] for path in self.records()]

    def waiting_consumer(self, *options, runtime=None, at="T001 reviewer"):
        root = self.consumer(runtime=runtime)
        self.wait_for_quota("--project-dir", str(root), "--tasks", "T001", *options, at=at)
        return root

    def test_run_registers_only_an_authorized_execution_and_writes_nothing_else_in_the_consumer(self):
        self.simulate_clock()
        root = self.consumer()

        def kept():
            return (self.git(root, "config", "--local", "--list"), sorted((root / ".git/hooks").glob("*")),
                    self.git(root, "status", "--porcelain"), (root / "flexus.yaml").read_text())

        before, entries = kept(), {path.name for path in (root / ".git").iterdir()}
        self.run_consumer(root, "--dry-run", code=0)
        self.assertEqual(self.registered(), [])
        self.wait_for_quota("--project-dir", str(root), "--tasks", "T001", at="T001 reviewer")
        self.assertEqual(self.registered(), [str(root)])
        self.assertEqual(kept(), before)
        added = {path.name for path in (root / ".git").iterdir()} - entries
        self.assertLessEqual(added, {"flexus-runtime.lock", "flexus-state", "flexus-runs", "COMMIT_EDITMSG"})
        self.advance(hours=2)
        self.assertIn("T001: DONE", self.cli(self.runtime, "tick"))
        self.assertEqual(self.registered(), [])
        self.waiting_consumer("--auto-resume", "0")
        self.assertEqual(self.registered(), [])

    def test_installed_job_resumes_flexus_and_the_registered_consumer(self):
        self.simulate_clock()
        path = self.root / "claude"
        path.write_text(path.read_text().replace(
            "exec ", f"export FLEXUS_WORKTREE_FIXTURE={shlex_quote(str(self.root))}\nexec ", 1))
        job = self.scheduled_jobs()["launchd"]
        root = self.waiting_consumer()
        self.wait_for_quota("--tasks", "T001", at="T001 reviewer")
        self.advance(hours=2)
        result = subprocess.run(**job, capture_output=True, text=True, timeout=HANG_SECONDS)
        log = (self.dev / ".git/flexus-runs/tick.log").read_text()
        self.assertEqual(result.returncode, 0, log)
        self.assertEqual([self.execution(project)["state"] for project in (self.dev, root)], ["finished"] * 2, log)

    def test_tick_asks_which_execution_and_the_general_one_resumes_each(self):
        self.simulate_clock()
        root = self.consumer()
        (root / BACKLOG).write_text("| T001 | TODO | — | one | evidence |\n| T003 | TODO | — | three | evidence |\n",
                                    encoding="utf-8")
        self.git(root, "commit", "-qam", "tarefas independentes")
        for task in ("T001", "T003"):
            (self.root / "quota").write_text(f"{task} technical_planner")
            self.cli(self.runtime, "run", "--project-dir", str(root), "--harness", "claude-code", "--tasks", task,
                     "--worktree", "--auto-resume", "1", code=3)
        (self.root / "quota").unlink()
        self.advance(minutes=62)
        sessions = len(self.prompts())
        self.assertIn("T001-1, T003-1", self.cli(self.runtime, "tick", "--project-dir", str(root), code=1))
        self.assertEqual(len(self.prompts()), sessions)
        self.assertIn("T001: DONE", self.cli(self.runtime, "tick", "--project-dir", str(root), "--execution", "T001-1"))
        self.assertIn("T003: DONE", self.cli(self.runtime, "tick"))

    def test_tick_of_one_project_leaves_the_others_waiting(self):
        self.simulate_clock()
        root = self.waiting_consumer()
        self.wait_for_quota("--tasks", "T001", at="T001 reviewer")
        self.advance(hours=2)
        self.cli(self.runtime, "tick", "--project-dir", str(root))
        self.assertEqual([self.execution(project)["state"] for project in (self.dev, root)],
                         ["waiting_quota", "finished"])

    def test_a_resumed_project_does_not_wait_for_the_cycle_of_another_project(self):
        """C5: the tick queues the projects; the first one keeps its session and the second still finishes."""
        self.simulate_clock()
        self.wait_for_quota("--tasks", "T001", at="T001 reviewer")
        ready = self.waiting_consumer()
        self.advance(hours=2)
        # The Flexus checkout is first in the queue of the tick, so its held session blocks the second project.
        self.hold_in(self.dev)
        tick = subprocess.Popen(self.command(self.runtime, "tick"), cwd=self.root, env=self.env, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            self.until(lambda: self.execution(ready)["state"] == "finished",
                       "o segundo projeto devia chegar a DONE com o primeiro ainda preso")
            self.assertIsNone(tick.poll())
            self.assertEqual(self.execution()["state"], "running")
        finally:
            self.kill_held_cycle(tick, self.dev / ".git/flexus-state/current.json")
            tick.wait()
            tick.stdout.close()

    def test_an_exhausted_quota_leaves_the_other_executions_of_the_same_account_running(self):
        """C1: the refusal stops only the execution that received it. The others of the account keep going."""
        self.simulate_clock()
        other = self.consumer()
        self.hold_in(other)
        # The record of a prompt comes before the session reads the quota file, so wait until it is held.
        self.change_agent('    while (fixture / "hold").exists()',
                          '    (fixture / "held").touch()\n    while (fixture / "hold").exists()')
        with self.background(other, "--harness", "claude-code", "--auto-resume", "2") as (running, log):
            self.until((self.root / "held").exists, "a sessão não foi aberta")
            self.wait_for_quota("--tasks", "T001", "--auto-resume", "2")
            self.assertEqual(self.execution()["state"], "waiting_quota")
            (self.root / "resume").touch()
            self.ended(running, 0, log)
        self.assertEqual(self.execution(other)["state"], "finished")
        new = self.consumer()
        self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--project-dir", str(new), "--harness", "claude-code",
                                             "--tasks", "T001"))
        self.advance(minutes=62)
        self.assertIn("T001: DONE", self.cli(self.runtime, "tick"))
        self.assertEqual([self.execution(root)["state"] for root in (self.dev, other, new)], ["finished"] * 3)

    def test_each_wait_resumes_at_its_own_time_and_another_wait_does_not_postpone_it(self):
        """C5: a wait of another project of the account does not hold back the resumption of this one."""
        self.simulate_clock()
        self.wait_for_quota("--tasks", "T001", "--auto-resume", "1")
        first = self.execution()["wait"]["resumes_at"]
        self.advance(minutes=30)
        later = self.consumer()
        self.wait_for_quota("--project-dir", str(later), "--tasks", "T001", "--auto-resume", "1")
        self.assertGreater(self.execution(later)["wait"]["resumes_at"], first)
        self.advance(minutes=33)
        self.assertIn("T001: DONE", self.cli(self.runtime, "tick"))
        self.assertEqual((self.execution(later)["state"], self.execution(later)["cycle"]["auto_resume"]["used"]),
                         ("waiting_quota", 0))
        self.advance(minutes=30)
        self.cli(self.runtime, "tick")
        self.assertEqual(self.execution(later)["state"], "finished")

    def quota_record(self):
        """The file that a version 0.1.0 writes for the claude-code account. Its name is computed here as that version
        computed it, without the code under test."""
        home = Path(self.env.get("HOME") or Path.home())
        account = os.path.realpath(self.env.get("CLAUDE_CONFIG_DIR") or home / ".claude")
        digest = hashlib.sha256(os.fsencode(f"claude-code\0{account}")).hexdigest()[:32]
        return self.dev / ".git/flexus-limits" / f"quota-{digest}.json"

    def test_a_quota_record_of_an_earlier_version_neither_stops_nor_changes_this_one(self):
        """C4: a record of 0.1.0 with its end in the future belongs to the versions before; this one ignores it."""
        self.simulate_clock()
        record = self.quota_record()
        record.parent.mkdir(exist_ok=True)
        text = json.dumps({"version": "0.1.0", "harness": "claude-code", "project": str(self.consumer()),
                           "until": "2999-01-01T00:00:00Z"})
        record.write_text(text)
        self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--harness", "claude-code", "--tasks", "T001"))
        self.assertEqual(record.read_text(), text)
        self.fresh()
        self.wait_for_quota()
        self.advance(hours=2)
        self.assertIn("T001: DONE", self.cli(self.runtime, "tick"))
        self.assertEqual(record.read_text(), text)

    def start_tick(self):
        return subprocess.Popen(self.command(self.runtime, "tick"), cwd=self.root, env=self.env, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)

    def test_a_wait_that_ends_while_a_resumed_cycle_runs_is_served_by_the_same_tick(self):
        self.write("runner/machine/controller.py",
                   (self.dev / "runner/machine/controller.py").read_text() + "\nRESCAN_SECONDS = 1\n")
        self.simulate_clock()
        self.wait_for_quota("--tasks", "T001", at="T001 reviewer")
        later = self.consumer()
        self.advance(hours=2)
        self.wait_for_quota("--project-dir", str(later), "--tasks", "T001")
        self.hold_in(self.dev)
        with self.start_tick() as tick:
            try:
                self.until(lambda: len(self.prompts()) == 5, "o Flexus não foi retomado")
                self.assertEqual(self.execution(later)["state"], "waiting_quota")
                self.advance(hours=2)
                self.until(lambda: self.execution(later)["state"] == "finished", "a espera vencida não foi atendida")
                self.assertIsNone(tick.poll())
            finally:
                self.kill_held_cycle(tick, self.dev / ".git/flexus-state/current.json")

    def test_tick_serves_more_projects_than_slots_within_the_maximum(self):
        self.change_agent('if (fixture / "quota").exists()', """active = fixture / "active"
active.mkdir(exist_ok=True)
(active / str(os.getpid())).touch()
with (fixture / "peak").open("a") as peak:
    print(len(list(active.iterdir())), file=peak)
if (fixture / "meet").exists():
    # Each session waits for the peak to record two active ones, and the short pause then lets a third show up.
    deadline = time.monotonic() + float(os.environ["FLEXUS_FIXTURE_CEILING"])
    while "2" not in (fixture / "peak").read_text().split() and time.monotonic() < deadline:
        time.sleep(0.02)
    time.sleep(0.3)
(active / str(os.getpid())).unlink()
if (fixture / "quota").exists()""")
        self.simulate_clock()
        self.cli(self.runtime, "limits", "--executions", "2")
        # Stopped at the first role, so no repeated round of gates, one at a time, keeps the sessions apart.
        roots = [self.waiting_consumer(at="T001 technical_planner") for _ in range(4)]
        self.advance(hours=2)
        (self.root / "peak").unlink()
        # The sessions of waiting_consumer open alone, so the meeting only holds from here on.
        self.env["FLEXUS_FIXTURE_CEILING"] = str(ORPHAN_SECONDS)
        (self.root / "meet").touch()
        self.cli(self.runtime, "tick")
        self.assertEqual([self.execution(root)["state"] for root in roots], ["finished"] * 4)
        self.assertEqual(max(map(int, (self.root / "peak").read_text().split())), 2)

    def test_a_signal_on_tick_ends_every_cycle_it_opened_and_opens_no_other(self):
        self.simulate_clock()
        self.cli(self.runtime, "limits", "--executions", "2")
        first, second, third = (self.waiting_consumer() for _ in range(3))
        self.advance(hours=2)
        ordered = sorted((first, second, third), key=str)
        saved = {root: (root / ".git/flexus-state/current.json").read_bytes() for root in ordered}
        self.hold_in(*ordered)
        for kind in (signal.SIGINT, signal.SIGTERM):
            with self.subTest(signal=kind):
                sessions = len(self.prompts())
                with self.start_tick() as tick:
                    try:
                        self.until(lambda: len(self.prompts()) == sessions + 2 and all(
                            self.execution(root)["task"].get("process") for root in ordered[:2]),
                            "os dois ciclos não abriram sessão")
                        processes = [self.execution(root)["task"]["process"] for root in ordered[:2]]
                        tick.send_signal(kind)
                        self.ended(tick, 130)
                    finally:
                        if tick.poll() is None:
                            os.killpg(tick.pid, signal.SIGKILL)
                self.assertEqual([self.execution(root)["state"] for root in ordered],
                                 ["interrupted", "interrupted", "waiting_quota"])
                self.assertEqual([process_identity(process["pid"]) for process in processes], [None, None])
                self.assertEqual(len(self.prompts()), sessions + 2)
                for root in ordered:
                    (root / ".git/flexus-state/current.json").write_bytes(saved[root])

    def test_a_broken_project_does_not_keep_the_others_waiting(self):
        self.simulate_clock()
        first, second, third = (self.waiting_consumer() for _ in range(3))
        shutil.rmtree(second)
        broken = self.dev / ".git/flexus-projects/broken.json"
        broken.write_text("{")
        self.advance(hours=2)
        output = self.cli(self.runtime, "tick", code=1)
        self.assertEqual([self.execution(project)["state"] for project in (first, third)], ["finished"] * 2, output)
        self.assertIn(f"ERRO: {second}: --project-dir não é um diretório", output)
        self.assertIn(f"registro de projeto ilegível em {broken}", output)
        self.assertIn(broken, self.records())

    def test_busy_project_is_skipped_and_the_others_continue(self):
        self.simulate_clock()
        first, second = (self.waiting_consumer() for _ in range(2))
        self.advance(hours=2)
        with (first / ".git/flexus-runtime.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            output = self.cli(self.runtime, "tick")
        self.assertIn(f"do projeto {first}", output)
        self.assertEqual([self.execution(project)["state"] for project in (first, second)],
                         ["waiting_quota", "finished"])

    def test_run_warns_without_a_job_and_only_queries_the_schedulers(self):
        self.init()
        missing, unknown = "nenhum agendador do Flexus reconhecido", "não foi possível verificar o agendador"
        output = self.cli(self.runtime, "run", "--harness", "codex", "--dry-run")
        self.assertIn(missing, output)
        self.assertIn(f"{self.runtime / ENTRY}", output.replace("'", ""))
        self.assertIn("schedule launchd --harness codex", output)
        self.assertNotIn(missing, self.cli(self.runtime, "run", "--dry-run", "--auto-resume", "0"))
        self.scheduler("launchctl", "exit 0")
        output = self.cli(self.runtime, "run", "--harness", "codex", "--dry-run")
        self.assertFalse([text for text in (missing, unknown) if text in output], output)
        self.scheduler("launchctl", "exit 5")
        output = self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001")
        self.assertIn(unknown, output)
        self.assertNotIn(missing, output)
        self.assertNotIn("schedule launchd", output)
        self.assertIn("T001: DONE", output)
        asked = {" ".join(line.split()[:2]) for line in (self.root / "queries").read_text().splitlines()}
        self.assertEqual(asked, {"launchctl print", "crontab -l"})

    def test_an_execution_recorded_without_authorization_stays_without_it(self):
        self.simulate_clock()
        self.wait_for_quota()
        document = self.execution()
        del document["cycle"]["auto_resume"]
        self.keep(document)
        self.advance(hours=2)
        self.cli(self.runtime, "tick")
        self.assertEqual(len(self.prompts()), 1)
        self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--resume"))
        self.assertNotIn("auto_resume", self.execution()["cycle"])

    def test_simultaneous_ticks_open_one_session_and_a_killed_runner_spends_the_unit(self):
        self.simulate_clock()
        self.wait_for_quota()
        self.advance(hours=2)
        (self.root / "hold").touch()
        path = self.dev / ".git/flexus-state/current.json"
        ticks = [subprocess.Popen(self.command(self.runtime, "tick"), cwd=self.root, env=self.env, text=True,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
                 for _ in range(2)]
        try:
            self.until(lambda: any(tick.poll() is not None for tick in ticks) and len(self.prompts()) == 2
                       and self.execution()["task"]["session"], "um tick devia terminar com a sessão do outro aberta")
            loser, winner = sorted(ticks, key=lambda tick: tick.poll() is None)
            self.assertEqual((loser.returncode, winner.poll()), (0, None))
            self.assertIn("ocupado", loser.stdout.read())
            before = self.execution(), self.events()
            self.cli(self.runtime, "tick")
            self.assertEqual((self.execution(), self.events()), before)
        finally:
            # The live Runner dies first. Otherwise it would record the death of its session.
            for tick in sorted(ticks, key=lambda tick: tick.poll() is not None):
                self.kill_held_cycle(tick, path)
                tick.wait()
                tick.stdout.close()
        (self.root / "hold").unlink()
        self.assertEqual((self.execution()["state"], self.execution()["cycle"]["auto_resume"]),
                         ("running", {"limit": 1, "used": 1}))
        self.advance(hours=2)
        self.assertIn("exige uma pessoa", self.cli(self.runtime, "tick"))
        self.assertEqual(len(self.prompts()), 2)
        self.assertEqual([event["event"] for event in self.events()], ["resume", "refused"])

    def test_tick_resumes_a_consumer_with_its_own_records(self):
        self.simulate_clock()
        root = self.consumer()
        self.wait_for_quota("--project-dir", str(root), "--tasks", "T001", "--auto-resume", "1")
        self.advance(hours=2)
        # A relative path, as run accepts.
        self.assertIn("T001: DONE", self.cli(self.runtime, "tick", "--project-dir", root.name))
        self.assertEqual([event["event"] for event in self.events(root)], ["resume"])
        self.assertFalse((self.dev / ".git/flexus-state").exists())
        self.assertFalse((self.dev / ".git/flexus-runs").exists())
        self.assertIn("não é um diretório", self.cli(self.runtime, "tick", "--project-dir", "ausente", code=1))

    def test_schedule_launchd_prints_a_plist_at_the_runtime(self):
        self.init()
        # The definition is printed only; nothing is installed and the project stays untouched.
        output = self.cli(self.runtime, "schedule", "launchd", "--harness", "claude-code")
        self.assertIn("<plist", output)

    def test_schedule_covers_the_harness_that_only_a_profile_uses(self):
        self.init()
        self.write("flexus.yaml", "workflows: {lightweight: {agents: {developer: {provider: codex}}}}\n")
        output = self.cli(self.runtime, "schedule", "check", "--harness", "claude-code")
        self.assertIn("Codex", output)

    def test_schedule_writes_and_installs_nothing_while_a_cycle_holds_the_lock(self):
        self.init()
        home = self.root / "home"
        home.mkdir()
        for name in ("launchctl", "crontab"):
            (self.root / name).write_text(f"#!/bin/sh\ntouch {shlex_quote(str(self.root / 'installed'))}\n")
            (self.root / name).chmod(0o700)
        self.env["HOME"] = str(home)

        def files():
            return {path: path.read_bytes() for base in (self.dev, self.runtime, home)
                    for path in base.rglob("*") if path.is_file()}

        before = files()
        with (self.dev / ".git/flexus-runtime.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            for action in ("launchd", "cron", "check"):
                with self.subTest(action):
                    output = self.cli(self.runtime, "schedule", action, "--harness", "claude-code")
                    self.assertNotIn("FALHA", output)
                    self.assertEqual(files(), before)
        self.assertFalse((self.root / "installed").exists())
        self.assertFalse((self.root / "prompts.jsonl").exists())
        self.assertIn("informe --harness", self.cli(self.runtime, "schedule", "cron", code=1))
        self.assertIn("Use a CLI fixada", self.cli(self.dev, "schedule", "cron", "--harness", "codex", code=1))
        (self.root / "claude").write_text("#!/bin/sh\nexit 1\n")
        self.assertIn("FALHA · Claude Code",
                      self.cli(self.runtime, "schedule", "check", "--harness", "claude-code", code=1))

    def scheduled_jobs(self, *options):
        """Return the process of each printed job, as launchd and cron would start it."""
        job = plistlib.loads(self.cli(self.runtime, "schedule", "launchd", "--harness", "claude-code",
                                      *options).encode())
        line = self.cli(self.runtime, "schedule", "cron", "--harness", "claude-code", *options).strip()
        command = line.split(" ", 5)[5].replace("\\%", "%")
        return {"launchd": dict(args=job["ProgramArguments"], env=job["EnvironmentVariables"],
                                cwd=job["WorkingDirectory"]),
                "cron": dict(args=["/bin/sh", "-c", command], env={}, cwd="/")}

    def test_printed_jobs_finish_the_task_with_only_the_declared_environment(self):
        self.simulate_clock()
        # The job does not receive the variable of the fixture, so the simulated harness sets it.
        path = self.root / "claude"
        path.write_text(path.read_text().replace(
            "exec ", f"export FLEXUS_WORKTREE_FIXTURE={shlex_quote(str(self.root))}\nexec ", 1))
        consumer = self.consumer()
        for name, root, options in (("launchd", self.dev, ()), ("cron", consumer, ("--project-dir", str(consumer)))):
            with self.subTest(name):
                self.wait_for_quota(*options, "--tasks", "T001", "--auto-resume", "1")
                self.advance(hours=2)
                job = self.scheduled_jobs(*options)[name]
                log = root / ".git/flexus-runs/tick.log"
                target = self.root / f"alvo-{name}"
                target.write_text("intacto")
                log.symlink_to(target)
                self.assertNotEqual(subprocess.run(**job, capture_output=True, timeout=HANG_SECONDS).returncode, 0)
                self.assertEqual((target.read_text(), self.execution(root)["state"]), ("intacto", "waiting_quota"))
                log.unlink()
                result = subprocess.run(**job, capture_output=True, text=True, timeout=HANG_SECONDS, umask=0o022)
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
                self.assertIn("T001: DONE", log.read_text())
                self.assertEqual([stat.S_IMODE(item.stat().st_mode) for item in (log, log.parent)], [0o600, 0o700])
                self.assertEqual(stat.S_IMODE((root / "done/T001").stat().st_mode), 0o644)

    def test_jobs_printed_before_the_migration_keep_resuming(self):
        self.simulate_clock(self.install_previous)
        path = self.root / "claude"
        path.write_text(path.read_text().replace(
            "exec ", f"export FLEXUS_WORKTREE_FIXTURE={shlex_quote(str(self.root))}\nexec ", 1))
        installed, self.runtime = self.runtime, self.previous
        consumer = self.consumer()
        jobs = {}
        for name, root, options in (("launchd", self.dev, ()), ("cron", consumer, ("--project-dir", str(consumer)))):
            self.wait_for_quota(*options, "--tasks", "T001", "--auto-resume", "1")
            jobs[name] = (root, self.scheduled_jobs(*options)[name])
        self.cli(self.dev, "migrate", "--apply")
        self.runtime = installed
        self.advance(hours=2)
        # The job of Flexus visits every project, so the one of the consumer runs first.
        for name, (root, job) in reversed(list(jobs.items())):
            with self.subTest(name):
                result = subprocess.run(**job, capture_output=True, text=True, timeout=HANG_SECONDS)
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
                self.assertIn("T001: DONE", (root / ".git/flexus-runs/tick.log").read_text())

    def test_refused_run_points_to_the_resumable_execution(self):
        self.init()
        hint = "Há execução retomável: T001, etapa developer, causa delivery. Continue com run --resume."
        self.stop_at_gate()
        for options in ((), ("--dry-run",)):
            self.assertIn(hint, self.cli(self.runtime, "run", "--harness", "codex", *options, code=1))
        root = self.consumer()
        (self.root / "break-gate").touch()
        self.run_consumer(root, "--recoveries", "0")
        (self.root / "break-gate").unlink()
        self.assertIn(hint, self.run_consumer(root))
        # The refusal of another task stays as it was.
        backlog = (self.dev / BACKLOG).read_text()
        self.write(BACKLOG, backlog.replace("T001 | IN_PROGRESS", "T001 | TODO").replace("T002 | TODO", "T002 | IN_PROGRESS"))
        self.commit("outra tarefa em andamento")
        output = self.cli(self.runtime, "run", "--harness", "codex", code=1)
        self.assertIn("T002", output)
        self.assertNotIn("retomável", output)

    def test_quota_exhaustion_stops_the_cycle_with_cause_quota(self):
        self.init()
        (self.root / "quota").touch()
        self.cli(self.runtime, "run", "--harness", "claude-code", "--tasks", "T001", code=3)
        document = json.loads((self.dev / ".git/flexus-state/current.json").read_text(encoding="utf-8"))
        self.assertEqual(document["cause"], "quota")
        self.assertEqual((document["state"], document["task"]["stage"]), ("waiting_quota", "technical_planner"))
        record, = self.session_records()
        self.assertEqual((record["result"], record["cause"], record["limit"], record["overage"]),
                         ("failed", "quota", "five_hour", False))
        self.assertEqual(document["wait"], {"cause": "quota", "provider": "claude-code",
                                            "resumes_at": record["renews_at"], "count": 1})
        # Another command takes the lock right after the wait.
        self.cli(self.runtime, "status")
        (self.root / "quota").unlink()
        before = self.footprint()
        for options in ((), ("--dry-run",)):
            self.assertIn(f"espera por quota até {record['renews_at']}. Faltam ",
                          self.cli(self.runtime, "run", "--resume", *options, code=1))
        self.assertIn("--now exige --resume", self.cli(self.runtime, "run", "--now", "--harness", "codex", code=1))
        self.assertEqual(self.footprint(), before)
        self.assertIn("Próxima sessão: technical_planner",
                      self.cli(self.runtime, "run", "--resume", "--now", "--dry-run"))
        self.assertEqual(self.footprint(), before)
        self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--resume", "--now"))

    def test_repeated_quota_without_renewal_preserves_partial_work_until_done(self):
        self.init()
        for name in ("quota-silent", "quota-partial"):
            (self.root / name).touch()
        (self.root / "quota").write_text("T001 developer")
        options = ("--harness", "claude-code", "--tasks", "T001")
        for count in (1, 2, 3):
            output = self.cli(self.runtime, "run", *options, code=3)
            self.assertIn("Recuperações: 0 · Paradas que exigem uma pessoa: 0", output)
            document = self.execution()
            self.assertEqual((document["state"], document["wait"]["resumes_at"], document["wait"]["count"]),
                             ("waiting_quota", None, count))
            options = ("--resume",)
        (self.root / "quota").unlink()
        # The partial work is older than the recorded stop, so nobody has to confirm it.
        self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--resume"))
        self.assertEqual([record["role"] for record in self.prompts()], ROLES[:2] + ["developer"] * 4 + ["reviewer"])
        refs = self.git(self.dev, "for-each-ref", "--format=%(refname)", "refs/flexus/attempts").splitlines()
        self.assertTrue(refs)
        self.assertEqual({self.git(self.dev, "show", f"{ref}:partial.txt") for ref in refs}, {"trabalho parcial"})

    def test_tick_after_a_promotion_keeps_the_version_of_the_cycle(self):
        self.simulate_clock()
        root = self.consumer()
        self.wait_for_quota(at="T001 developer")
        (self.root / "quota").write_text("T001 developer")
        self.cli(self.runtime, "run", "--project-dir", str(root), "--harness", "claude-code", "--tasks", "T001",
                 "--auto-resume", "1", code=3)
        (self.root / "quota").unlink()
        # The developer stopped after the test of the tester: the gate of the promotion needs its counterpart.
        self.write("done/T001", "simulated\n")
        self.promote_next()
        self.advance(minutes=62)
        for project in (("--project-dir", str(root)), ()):
            sessions = len(self.prompts())
            self.assertIn("T001: DONE", self.cli(self.runtime, "tick", *project))
            for record in self.prompts()[sessions:]:
                self.assertIn(f"Runtime: {self.first}", record["prompt"])



if __name__ == "__main__":
    unittest.main()
