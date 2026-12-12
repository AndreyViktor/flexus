"""Exercise the harness adapters with simulated CLIs in real subprocesses.

Event samples follow the output of codex-cli 0.166.0 and Claude Code 2.1.345 against a local fake API.
"""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from flexus_config.configuration import resolve_config
from providers import HARNESSES, HarnessError, resolve_agent


FAKE_CLI = r"""import json, os, sys
from pathlib import Path
home = Path(os.environ["FAKE_HOME"])
scenario = json.loads((home / "scenario.json").read_text())
if "--help" in sys.argv:
    print(scenario["help"])
    raise SystemExit(scenario.get("help_code", 0))
with (home / "launches.jsonl").open("a") as log:
    print(json.dumps({"args": sys.argv[1:], "cwd": os.getcwd(), "prompt": sys.stdin.read(),
                      "env": dict(os.environ)}), file=log)
number = len((home / "launches.jsonl").read_text().splitlines())
for event in scenario["events"]:
    text = event if isinstance(event, str) else json.dumps(event)
    print(text.replace("$CWD", os.getcwd()).replace("$SESSION", f"session-{number}"), flush=True)
if scenario.get("hang"):
    import time
    time.sleep(60)
print(scenario.get("stderr", ""), file=sys.stderr)
raise SystemExit(scenario.get("code", 0))
"""
CODEX_EVENTS = [
    {"type": "thread.started", "thread_id": "$SESSION"},
    {"type": "item.completed", "item": {"type": "error", "message": "metadata fallback"}},
    {"type": "turn.started"},
    {"type": "error", "message": "Reconnecting... 1/5"},
    {"type": "item.completed", "item": {"type": "agent_message", "text": "feito"}},
    {"type": "turn.completed", "usage": {"input_tokens": 17, "cached_input_tokens": 4, "output_tokens": 2}},
]


def claude_init(**changes):
    return {"type": "system", "subtype": "init", "cwd": "$CWD", "session_id": "$SESSION",
            "model": "claude-opus-5-5", "permissionMode": "auto", **changes}


def claude_result(**changes):
    return {"type": "result", "subtype": "success", "is_error": False, "session_id": "$SESSION", "result": "feito",
            "total_cost_usd": 0.25, "permission_denials": [{"tool_name": "Bash"}],
            "modelUsage": {"claude-opus-5-5": {"inputTokens": 10, "cacheReadInputTokens": 4,
                                               "cacheCreationInputTokens": 3, "outputTokens": 2}}, **changes}


CLAUDE_EVENTS = [
    claude_init(),
    {"type": "assistant", "parent_tool_use_id": "sub", "message": {"content": [{"type": "text", "text": "subagente"}]}},
    {"type": "assistant", "parent_tool_use_id": None, "message": {"content": [{"type": "text", "text": "feito"}]}},
    claude_result(),
]
MODELS = {"codex": "gpt-6.2-astra", "claude-code": "claude-opus-5-5"}
EVENTS = {"codex": CODEX_EVENTS, "claude-code": CLAUDE_EVENTS}


class AdapterTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="flexus-providers-")
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name).resolve()
        self.project = self.home / "projeto dev"
        self.project.mkdir()
        (self.home / "agent.py").write_text(FAKE_CLI)
        for name in ("codex", "claude"):
            script = self.home / name
            script.write_text(f"#!/bin/sh\nexec '{sys.executable}' -B '{self.home / 'agent.py'}' \"$@\"\n")
            script.chmod(0o700)
        environment = patch.dict(os.environ, PATH=f"{self.home}{os.pathsep}{os.environ['PATH']}",
                                 FAKE_HOME=str(self.home))
        environment.start()
        self.addCleanup(environment.stop)

    def scenario(self, name, events=None, **options):
        options.setdefault("help", " ".join(HARNESSES[name].capabilities))
        (self.home / "scenario.json").write_text(json.dumps(
            {"events": EVENTS[name] if events is None else events, **options}))

    def launch(self, name, reported=None):
        report = (lambda kind, text: reported.append((kind, text))) if reported is not None else lambda *_: None
        return HARNESSES[name].launch("prompt único", self.project, MODELS[name], report)

    def launches(self):
        return [json.loads(line) for line in (self.home / "launches.jsonl").read_text().splitlines()]

    def test_each_launch_is_a_new_session_with_stdin_prompt_and_project_cwd(self):
        for name in HARNESSES:
            with self.subTest(harness=name):
                (self.home / "launches.jsonl").unlink(missing_ok=True)
                self.scenario(name)
                sessions = [self.launch(name) for _ in range(2)]
                self.assertNotEqual(sessions[0].id, sessions[1].id)
                for record in self.launches():
                    self.assertEqual(record["cwd"], str(self.project))
                    self.assertEqual(record["prompt"], "prompt único")
                    self.assertIn(MODELS[name], record["args"])
                    for flag in ("resume", "--resume", "--continue", "-c", "-r"):
                        self.assertNotIn(flag, record["args"])

    def test_permissions_use_reviewed_sandbox_without_bypass(self):
        for name in HARNESSES:
            self.scenario(name)
            self.launch(name)
        codex, claude = (record["args"] for record in self.launches())
        self.assertEqual(codex, ["exec", "--approve-for-me", "--json", "--model", MODELS["codex"], "-"])
        self.assertEqual(claude[claude.index("--permission-mode") + 1], "auto")
        self.assertEqual(claude[claude.index("--permission-prompts") + 1], "none")
        self.assertIn("--strict-mcp-config", claude)
        settings = json.loads(claude[claude.index("--settings") + 1])
        self.assertEqual(settings["sandbox"], {"enabled": True, "failIfUnavailable": True})
        self.assertIn("Bash(git push *)", settings["permissions"]["deny"])
        for argument in codex + claude:
            self.assertNotIn("bypass", argument)
            self.assertNotIn("dangerously", argument)

    def test_events_and_metrics_share_one_contract(self):
        for name in HARNESSES:
            with self.subTest(harness=name):
                self.scenario(name)
                reported = []
                session = self.launch(name, reported)
                self.assertEqual([text for kind, text in reported if kind == "message"], ["feito"])
                self.assertEqual(reported[0], ("started", session.id))
                metrics = session.metrics
                self.assertEqual((metrics.input_tokens, metrics.cached_input_tokens, metrics.output_tokens), (17, 4, 2))
                self.assertGreater(metrics.duration_seconds, 0)
                self.assertEqual((metrics.cost_usd, metrics.denials),
                                 (0.25, 1) if name == "claude-code" else (None, None))

    def test_harness_errors_are_reported_with_cause(self):
        cases = [
            ("codex", CODEX_EVENTS[:1] + [{"type": "turn.failed", "error": {"message": "modelo ausente"}}], 1, "modelo ausente"),
            ("codex", [{"type": "error", "message": "401"}], 1, "401"),
            ("codex", CODEX_EVENTS, 7, r"\(7\)"),
            ("codex", CODEX_EVENTS[:-1], 0, "sem confirmar"),
            ("codex", CODEX_EVENTS[1:], 0, "sem confirmar"),
            ("codex", ["isto não é JSON", "[]", {"type": "turn.completed", "usage": None}], 0, "sem confirmar"),
            # The real CLI reports API failures as subtype success with is_error.
            ("claude-code", [claude_init(), claude_result(is_error=True, result="model_not_found")], 1, "model_not_found"),
            ("claude-code", [claude_init(), claude_result(subtype="error_max_turns", is_error=False)], 0, "error_max_turns"),
            ("claude-code", [claude_init()], 0, "sem confirmar"),
            ("claude-code", CLAUDE_EVENTS[1:], 0, "sem confirmar"),
        ]
        for name, events, code, message in cases:
            with self.subTest(harness=name, message=message):
                self.scenario(name, events, code=code)
                with self.assertRaisesRegex(HarnessError, message):
                    self.launch(name)

    def test_declined_codex_items_are_counted_as_denials(self):
        declined = {"type": "item.completed", "item": {"type": "command_execution", "status": "declined"}}
        completed = {"type": "item.completed", "item": {"type": "command_execution", "status": "completed"}}
        self.scenario("codex", CODEX_EVENTS[:-1] + [declined, completed, declined] + CODEX_EVENTS[-1:])
        metrics = self.launch("codex").metrics
        self.assertEqual((metrics.denials, metrics.input_tokens), (2, 17))
        self.scenario("codex", CODEX_EVENTS[:1] + [declined, {"type": "turn.failed", "error": {"message": "recusa"}}], code=1)
        with self.assertRaises(HarnessError) as raised:
            self.launch("codex")
        self.assertEqual(raised.exception.metrics.denials, 1)

    def test_failed_session_keeps_the_metrics_that_it_reported(self):
        for name, events in (("codex", CODEX_EVENTS), ("claude-code", [claude_init(), claude_result(is_error=True)])):
            with self.subTest(harness=name):
                self.scenario(name, events, code=1)
                with self.assertRaises(HarnessError) as raised:
                    self.launch(name)
                metrics = raised.exception.metrics
                self.assertGreater(metrics.duration_seconds, 0)
                self.assertEqual((metrics.input_tokens, metrics.output_tokens), (17, 2))

    def test_metrics_accept_only_reported_numbers(self):
        self.scenario("claude-code", [claude_init(), claude_result(modelUsage={}, total_cost_usd="texto")])
        metrics = self.launch("claude-code").metrics
        self.assertEqual((metrics.input_tokens, metrics.output_tokens, metrics.cost_usd, metrics.denials), (None, None, None, 1))
        self.scenario("codex", CODEX_EVENTS[:-1] + [{"type": "turn.completed", "usage": {"input_tokens": "texto"}}])
        self.assertIsNone(self.launch("codex").metrics.input_tokens)

    def test_stderr_is_reported_and_explains_a_failure_without_events(self):
        reported = []
        self.scenario("codex", stderr="aviso\ndiagnóstico")
        self.launch("codex", reported)
        self.assertIn(("stderr", "aviso\ndiagnóstico"), reported)
        self.scenario("codex", [], stderr="aviso\nsem autenticação", code=1)
        with self.assertRaisesRegex(HarnessError, "informado: sem autenticação$"):
            self.launch("codex")

    def test_claude_session_stops_when_effective_mode_model_or_cwd_differs(self):
        # Claude Code starts in Manual mode, without failing, when auto mode is unavailable.
        for changes, message in (({"permissionMode": "default"}, "permissão"), ({"model": "claude-x"}, "modelo"),
                                 ({"cwd": "/"}, "diretório")):
            with self.subTest(changes=changes):
                self.scenario("claude-code", [claude_init(**changes)], hang=True)
                with self.assertRaisesRegex(HarnessError, message):
                    self.launch("claude-code")

    def test_missing_cli_flags_or_failed_probe_are_refused(self):
        for name, harness in HARNESSES.items():
            for capability in harness.capabilities:
                with self.subTest(harness=name, capability=capability):
                    others = [item for item in harness.capabilities if item != capability]
                    self.scenario(name, help=" ".join(others))
                    with self.assertRaisesRegex(HarnessError, capability):
                        harness.check()
            self.scenario(name, help_code=1)
            with self.assertRaises(HarnessError):
                harness.check()
            self.scenario(name)
            harness.check()
            with patch.dict(os.environ, PATH=""), self.assertRaisesRegex(HarnessError, "PATH"):
                harness.check()
        self.assertFalse((self.home / "launches.jsonl").exists())

    def test_claude_session_does_not_inherit_the_supervisor_session(self):
        self.scenario("claude-code")
        with patch.dict(os.environ, CLAUDECODE="1", CLAUDE_CODE_SESSION_ID="supervisor", CLAUDE_EFFORT="low",
                        CLAUDE_CODE_MESSAGING_TOKEN="x", CLAUDE_CODE_USE_BEDROCK="1"):
            self.launch("claude-code")
        environment = self.launches()[0]["env"]
        for name in ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CLAUDE_EFFORT", "CLAUDE_CODE_MESSAGING_TOKEN"):
            self.assertNotIn(name, environment)
        self.assertEqual(environment["CLAUDE_CODE_USE_BEDROCK"], "1")

    def test_harness_switch_resolves_every_role_without_editing_yaml(self):
        config = self.project / "flexus.yaml"
        config.write_text("agents:\n  reviewer:\n    provider: codex\n  tester:\n    model: coding\n")
        before = config.read_bytes()
        settings = resolve_config(self.project)
        for name in HARNESSES:
            agents = {role: resolve_agent(settings, role, name) for role in settings["agents"]}
            self.assertEqual({role: agent.harness.name for role, agent in agents.items()},
                             {"technical_planner": name, "tester": name, "developer": name, "reviewer": "codex"})
            self.assertEqual(agents["technical_planner"].model, HARNESSES[name].models["reasoning"])
            self.assertEqual(agents["tester"].model, HARNESSES[name].models["coding"])
            self.assertEqual(agents["reviewer"].model, HARNESSES["codex"].models["reasoning"])
        self.assertEqual(config.read_bytes(), before)

    def test_effort_comes_from_the_role_and_is_omitted_by_default(self):
        (self.project / "flexus.yaml").write_text("agents:\n  developer: {effort: high}\n  reviewer: {model: frontier}\n")
        settings = resolve_config(self.project)
        for name, expected in (("codex", ["--config", "model_reasoning_effort=high"]), ("claude-code", ["--effort", "high"])):
            with self.subTest(harness=name), patch.dict(os.environ, CLAUDE_CODE_EFFORT_LEVEL="low"):
                (self.home / "launches.jsonl").unlink(missing_ok=True)
                harness = HARNESSES[name]
                developer, reviewer = (resolve_agent(settings, role, name) for role in ("developer", "reviewer"))
                self.assertEqual((developer.effort, reviewer.effort), ("high", None))
                self.assertEqual(reviewer.model, harness.models["frontier"])
                for agent in (developer, reviewer):
                    self.scenario(name, [claude_init(model=agent.model), claude_result()] if name == "claude-code" else None)
                    harness.launch("prompt", self.project, agent.model, lambda *_: None, agent.effort)
                configured, default = self.launches()
                self.assertEqual([item for item in configured["args"] if item not in default["args"]],
                                 [developer.model, *expected])
        # The last launches belong to Claude Code, whose variable would replace the configured effort.
        self.assertNotIn("CLAUDE_CODE_EFFORT_LEVEL", configured["env"])

    def test_unresolved_harness_or_alias_is_refused_without_fallback(self):
        settings = resolve_config(self.project)
        with self.assertRaisesRegex(HarnessError, "--harness"):
            resolve_agent(settings, "developer", None)
        with self.assertRaisesRegex(HarnessError, "desconhecido"):
            resolve_agent(settings, "developer", "gemini")
        with patch.dict(HARNESSES["codex"].models, clear=True), self.assertRaisesRegex(HarnessError, "coding"):
            resolve_agent(settings, "developer", "codex")


if __name__ == "__main__":
    unittest.main()
