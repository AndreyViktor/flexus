"""Controls and assistant, always with simulated commands."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
import uuid

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(Path(__file__).parent)]

from panel import chat, control  # noqa: E402
from runner import state  # noqa: E402
from test_panel import repository  # noqa: E402


class ControlTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = repository(directory.name)
        self.runtime = repository(directory.name, "runtime")
        (self.runtime / "scripts").mkdir()
        (self.runtime / "scripts/flexus-worktree.py").write_text("")
        self.calls = []

    def act(self, document, action="pause", task="T001", reason=None, code=0):
        def run(call, **_):
            self.calls.append(call)
            return subprocess.CompletedProcess(call, code, "saida", "")
        with mock.patch.object(state.Execution, "load", return_value=document):
            return control.act(self.project, self.runtime, self.project / ".git", action, task, reason, run)

    def test_the_command_of_the_runtime_receives_the_action(self):
        document = {"state": "running", "task": {"id": "T001"}}
        script = [sys.executable, str(self.runtime / "scripts/flexus-worktree.py")]
        self.assertEqual(self.act(document), "saida")
        self.act(document, "cancel", reason="scope")
        self.assertEqual(self.calls, [[*script, "pause", "--project-dir", str(self.project)],
                                      [*script, "cancel", "--project-dir", str(self.project), "--reason", "scope"]])
        self.assertEqual(control.command(self.runtime, self.runtime, "pause", None), [*script, "pause"])

    def test_refusals_do_not_call_the_command(self):
        document = {"state": "running", "task": {"id": "T001"}}
        for found, values in ((None, {}), ({**document, "state": "finished"}, {}), (document, {"task": "T002"})):
            with self.subTest(values), self.assertRaises(control.Refused):
                self.act(found, **values)
        for values in ({"action": "run"}, {"action": "cancel"}, {"action": "cancel", "reason": "outro"}):
            with self.subTest(values), self.assertRaises(ValueError):
                self.act(document, **values)
        self.assertEqual(self.calls, [])

    def test_failure_of_the_command_reaches_the_person(self):
        with self.assertRaisesRegex(control.Refused, "saida"):
            self.act({"state": "running", "task": {"id": "T001"}}, code=1)


FAKE = """#!{python}
import json, os, sys, time
text = sys.stdin.read()
with open(os.environ["FAKE_CALLS"], "a") as calls:
    calls.write(json.dumps([sys.argv[1:], text, os.getcwd()]) + "\\n")
def say(value):
    print(json.dumps(value), flush=True)
def write(part):
    say({{"type": "stream_event", "event": {{"type": "content_block_delta", "delta": {{"type": "text_delta", "text": part}}}}}})
write("Olá, ")
if text == "espere":
    time.sleep(30)
if text == "caia":
    sys.exit(3)
write("mundo")
say({{"type": "result", "subtype": "success", "is_error": text == "erre", "result": "limite atingido", "total_cost_usd": 0.02, "session_id": "{session}"}})
"""


class ChatTest(unittest.TestCase):
    SESSION = str(uuid.UUID(int=7))

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = Path(directory.name).resolve()
        program = self.project / "claude"
        program.write_text(FAKE.format(python=sys.executable, session=self.SESSION))
        program.chmod(0o700)
        self.log = self.project / "calls"
        environment = mock.patch.dict(os.environ, {"FAKE_CALLS": str(self.log)})
        environment.start()
        self.addCleanup(environment.stop)
        self.chat = chat.Chat(str(program))
        self.addCleanup(self.chat.stop)

    def wait(self, name, ready=lambda answer: answer["state"] != "running"):
        limit = time.monotonic() + 10
        while not ready(self.chat.answer(name)):
            self.assertLess(time.monotonic(), limit, "resposta não chegou")
            time.sleep(0.02)
        return self.chat.answer(name)

    def send(self, text, session=None):
        return self.chat.send(self.project, text, "debug", "efficient", session)

    def test_answer_cost_and_conversation(self):
        found = self.wait(self.send("oi"))
        self.assertEqual((found["text"], found["state"], found["cost"], found["session"]),
                         ("Olá, mundo", "done", 0.02, self.SESSION))
        self.wait(self.send("mais", found["session"]))
        first, second = [json.loads(line) for line in self.log.read_text().splitlines()]
        self.assertEqual(first[1:], ["oi", str(self.project)])
        self.assertNotIn("--resume", first[0])
        self.assertEqual(second[0][-2:], ["--resume", self.SESSION])

    def test_session_is_read_only_and_limited(self):
        self.wait(self.send("oi"))
        arguments = json.loads(self.log.read_text())[0]
        self.assertEqual(arguments[arguments.index("--tools") + 1], "Read,Grep,Glob")
        self.assertEqual(arguments[arguments.index("--max-budget-usd") + 1], "1.0")
        for flag in ("--restricted", "--strict-mcp-config", "--disable-slash-commands"):
            self.assertIn(flag, arguments)
        self.assertNotIn("oi", arguments)

    def test_error_and_early_exit_are_shown(self):
        self.assertEqual(self.wait(self.send("erre"))["error"], "limite atingido")
        found = self.wait(self.send("caia"))
        self.assertEqual((found["state"], found["text"]), ("failed", "Olá, "))
        self.assertIn("saiu com 3", found["error"])

    def test_one_answer_at_a_time_and_stop(self):
        name = self.send("espere")
        self.wait(name, lambda answer: answer["text"])
        with self.assertRaisesRegex(ValueError, "em andamento"):
            self.send("outra")
        self.chat.stop()
        self.assertEqual(self.chat.answer(name)["state"], "stopped")
        limit = time.monotonic() + 10
        while self.chat._process and time.monotonic() < limit:
            time.sleep(0.02)
        self.assertIsNone(self.chat._process)
        self.assertEqual(self.wait(self.send("oi"))["state"], "done")

    def test_invalid_messages_call_nothing(self):
        for values in (("", "debug", "efficient", None), ("x" * 8001, "debug", "efficient", None),
                       ("oi", "outra", "efficient", None), ("oi", "debug", "gpt", None),
                       ("oi", "debug", "efficient", "--evil"), (None, "debug", "efficient", None)):
            with self.subTest(values), self.assertRaises(ValueError):
                self.chat.send(self.project, *values)
        self.assertFalse(self.log.exists())

    def test_skill_follows_the_text(self):
        for text, expected in (("Quero adicionar uma nova feature de exportação", "specify"),
                               ("O gate runner falhou com este traceback", "debug"),
                               ("Por que o custo subiu?", "costs"), ("Qual a próxima tarefa?", "plan"),
                               ("Revise runner/state.py", "review"), ("Como funciona a retomada?", "explain"),
                               ("oi", "explain"), ("", "explain")):
            with self.subTest(text):
                self.assertEqual(chat.choose(text), expected)


if __name__ == "__main__":
    unittest.main()
