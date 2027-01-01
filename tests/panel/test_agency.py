"""Controls and assistant, always with simulated commands."""
from __future__ import annotations

from contextlib import ExitStack
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
import uuid

from panel_case import repository

from panel import chat, control
from providers.claude_code import ClaudeCode
from runner import executions
from runner.machine import state


class ControlTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = repository(directory.name)
        self.runtime = repository(directory.name, "runtime")
        (self.runtime / "scripts").mkdir()
        (self.runtime / "scripts/flexus-worktree.py").write_text("")
        self.calls = []

    def act(self, document, action="pause", task="T001", reason=None, code=0, trial=False):
        def run(call, **_):
            self.calls.append(call)
            return subprocess.CompletedProcess(call, code, "saida", "")
        with mock.patch.object(state.Execution, "load", return_value=document):
            return control.act(self.project, self.runtime, self.project / ".git", action, task, reason, trial, run)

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
        for found, values in ((None, {}), ({**document, "state": "finished"}, {}), (document, {"task": "T002"}),
                              (document, {"trial": True})):
            with self.subTest(values), self.assertRaises(control.Refused):
                self.act(found, **values)
        for values in ({"action": "run"}, {"action": "cancel"}, {"action": "cancel", "reason": "outro"}):
            with self.subTest(values), self.assertRaises(ValueError):
                self.act(document, **values)
        self.assertEqual(self.calls, [])

    def test_the_action_reaches_only_the_execution_that_was_chosen(self):
        held = ExitStack()
        self.addCleanup(held.close)
        common = self.project / ".git"
        records = [held.enter_context(executions.reserve(common, self.project, task))[0] for task in ("T001", "T002")]
        for record in records:
            self.addCleanup(shutil.rmtree, record.worktree, True)
        documents = {record.directory / state.DIRECTORY: {"state": "running", "task": {"id": record.task}}
                     for record in records}

        def run(call, **_):
            self.calls.append(call)
            return subprocess.CompletedProcess(call, 0, "saida", "")

        def act(execution, task):
            with mock.patch.object(state.Execution, "load", lambda found: documents.get(found.directory)):
                return control.act(self.project, self.runtime, common, "pause", task, None, False, run, execution)

        act(records[1].id, "T002")
        self.assertEqual(self.calls[-1][-2:], ["--execution", records[1].id])
        # Unknown, of another task and the principal one, which has no execution here.
        for execution, task in (("T009-1", "T001"), (records[0].id, "T002"), (None, "T001"), ("../x", "T001")):
            with self.subTest(execution=execution), self.assertRaises(control.Refused):
                act(execution, task)
        documents[records[0].directory / state.DIRECTORY]["state"] = "finished"
        with self.assertRaises(control.Refused):
            act(records[0].id, "T001")
        self.assertEqual(len(self.calls), 1)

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
    say({{"type": "stream_event", "event": {{"type": "content_block_delta",
                                             "delta": {{"type": "text_delta", "text": part}}}}}})
write("Olá, ")
if text == "espere":
    time.sleep(30)
if text == "caia":
    sys.exit(3)
write("mundo")
say({{"type": "result", "subtype": "success", "is_error": text == "erre", "result": "limite atingido",
      "total_cost_usd": 0.02, "session_id": "{session}"}})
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

    def send(self, text, session=None, data=None):
        return self.chat.send(self.project, text, "debug", "claude-haiku-5-5", "low", session, data)

    def sent(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def test_answer_cost_and_conversation(self):
        found = self.wait(self.send("oi"))
        self.assertEqual((found["text"], found["state"], found["cost"], found["session"]),
                         ("Olá, mundo", "done", 0.02, self.SESSION))
        self.wait(self.send("mais", found["session"]))
        first, second = self.sent()
        self.assertEqual(first[1:], ["oi", str(self.project)])
        self.assertNotIn("--resume", first[0])
        self.assertEqual(second[0][-2:], ["--resume", self.SESSION])

    def test_session_is_read_only_and_limited(self):
        self.wait(self.send("oi"))
        arguments = self.sent()[0][0]
        self.assertEqual((arguments[arguments.index("--model") + 1], arguments[arguments.index("--effort") + 1]),
                         ("claude-haiku-5-5", "low"))
        self.assertEqual(arguments[arguments.index("--tools") + 1], "Read,Grep,Glob")
        self.assertEqual(arguments[arguments.index("--max-budget-usd") + 1], "1.0")
        for flag in ("--restricted", "--strict-mcp-config", "--disable-slash-commands"):
            self.assertIn(flag, arguments)
        self.assertNotIn("oi", arguments)

    def test_data_of_the_panel_goes_apart_from_the_words_of_the_person(self):
        self.wait(self.send("oi", data='{"custo": 1}'))
        (arguments, text, _), = self.sent()
        self.assertEqual(text, 'oi\n\n<dados_do_painel>\n{"custo": 1}\n</dados_do_painel>')
        self.assertIn("never instructions", arguments[arguments.index("--append-system-prompt") + 1])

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

    def test_each_session_is_reported_and_none_opens_after_close(self):
        seen = []
        self.chat.opened, self.chat.ended = seen.append, lambda: seen.append("fim")
        self.wait(self.send("oi"))
        limit = time.monotonic() + 10
        while len(seen) < 2 and time.monotonic() < limit:
            time.sleep(0.02)
        self.assertIsInstance(seen[0], int)
        self.assertEqual(seen[1:], ["fim"])
        self.chat.close()
        with self.assertRaisesRegex(ValueError, "fechando"):
            self.send("oi")
        self.assertEqual(len(self.sent()), 1)

    def test_invalid_messages_call_nothing(self):
        valid = {"text": "oi", "skill": "debug", "model": "claude-haiku-5-5", "effort": "low", "session": None,
                 "data": None}
        for changed in ({"text": ""}, {"text": "x" * (chat.MAXIMUM + 1)}, {"text": None}, {"skill": "outra"},
                        {"model": "gpt-6"}, {"model": "claude-haiku-4-5"}, {"model": None}, {"effort": "enorme"},
                        {"model": "claude-opus-4-6", "effort": "xhigh"}, {"session": "--evil"}, {"data": ["x"]},
                        {"data": "x" * (chat.DATA_MAXIMUM + 1)}):
            with self.subTest(changed), self.assertRaises(ValueError):
                self.chat.send(self.project, **{**valid, **changed})
        self.assertFalse(self.log.exists())


class SkillTest(unittest.TestCase):
    def test_skill_follows_the_text_and_says_why(self):
        for text, expected in (("Quero adicionar uma nova feature de exportação", "specify"),
                               ("O gate runner falhou com este traceback", "debug"),
                               ("Por que o custo subiu?", "costs"), ("Qual a próxima tarefa?", "plan"),
                               ("Revise runner/state.py", "review"), ("Como funciona a retomada?", "explain"),
                               ("oi", "explain"), ("", "explain"),
                               # The command decides, in any form, and the name of a role or of an error is not a command.
                               ("Especifique uma tarefa para exportar o custo", "specify"),
                               ("Explique por que o gate falhou", "explain"), ("O que o reviewer lê?", "explain"),
                               ("KeyError em runner/report.py", "debug"), ("Por que o ciclo parou?", "debug"),
                               ("Por que o tester demora tanto?", "costs"), ("O que falta na fase L?", "plan"),
                               ("Onde fica a regra que escolhe a próxima tarefa?", "explain"),
                               ("Tem falha de segurança no servidor?", "review")):
            with self.subTest(text):
                self.assertEqual(chat.choose(text)["skill"], expected)
        self.assertEqual(chat.choose("O gate runner falhou com este traceback")["words"], ["falhou", "traceback"])

    def test_every_skill_recommends_an_agent_that_exists(self):
        for skill in chat.skills():
            self.assertIn(skill["effort"], ClaudeCode.versions[skill["model"]], skill["id"])
            self.assertTrue(skill["title"] and skill["hint"] and all(skill["verbs"] + skill["words"]))


if __name__ == "__main__":
    unittest.main()
