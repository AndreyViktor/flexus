"""Check the notification policy, the events that it selects and a channel that fails or takes too long."""
import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from runner.cycle.cycle import LIMIT, REFUSED, WAIT
from runner.records import notices

KEYS = {"version", "event", "reason", "at", "project", "cycle", "task", "role", "cause", "resumes_at", "code"}


def event(name, **values):
    return {"event": name, "cycle": "c1", "task": "T001", "role": "developer", **values}


ENDED = event("cycle_end", result="finished", code=2, cause=None)


class NoticeCase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="flexus-notices-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.project = self.root / "projeto"
        self.project.mkdir()
        self.home = self.root / "home"
        self.home.mkdir()
        self.runs = self.project / ".git/flexus-runs"
        self.sink = self.root / "avisos.ndjson"
        patcher = patch.dict(os.environ, HOME=str(self.home))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.errors = io.StringIO()

    def write(self, document):
        path = self.home / notices.CONFIG
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(document if isinstance(document, str) else json.dumps(document), encoding="utf-8")
        return path

    def policy(self, command=None, events=notices.EVENTS):
        command = command or ["/bin/sh", "-c", 'cat >> "$0"', str(self.sink)]
        self.write({"version": "0.1.0", "command": command, "events": list(events)})

    def load(self):
        with contextlib.redirect_stderr(self.errors):
            return notices.load((self.project,))

    def channel(self, **options):
        return notices.Notices(self.load(), self.runs, options.pop("project", "projeto"), **options)

    def send(self, channel, *events):
        with contextlib.redirect_stderr(self.errors):
            for item in events:
                channel.observe(item)

    def received(self):
        return [json.loads(line) for line in self.sink.read_text().splitlines()] if self.sink.exists() else []

    def logged(self):
        path = self.runs / notices.LOG
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


class RunbookTests(NoticeCase):
    def test_the_three_notices_of_a_runbook_have_the_fields_of_the_others(self):
        self.policy()
        channel = self.channel()
        with contextlib.redirect_stderr(self.errors):
            for name in ("end", "stop", "human"):
                channel.runbook(name)
        self.assertEqual([(notice["event"], notice["reason"], set(notice)) for notice in self.received()],
                         [(name, "runbook", KEYS) for name in ("end", "stop", "human")])
        self.assertEqual([line["result"] for line in self.logged()], ["sent"] * 3)

    def test_only_the_chosen_events_are_sent(self):
        self.policy(events=("stop",))
        channel = self.channel()
        channel.runbook("end")
        channel.runbook("stop")
        self.assertEqual([notice["event"] for notice in self.received()], ["stop"])


class PolicyTests(NoticeCase):
    def test_without_a_file_or_events_nothing_is_on(self):
        self.assertIsNone(self.load())
        self.policy(events=())
        self.assertIsNone(self.load())
        self.assertEqual(self.errors.getvalue(), "")

    def test_an_invalid_file_turns_the_notices_off_with_a_warning(self):
        valid = {"version": "0.1.0", "command": ["/bin/cat"], "events": ["end"]}
        for document in ("{", "[]", {**valid, "version": "9"}, {**valid, "timeout": 1}, {**valid, "events": ["gate"]},
                         {**valid, "events": "end"}, {**valid, "command": "/bin/cat"}, {**valid, "command": []},
                         {**valid, "command": ["/bin/cat", "a\0b"]}, {**valid, "command": ["cat"]},
                         {key: valid[key] for key in ("version", "command")}):
            with self.subTest(document=document):
                self.errors = io.StringIO()
                self.write(document)
                self.assertIsNone(self.load())
                self.assertIn("AVISO: notificações desligadas", self.errors.getvalue())

    def test_neither_the_policy_nor_its_command_may_be_in_the_project(self):
        script = self.project / "avisar.sh"
        script.write_text("#!/bin/sh\n")
        link = self.root / "atalho"
        link.symlink_to(script)
        for command in ([str(script)], [str(link)], ["/bin/sh", str(script)], ["/bin/sh", str(link)],
                        ["/bin/sh", os.path.relpath(script, "/")]):
            with self.subTest(command=command):
                self.errors = io.StringIO()
                self.policy(command)
                self.assertIsNone(self.load())
                self.assertIn("aponta para dentro", self.errors.getvalue())
        inside = self.project / "politica.json"
        inside.write_text(json.dumps({"version": "0.1.0", "command": ["/bin/cat"], "events": ["end"]}))
        path = self.home / notices.CONFIG
        path.unlink()
        path.symlink_to(inside)
        self.errors = io.StringIO()
        self.assertIsNone(self.load())
        self.assertIn("o arquivo resolve para dentro", self.errors.getvalue())

    def test_an_inline_script_longer_than_a_file_name_is_accepted(self):
        self.policy(["/bin/sh", "-c", ": " + "x" * 300])
        self.assertIsNotNone(self.load())
        self.assertEqual(self.errors.getvalue(), "")


class EventTests(NoticeCase):
    CASES = {
        "stop": event("cycle_end", result="stopped", code=None, cause="gate"),
        "human": event("task_end", result="human_wait", acceptance_pending=False),
        "quota": event("cycle_end", result="stopped", code=None, cause="quota"),
        "resume": event("resume", cause="quota"),
        "end": ENDED,
    }

    def test_each_event_is_sent_only_to_who_subscribed(self):
        for name, source in self.CASES.items():
            others = [other for other in notices.EVENTS if other != name]
            for events, expected in (((name,), [name]), (others, [])):
                with self.subTest(name=name, events=events):
                    self.sink.unlink(missing_ok=True)
                    self.policy(events=events)
                    self.send(self.channel(scheduled=True), source)
                    self.assertEqual([notice["event"] for notice in self.received()], expected)

    def test_what_a_person_did_is_not_announced(self):
        self.policy()
        stopped = self.CASES["stop"]
        for events in (({**stopped, "cause": "interrupted"},), ({**stopped, "cause": "provider"},),
                       (event("pause"), stopped), (event("cancel"), stopped),
                       (event("task_end", result="done", acceptance_pending=False),)):
            with self.subTest(events=events):
                self.send(self.channel(scheduled=True), *events)
        self.send(self.channel(), self.CASES["resume"])
        self.assertEqual(self.received(), [])

    def test_the_notice_holds_only_the_declared_fields_and_is_masked(self):
        self.policy()
        with patch.dict(os.environ, FLEXUS_FAKE_TOKEN="segredo-ficticio-123"):
            channel = self.channel(project="x segredo-ficticio-123")
            self.send(channel, event("wait", cause="quota", resumes_at="2026-12-14T11:00:00Z"), self.CASES["quota"],
                      event("task_end", result="done", acceptance_pending=True), ENDED)
        quota, acceptance, end = self.received()
        for notice in (quota, acceptance, end):
            self.assertEqual(set(notice), KEYS)
            self.assertEqual(notice["project"], "x [MASCARADO]")
        self.assertEqual((quota["event"], quota["cause"], quota["resumes_at"]),
                         ("quota", "quota", "2026-12-14T11:00:00Z"))
        self.assertEqual((acceptance["event"], acceptance["reason"], acceptance["role"]),
                         ("human", "acceptance", "developer"))
        self.assertEqual((end["event"], end["code"], end["cause"]), ("end", 2, None))
        self.assertEqual([(line["event"], line["result"], line["code"]) for line in self.logged()],
                         [("quota", "sent", 0), ("human", "sent", 0), ("end", "sent", 0)])
        self.assertEqual((self.runs / notices.LOG).stat().st_mode & 0o777, 0o600)

    def test_an_effect_without_return_is_told_while_the_cycle_goes_on(self):
        source = event("review", role="reviewer", irreversible=[{"refusal": "3.1", "action": "push"}])
        self.policy(events=("stop", "end"))
        self.send(self.channel(), source)
        self.assertEqual((self.received(), self.logged()), ([], []))
        self.policy(events=("human",))
        self.send(self.channel(), source, event("review", role="reviewer", irreversible=[]))
        notice, = self.received()
        self.assertEqual(set(notice), KEYS)
        self.assertEqual((notice["event"], notice["reason"], notice["role"], notice["task"]),
                         ("human", "irreversible", "reviewer", "T001"))

    def test_only_the_decisions_that_need_a_person_are_announced(self):
        self.policy()
        channel = self.channel()
        decision = {"task": "T001", "stage": "developer", "cause": None, "state": "running"}
        for name, recorded in ((WAIT, "waiting_quota"), (REFUSED, "paused"), (REFUSED, "stopped"),
                               (LIMIT, "waiting_quota"), (REFUSED, "running"), (REFUSED, "waiting_provider")):
            channel.decided({**decision, "event": name, "state": recorded})
        self.assertEqual([(notice["event"], notice["reason"], notice["role"], notice["cycle"])
                          for notice in self.received()],
                         [("human", "limit", "developer", None), ("human", "refused", "developer", None),
                          ("human", "refused", "developer", None)])

    def test_the_command_gets_only_home_and_a_fixed_path(self):
        self.policy(["/bin/sh", "-c", 'env > "$0"; pwd >> "$0"', str(self.sink)])
        with patch.dict(os.environ, FLEXUS_FAKE_VARIABLE="1"):
            self.send(self.channel(), ENDED)
        lines = self.sink.read_text().splitlines()
        self.assertIn(f"HOME={self.home}", lines)
        self.assertIn("PATH=/usr/bin:/bin:/usr/sbin:/sbin", lines)
        self.assertEqual(lines[-1], "/")
        self.assertNotIn("FLEXUS_FAKE_VARIABLE=1", lines)


class FailureTests(NoticeCase):
    def test_a_command_that_fails_or_is_absent_is_only_recorded(self):
        for command, code in ((["/bin/sh", "-c", "exit 1"], 1), ([str(self.root / "ausente")], None)):
            with self.subTest(command=command):
                self.policy(command)
                channel = self.channel()
                self.send(channel, ENDED, ENDED)
                self.assertEqual([(line["result"], line["code"]) for line in self.logged()[-2:]], [("failed", code)] * 2)
                self.assertIn("AVISO: a notificação end falhou", self.errors.getvalue())

    def test_a_command_that_does_not_read_its_input_succeeds(self):
        self.policy(["/usr/bin/true"] if Path("/usr/bin/true").exists() else ["/bin/true"])
        self.send(self.channel(), ENDED)
        self.assertEqual(self.logged()[-1]["result"], "sent")

    def test_the_group_of_a_slow_command_is_ended(self):
        child = self.root / "filho"
        self.policy(["/bin/sh", "-c", 'sleep 30 & echo $! > "$0"; wait', str(child)])
        with patch.object(notices, "TIMEOUT", 1):
            started = time.monotonic()
            self.send(self.channel(), ENDED)
        self.assertLess(time.monotonic() - started, 15)
        self.assertEqual((self.logged()[-1]["result"], self.logged()[-1]["code"]), ("timeout", None))
        pid = int(child.read_text())
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return
            time.sleep(0.02)
        self.fail("o filho do comando continua vivo")

    def test_a_log_that_cannot_be_written_only_warns(self):
        self.policy()
        self.runs.parent.mkdir()
        self.runs.symlink_to(self.home, target_is_directory=True)
        self.send(self.channel(), ENDED)
        self.assertEqual(len(self.received()), 1)
        self.assertIn("link simbólico", self.errors.getvalue())


if __name__ == "__main__":
    unittest.main()
