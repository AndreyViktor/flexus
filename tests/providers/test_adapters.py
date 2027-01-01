"""Exercise the harness adapters with simulated CLIs in real subprocesses.

Event samples follow the output of codex-cli 0.166.0 and Claude Code 2.1.345 against a local fake API.
"""
import dataclasses
import datetime
import json
import subprocess
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from flexus_config.configuration import resolve_config
from providers import HARNESSES, HarnessError, resolve_agent, resolve_agents
from providers.contract import CONFIGURATION
from runner.records.prices import load_table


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
    if isinstance(event, dict) and "write" in event:
        # Gives the adapter time to read the result before the change.
        import time
        time.sleep(0.5)
        Path(event["write"]).write_text(event["text"])
        continue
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
NOW = datetime.datetime(2026, 12, 12, 6, 29, tzinfo=datetime.timezone.utc)
RENEWS = "2026-12-12T08:10:00Z"
# Values that Claude Code 2.1.345 recorded at NOW, when a real session reached the limit.
REAL_LIMIT = {"status": "rejected", "resetsAt": 1797063000, "rateLimitType": "five_hour", "overageStatus": "rejected",
              "overageDisabledReason": "org_level_disabled", "isUsingOverage": False}
USAGE_LIMIT = "You\u2019ve hit your usage limit."


def claude_error(category):
    return {"type": "assistant", "parent_tool_use_id": None, "is_api_error_message": True, "error": category,
            "message": {"content": [{"type": "text", "text": "falha"}]}}


def claude_limit(**changes):
    return {"type": "rate_limit_event", "rate_limit_info": {**REAL_LIMIT, **changes}}


# Text that Claude Code 2.1.346 printed on 2026-12-25 when the model needed usage credits.
CREDIT_TEXT = ("Fable 5.2 requires usage credits. Switch to another model, or manage usage credits at "
               "https://claude.ai/settings/usage?from=cc_cli_limit_message, to continue.")
CREDIT_RENEWS_AT = 1798761600


def credit_error(text=CREDIT_TEXT):
    return {"type": "assistant", "parent_tool_use_id": None, "is_api_error_message": True, "error": "rate_limit",
            "message": {"content": [{"type": "text", "text": text}]}}


def claude_failure(*events, **result):
    return [claude_init(), *events, claude_result(**{"is_error": True, "result": "falha", "permission_denials": [], **result})]


def codex_failure(message, *events):
    return [CODEX_EVENTS[0], *events, {"type": "error", "message": message},
            {"type": "turn.failed", "error": {"message": message}}]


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

    def failure(self, name, events, **options):
        self.scenario(name, events, **{"code": 1, **options})
        with patch("providers.contract.now", return_value=NOW), self.assertRaises(HarnessError) as raised:
            self.launch(name)
        return raised.exception

    def assertInterruption(self, name, events, cause, renews_at=None, limit=None, **options):
        error = self.failure(name, events, **options)
        self.assertEqual((error.cause, error.renews_at, error.limit), (cause, renews_at, limit))
        return error

    def local_zone(self, name):
        """Codex writes local times, so the zone cannot depend on the machine."""
        environment = patch.dict(os.environ, TZ=name)
        environment.start()
        time.tzset()
        self.addCleanup(time.tzset)
        self.addCleanup(environment.stop)

    def test_claude_failures_are_classified_by_structured_fields(self):
        real = self.assertInterruption("claude-code", claude_failure(claude_error("rate_limit"), claude_limit()),
                                       "quota", RENEWS, "five_hour")
        self.assertIs(real.overage, False)
        for events, expected in (
            ([claude_limit(), claude_error("rate_limit")], ("quota", RENEWS, "five_hour")),
            ([claude_limit()], ("quota", RENEWS, "five_hour")),
            ([claude_error("rate_limit")], ("quota",)),
            ([claude_error("rate_limit"), claude_limit(status="allowed")], ("quota",)),
            *(([claude_error("rate_limit"), claude_limit(resetsAt=value)], ("quota", None, "five_hour"))
              for value in (None, True, "1797063000", 1797063000000, float("inf"), NOW.timestamp(), [])),
            *(([claude_error("rate_limit"), claude_limit(rateLimitType=value)], ("quota", RENEWS))
              for value in ("segredo-ficticio-123", None, ["five_hour"])),
            *(([claude_error("rate_limit"), {"type": "rate_limit_event", "rate_limit_info": value}], ("quota",))
              for value in (None, "texto")),
            *(([claude_error(value)], ("provider",)) for value in ("overloaded", "server_error")),
            ([claude_error("model_not_found")], ("model_access",)),
            *(([claude_error(value)], ("configuration",)) for value in (
                "authentication_failed", "oauth_org_not_allowed", "cloud_credential_error",
                "account_on_hold", "verification_required", "billing_error")),
            *(([claude_error(value), claude_limit()], ("unknown",)) for value in ("new_category", None, ["rate_limit"])),
            ([], ("unknown",)),
        ):
            with self.subTest(events=events):
                self.assertInterruption("claude-code", claude_failure(*events), *expected)

    def test_model_without_usage_credits_is_model_access_not_quota(self):
        # Observed on 2026-12-25: the limit renews on 2027-01-01, but the model is what needs credits.
        self.assertInterruption("claude-code", claude_failure(credit_error(), claude_limit(resetsAt=CREDIT_RENEWS_AT),
                                                              result=CREDIT_TEXT), "model_access")
        self.assertInterruption("claude-code", claude_failure(credit_error(), result=CREDIT_TEXT), "model_access")
        self.assertInterruption("claude-code", claude_failure(claude_error("rate_limit"), claude_limit(
            resetsAt=CREDIT_RENEWS_AT)), "quota", "2027-01-01T00:00:00Z", "five_hour")

    def test_each_structured_sign_of_missing_credits_is_enough(self):
        for events in (
            *([{**claude_error("rate_limit"), "api_error": value}]
              for value in ("model_requires_usage_credits", "long_context_credits_required")),
            [claude_error("rate_limit"), claude_limit(errorCode="credits_required")],
            [claude_limit(errorCode="credits_required"), claude_error("rate_limit")],
            [claude_limit(), credit_error()],
        ):
            with self.subTest(events=events):
                self.assertInterruption("claude-code", claude_failure(*events), "model_access")
        answer = {"type": "assistant", "parent_tool_use_id": None, "message": {"content": []}}
        self.assertInterruption("claude-code", claude_failure(credit_error(), answer, claude_error("overloaded")),
                                "provider")

    def test_codex_failures_are_classified_by_the_start_of_the_error(self):
        self.local_zone("America/Sao_Paulo")
        for message, expected in (
            (f"{USAGE_LIMIT} Upgrade to Plus, or try again at 5:10 AM.", ("quota", RENEWS)),
            ("You've hit your usage limit for gpt. Switch to another model now, or try again at 5:10 AM.", ("quota", RENEWS)),
            (f"{USAGE_LIMIT} Try later, or try again at Dec 13th, 2026 12:05 AM.", ("quota", "2026-12-13T03:05:00Z")),
            (USAGE_LIMIT, ("quota",)),
            (f"{USAGE_LIMIT} try again at 3:10 AM.", ("quota",)),
            (f"{USAGE_LIMIT} try again at 13:75 PM.", ("quota",)),
            (f"{USAGE_LIMIT} try again at Foo 13th, 2026 5:10 AM.", ("quota",)),
            ("Selected model is at capacity. Please try a different model.", ("provider",)),
            ("We\u2019re currently experiencing high demand, which may cause temporary errors.", ("provider",)),
            ("Connection failed: error sending request", ("provider",)),
            ("stream disconnected before completion: error sending request", ("provider",)),
            ("exceeded retry limit, last status: 429 Too Many Requests", ("provider",)),
            ("unexpected status 503 Service Unavailable: x", ("provider",)),
            ("exceeded retry limit, last status: 401 Unauthorized", ("configuration",)),
            ("unexpected status 401 Unauthorized: x", ("configuration",)),
            ("unexpected status 403 Forbidden: x", ("configuration",)),
            ("Missing environment variable: `OPENAI_API_KEY`.", ("configuration",)),
            ("The model `x` does not exist or you do not have access to it.", ("model_access",)),
            ("The 'x' model is not supported when using Codex with a ChatGPT account.", ("model_access",)),
            ("Quota exceeded. Check your plan and billing details.", ("configuration",)),
            (f"O comando respondeu: {USAGE_LIMIT}", ("unknown",)),
            ("Reconnecting... 1/5", ("unknown",)),
            ("mensagem nova", ("unknown",)),
        ):
            with self.subTest(message=message):
                self.assertInterruption("codex", codex_failure(message), *expected)

    def test_text_outside_the_final_error_never_changes_the_cause(self):
        item = lambda **fields: {"type": "item.completed", "item": fields}
        for events in (
            codex_failure("outra falha", item(type="agent_message", text=USAGE_LIMIT),
                          item(type="command_execution", aggregated_output=USAGE_LIMIT),
                          item(type="error", message=USAGE_LIMIT)),
            [CODEX_EVENTS[0], {"type": "error", "message": USAGE_LIMIT}, item(type="agent_message", text="voltou")],
            [CODEX_EVENTS[0], {"type": "error", "message": USAGE_LIMIT}, CODEX_EVENTS[-1]],
        ):
            with self.subTest(events=events):
                self.assertInterruption("codex", events, "unknown", stderr=USAGE_LIMIT)
        answer = {"type": "assistant", "parent_tool_use_id": None,
                  "message": {"content": [{"type": "text", "text": "You've hit your 5-hour limit"}]}}
        for events in (
            claude_failure(answer, result="You've hit your 5-hour limit"),
            claude_failure(claude_error("rate_limit"), claude_limit(), answer),
            claude_failure(claude_error("rate_limit"), claude_limit(), subtype="error_max_turns"),
            claude_failure(claude_error("rate_limit"), claude_limit(), is_error=False),
            claude_failure({**claude_error("rate_limit"), "parent_tool_use_id": "sub"}),
        ):
            with self.subTest(events=events):
                self.assertInterruption("claude-code", events, "unknown", stderr="You've hit your 5-hour limit")

    def test_failures_of_the_contract_itself_have_a_cause(self):
        for changes, cause in (({"permissionMode": "default"}, "security"), ({"cwd": "/"}, "security"),
                               ({"model": "claude-x"}, "configuration"),
                               ({"model": "claude-x", "permissionMode": "default"}, "security")):
            self.assertInterruption("claude-code", [claude_init(**changes)], cause)
        self.assertInterruption("codex", [{"type": "thread.started"}], "unknown")
        self.assertInterruption("claude-code", [{"type": "result"}], "unknown")
        self.scenario("codex", help="")
        for action in (HARNESSES["codex"].check, lambda: resolve_agent(resolve_config(self.project), "developer", None)):
            with self.assertRaises(HarnessError) as raised:
                action()
            self.assertEqual(raised.exception.cause, "configuration")
        with patch.dict(os.environ, PATH=""):
            self.assertInterruption("codex", [], "configuration")

    def test_paid_overage_is_reported_by_finished_and_failed_sessions(self):
        notice = lambda **info: {"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", **info}}
        for events, expected in (
            ([], None), ([notice()], None), ([notice(isUsingOverage="true")], None),
            ([notice(isUsingOverage=False)], False), ([notice(overageStatus="allowed", isUsingOverage=False)], False),
            ([notice(isUsingOverage=True)], True), ([notice(overageInUse=True)], True),
            ([notice(isUsingOverage=True), notice(isUsingOverage=False)], True),
            # A refused limit does not fail a session that finished with paid usage.
            ([claude_limit(isUsingOverage=True)], True),
        ):
            with self.subTest(events=events):
                self.scenario("claude-code", [claude_init(), *events, claude_result()])
                self.assertIs(self.launch("claude-code").overage, expected)
                self.assertIs(self.failure("claude-code", claude_failure(*events)).overage, expected)
        self.scenario("codex")
        self.assertIsNone(self.launch("codex").overage)

    def test_paid_overage_notifies_on_the_first_signal_before_the_result(self):
        notice = lambda **info: {"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", **info}}
        message = CLAUDE_EVENTS[-2]
        for signals, expected in (
                ([notice(overageStatus="allowed"), notice(isUsingOverage="true"), notice(isUsingOverage=False)],
                 (False, [])),
                ([notice(isUsingOverage=True), notice(overageInUse=True), notice(isUsingOverage=False)],
                 (True, [("overage", "")]))):
            with self.subTest(signals=signals):
                reported = []
                self.scenario("claude-code", [claude_init(), *signals, message, claude_result(total_cost_usd=1.25)])
                session = self.launch("claude-code", reported)
                self.assertEqual(session.metrics.cost_usd, 1.25)
                self.assertIs(session.overage, expected[0])
                self.assertEqual(reported, [("started", session.id), *expected[1], ("message", "feito")])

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

    def test_tool_output_counts_the_characters_of_each_class_in_the_main_session(self):
        self.scenario("claude-code", [
            claude_init(),
            {"type": "assistant", "parent_tool_use_id": None, "message": {"content": [
                {"type": "tool_use", "id": "read-1", "name": "Read", "input": {"file_path": "$CWD/a.md"}},
                {"type": "tool_use", "id": "git-1", "name": "Bash", "input": {"command": "git status"}}]}},
            {"type": "user", "parent_tool_use_id": None, "message": {"content": [
                {"type": "tool_result", "tool_use_id": "read-1", "content": "abcd"},
                {"type": "tool_result", "tool_use_id": "git-1", "content": "xy"}]}},
            claude_result(),
        ])
        metrics = self.launch("claude-code").metrics
        self.assertEqual((metrics.tool_output["read"], metrics.tool_output["git"]),
                         ({"calls": 1, "chars": 4}, {"calls": 1, "chars": 2}))

    def tracked(self, files, ignored=()):
        def git(*args):
            subprocess.run(["git", *args], cwd=self.project, check=True, capture_output=True)
        git("init", "-q")
        (self.project / ".gitignore").write_text("".join(f"{name}\n" for name in ignored))
        for name, text in files.items():
            (self.project / name).write_text(text)
        git("add", ".gitignore", *(name for name in files if name not in ignored))

    def blob(self, name):
        return subprocess.run(["git", "hash-object", "--no-filters", name], cwd=self.project, check=True,
                              capture_output=True, text=True).stdout.strip()

    def test_claude_tool_output_by_class_ignores_subagents(self):
        calls = [("r", "Read", {"file_path": "x"}), ("g", "Grep", {"pattern": "a"}), ("o", "Glob", {"pattern": "*"}),
                 ("s", "Bash", {"command": "git status"}),
                 ("t", "Bash", {"command": ".venv/bin/python -m runner.gates --stage task"}),
                 ("p", "Bash", {"command": "cd sub && pytest -q"}), ("e", "Edit", {"file_path": "x"}),
                 ("a", "Agent", {"prompt": "p"}), ("u", "Bash", {"command": "make-magic now"})]
        self.scenario("claude-code", [
            claude_init(),
            {"type": "assistant", "parent_tool_use_id": None, "message": {"content": [
                {"type": "tool_use", "id": identity, "name": name, "input": arguments}
                for identity, name, arguments in calls]}},
            {"type": "assistant", "parent_tool_use_id": "a", "message": {"content": [
                {"type": "tool_use", "id": "sub", "name": "Read", "input": {"file_path": "x"}}]}},
            {"type": "user", "parent_tool_use_id": "a", "message": {"content": [
                {"type": "tool_result", "tool_use_id": "sub", "content": "subagente"}]}},
            {"type": "user", "parent_tool_use_id": None, "message": {"content": [
                {"type": "tool_result", "tool_use_id": identity, "content": [{"type": "text", "text": "x" * size}]}
                for size, (identity, *_) in enumerate(calls, 1)]}},
            claude_result(),
        ])
        self.assertEqual(self.launch("claude-code").metrics.tool_output, {
            "read": {"calls": 1, "chars": 1}, "search": {"calls": 2, "chars": 5}, "git": {"calls": 1, "chars": 4},
            "test": {"calls": 2, "chars": 11}, "edit": {"calls": 1, "chars": 7}, "other": {"calls": 2, "chars": 17}})

    def test_codex_tool_output_by_class(self):
        def command(text, output):
            return {"type": "item.completed", "item": {"type": "command_execution", "command": f"/bin/zsh -lc '{text}'",
                                                       "aggregated_output": output, "status": "completed"}}
        self.scenario("codex", [CODEX_EVENTS[0], command("cat a.md", "abc"), command("rg foo", "ab"),
                                command("git diff", "abcd"), command("python -m pytest", "a"),
                                command("frobnicate", "abcde"),
                                {"type": "item.started", "item": {"type": "command_execution", "command": "cat a"}},
                                {"type": "item.completed", "item": {"type": "file_change", "changes": []}},
                                *CODEX_EVENTS[2:]])
        self.assertEqual(self.launch("codex").metrics.tool_output, {
            "read": {"calls": 1, "chars": 3}, "search": {"calls": 1, "chars": 2}, "git": {"calls": 1, "chars": 4},
            "test": {"calls": 1, "chars": 1}, "other": {"calls": 1, "chars": 5}, "edit": {"calls": 1, "chars": 0}})

    def test_session_without_tools_records_empty_maps(self):
        for name in HARNESSES:
            with self.subTest(harness=name):
                self.scenario(name)
                metrics = self.launch(name).metrics
                self.assertEqual((metrics.tool_output, metrics.reads, metrics.read_lines), ({}, {}, {}))

    def test_repeated_reads_of_a_tracked_file_keep_each_blob(self):
        self.tracked({"a.md": "um\n"})
        first = self.blob("a.md")
        def read(identity, name, arguments):
            return [{"type": "assistant", "parent_tool_use_id": None, "message": {"content": [
                        {"type": "tool_use", "id": identity, "name": name, "input": arguments}]}},
                    {"type": "user", "parent_tool_use_id": None, "message": {"content": [
                        {"type": "tool_result", "tool_use_id": identity, "content": "texto"}]}}]
        self.scenario("claude-code", [claude_init(), *read("1", "Read", {"file_path": "$CWD/a.md"}),
                                      {"write": str(self.project / "a.md"), "text": "dois\n"},
                                      *read("2", "Bash", {"command": "cat a.md"}), claude_result()])
        metrics = self.launch("claude-code").metrics
        self.assertEqual(metrics.reads, {"a.md": [first, self.blob("a.md")]})
        self.assertNotEqual(first, self.blob("a.md"))

    def test_only_tracked_paths_are_kept_without_text_or_commands(self):
        secret = "segredo-ficticio-123"
        self.tracked({"a.md": "rastreado\n", ".env": f"KEY={secret}\n", "solto.md": "x\n"}, ignored=(".env", "solto.md"))
        outside = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False)
        outside.write("fora")
        outside.close()
        self.addCleanup(os.unlink, outside.name)
        command = f'cat .env solto.md {outside.name} "$CWD/a.md" # {secret}'
        claude = [claude_init(),
                  {"type": "assistant", "parent_tool_use_id": None, "message": {"content": [
                      {"type": "tool_use", "id": "1", "name": "Bash", "input": {"command": command}},
                      {"type": "tool_use", "id": "2", "name": "Read", "input": {"file_path": outside.name}}]}},
                  {"type": "user", "parent_tool_use_id": None, "message": {"content": [
                      {"type": "tool_result", "tool_use_id": "1", "content": f"KEY={secret}"},
                      {"type": "tool_result", "tool_use_id": "2", "content": "fora"}]}},
                  claude_result()]
        codex = [CODEX_EVENTS[0], {"type": "item.completed", "item": {
                     "type": "command_execution", "command": f"/bin/zsh -lc '{command}'",
                     "aggregated_output": f"KEY={secret}", "status": "completed"}}, *CODEX_EVENTS[2:]]
        for name, events in (("claude-code", claude), ("codex", codex)):
            with self.subTest(harness=name):
                self.scenario(name, events)
                metrics = self.launch(name).metrics
                self.assertEqual((metrics.reads, list(metrics.read_lines)), ({"a.md": [self.blob("a.md")]}, ["a.md"]))
                text = json.dumps(dataclasses.asdict(metrics))
                for forbidden in (secret, ".env", "solto", outside.name, "rastreado", "cat "):
                    self.assertNotIn(forbidden, text)

    def test_tokens_are_split_by_category_and_by_model(self):
        usage = {"claude-opus-5-5": {"inputTokens": 10, "cacheReadInputTokens": 4, "cacheCreationInputTokens": 3,
                                     "outputTokens": 2},
                 "claude-haiku-5-5": {"inputTokens": 5, "cacheReadInputTokens": 1, "cacheCreationInputTokens": 6,
                                      "outputTokens": 7},
                 "modelo com espaço": {"inputTokens": 1, "cacheReadInputTokens": 0, "cacheCreationInputTokens": 0,
                                       "outputTokens": 0}}
        cache = {"ephemeral_5m_input_tokens": 8, "ephemeral_1h_input_tokens": 1}
        self.scenario("claude-code", [claude_init(), claude_result(modelUsage=usage, usage={"cache_creation": cache})])
        session = self.launch("claude-code")
        metrics = session.metrics
        self.assertEqual(session.observed_model, "claude-opus-5-5")
        self.assertEqual(metrics.models, {
            "claude-opus-5-5": {"uncached_input_tokens": 10, "cache_write_tokens": 3, "cache_read_tokens": 4,
                                "output_tokens": 2},
            "claude-haiku-5-5": {"uncached_input_tokens": 5, "cache_write_tokens": 6, "cache_read_tokens": 1,
                                 "output_tokens": 7}})
        self.assertEqual((metrics.uncached_input_tokens, metrics.cache_write_tokens, metrics.cache_read_tokens,
                          metrics.output_tokens), (16, 9, 5, 9))
        self.assertEqual((metrics.input_tokens, metrics.cached_input_tokens), (30, 5))
        self.assertEqual((metrics.cache_write_5m_tokens, metrics.cache_write_1h_tokens), (8, 1))
        self.scenario("claude-code")
        metrics = self.launch("claude-code").metrics
        self.assertEqual((metrics.cache_write_5m_tokens, metrics.cache_write_1h_tokens), (None, None))
        self.scenario("codex")
        session = self.launch("codex")
        metrics = session.metrics
        self.assertIsNone(session.observed_model)
        self.assertEqual((metrics.uncached_input_tokens, metrics.cache_read_tokens), (13, 4))
        self.assertEqual((metrics.cache_write_tokens, metrics.cache_write_5m_tokens, metrics.cache_write_1h_tokens,
                          metrics.models), (None, None, None, None))

    def test_calls_and_context_count_each_message_once(self):
        usage = {"input_tokens": 10, "cache_creation_input_tokens": 3, "cache_read_input_tokens": 4, "output_tokens": 2}
        later = {"input_tokens": 20, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 30, "output_tokens": 5}
        message = {"model": "claude-opus-5-5", "parent_tool_use_id": None}
        events = [claude_init(),
                  {**message, "type": "assistant", "message": {"id": "msg-1", "usage": usage, "content": [
                      {"type": "text", "text": "primeiro"}]}},
                  {**message, "type": "assistant", "message": {"id": "msg-1", "usage": usage, "content": [
                      {"type": "text", "text": "segundo"}]}},
                  {**message, "type": "assistant", "message": {"id": "msg-2", "usage": later, "content": [
                      {"type": "text", "text": "terceiro"}]}},
                  claude_error("rate_limit"),
                  claude_result()]
        self.scenario("claude-code", events)
        metrics = self.launch("claude-code").metrics
        self.assertEqual(metrics.calls, 2)
        self.assertEqual(metrics.initial_context_tokens, 17)
        self.assertEqual(metrics.max_context_tokens, 50)

    def test_harness_total_prevails_and_the_difference_is_recorded(self):
        usage = {"input_tokens": 10, "cache_creation_input_tokens": 3, "cache_read_input_tokens": 4, "output_tokens": 2}
        events = [claude_init(), {"type": "assistant", "parent_tool_use_id": None, "message": {
            "id": "msg-1", "model": "claude-opus-5-5", "usage": usage, "content": []}}]
        self.scenario("claude-code", [*events, claude_result()])
        metrics = self.launch("claude-code").metrics
        self.assertEqual((metrics.partial, metrics.incremental_divergence, metrics.calls), (False, {}, 1))
        larger = claude_result(modelUsage={"claude-opus-5-5": {"inputTokens": 10, "cacheReadInputTokens": 9,
                                                               "cacheCreationInputTokens": 3, "outputTokens": 7}})
        self.scenario("claude-code", [*events, larger])
        metrics = self.launch("claude-code").metrics
        self.assertEqual((metrics.output_tokens, metrics.cache_read_tokens, metrics.partial),
                         (7, 9, False))
        self.assertEqual(metrics.incremental_divergence, {"cache_read_tokens": 5, "output_tokens": 5})

    def test_repeated_message_replaces_its_usage_and_subagents_stay_out_of_context(self):
        small = {"input_tokens": 1, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0, "output_tokens": 1}
        grown = {**small, "output_tokens": 6}
        sub = {"input_tokens": 500, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0, "output_tokens": 3}
        events = [claude_init(),
                  {"type": "assistant", "parent_tool_use_id": None, "message": {
                      "id": "m1", "model": "claude-opus-5-5", "usage": small, "content": []}},
                  {"type": "assistant", "parent_tool_use_id": None, "message": {
                      "id": "m1", "model": "claude-opus-5-5", "usage": grown, "content": []}},
                  {"type": "assistant", "parent_tool_use_id": "tool", "message": {
                      "id": "s1", "model": "claude-haiku-5-5", "usage": sub, "content": []}},
                  claude_limit(), claude_result(subtype="success", is_error=True, modelUsage={}, result="limite")]
        progress = []
        self.scenario("claude-code", events, code=1)
        with self.assertRaises(HarnessError) as raised:
            HARNESSES["claude-code"].launch("prompt", self.project, MODELS["claude-code"], lambda *_: None,
                                            progress=progress.append)
        metrics = raised.exception.metrics
        self.assertEqual((metrics.calls, metrics.output_tokens, metrics.uncached_input_tokens, metrics.input_tokens,
                          metrics.initial_context_tokens, metrics.max_context_tokens, metrics.partial),
                         (2, 9, 501, 501, 1, 1, True))
        self.assertEqual(metrics.models, {
            "claude-opus-5-5": {"uncached_input_tokens": 1, "cache_write_tokens": 0, "cache_read_tokens": 0,
                                "output_tokens": 6},
            "claude-haiku-5-5": {"uncached_input_tokens": 500, "cache_write_tokens": 0, "cache_read_tokens": 0,
                                 "output_tokens": 3}})
        self.assertEqual(metrics.responses, [["claude-opus-5-5", 1, 0, 0, None], ["claude-haiku-5-5", 500, 0, 0, None]])
        self.assertEqual([item.output_tokens for item in progress], [1, 6, 9])
        self.assertTrue(all(item.partial for item in progress))

    def test_without_usage_per_response_the_new_fields_stay_none(self):
        self.scenario("codex")
        metrics = self.launch("codex").metrics
        self.assertEqual((metrics.calls, metrics.initial_context_tokens, metrics.max_context_tokens,
                          metrics.incremental_divergence, metrics.partial, metrics.responses),
                         (None, None, None, None, False, None))
        self.assertIsNotNone(metrics.input_tokens)
        error = self.failure("codex", codex_failure("falhou"))
        self.assertEqual((error.metrics.input_tokens, error.metrics.partial), (None, None))
        self.scenario("claude-code")
        metrics = self.launch("claude-code").metrics
        self.assertEqual((metrics.calls, metrics.max_context_tokens, metrics.incremental_divergence, metrics.partial,
                          metrics.output_tokens), (None, None, None, False, 2))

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
                             {"technical_planner": name, "tester": name, "developer": name, "reviewer": "codex",
                              "second_reviewer": name})
            self.assertEqual(agents["technical_planner"].model, HARNESSES[name].models["reasoning"])
            self.assertEqual(agents["tester"].model, HARNESSES[name].models["coding"])
            self.assertEqual(agents["reviewer"].model, HARNESSES["codex"].models["reasoning"])
        self.assertEqual(config.read_bytes(), before)

    def test_effort_comes_from_the_role_and_is_omitted_by_default(self):
        (self.project / "flexus.yaml").write_text("agents:\n  developer: {effort: high}\n  reviewer: {model: frontier}\n"
                                                     "  second_reviewer: {model: reasoning}\n")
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
                models = [developer.model] if developer.model != reviewer.model else []
                self.assertEqual([item for item in configured["args"] if item not in default["args"]],
                                 [*models, *expected])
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

    def test_profile_resolves_its_own_agents_and_names_the_one_that_fails(self):
        (self.project / "flexus.yaml").write_text(
            "agents:\n  developer: {model: coding}\nworkflows:\n"
            "  standard: {agents: {developer: {provider: codex, model: efficient}}}\n"
            "  lightweight: {agents: {developer: {model: claude-haiku-4-5}}}\n")
        settings = resolve_config(self.project)
        base = {role: resolve_agent(settings, role, "claude-code") for role in settings["agents"]}
        self.assertEqual(resolve_agents(settings, "claude-code"), base)
        own = resolve_agents(settings, "claude-code", "standard")
        self.assertEqual((own["developer"].harness.name, own["developer"].alias), ("codex", "efficient"))
        self.assertEqual({**own, "developer": None}, {**base, "developer": None})
        with self.assertRaisesRegex(HarnessError, r"^workflows\.lightweight\.agents\.developer: .*modo auto") as refused:
            resolve_agents(settings, "claude-code", "lightweight")
        self.assertEqual(refused.exception.cause, CONFIGURATION)

    def developer(self, model, effort=None, harness="claude-code"):
        fields = f"model: {model}" + (f", effort: {effort}" if effort else "")
        (self.project / "flexus.yaml").write_text(f"agents:\n  developer: {{{fields}}}\n")
        return resolve_agent(resolve_config(self.project), "developer", harness)

    def test_explicit_version_reaches_the_command_without_an_alias(self):
        for harness, model in (("claude-code", "claude-opus-5-6"), ("codex", "gpt-6.2-sol")):
            with self.subTest(harness=harness):
                agent = self.developer(model, "low", harness)
                self.assertEqual((agent.harness.name, agent.model, agent.effort, agent.alias),
                                 (harness, model, "low", None))
                command = agent.harness.command(agent.model, agent.effort)
                self.assertEqual(command[command.index("--model") + 1], model)
        self.assertEqual(self.developer("coding").alias, "coding")

    def test_version_released_after_the_catalog_is_accepted(self):
        self.assertNotIn("claude-opus-9-9", HARNESSES["claude-code"].versions)
        self.assertEqual(self.developer("claude-opus-9-9", "max").model, "claude-opus-9-9")

    def test_version_that_the_cli_would_change_in_silence_is_refused(self):
        # docs/evidence/T069.py measures each case with the real CLI.
        for model, effort, harness, message in (
                ("claude-opus-5-6", None, "codex", "não está disponível em codex"),
                ("gpt-6.2-sol", None, "claude-code", "não está disponível em claude-code"),
                ("claude-haiku-4-5", None, "claude-code", "modo auto"),
                ("claude-opus-4-6", "xhigh", "claude-code", "low, medium, high, max"),
                ("claude-sonnet-4-6", "xhigh", "claude-code", "low, medium, high, max")):
            with self.subTest(model=model, harness=harness), self.assertRaisesRegex(HarnessError, message) as refused:
                self.developer(model, effort, harness)
            self.assertEqual(refused.exception.cause, CONFIGURATION)
        self.assertEqual(self.developer("claude-opus-4-6", "max").effort, "max")

    def test_claude_code_aliases_use_the_current_versions(self):
        self.assertEqual(HARNESSES["claude-code"].models, {
            "frontier": "claude-opus-5-6", "reasoning": "claude-opus-5-6", "coding": "claude-opus-5-6",
            "efficient": "claude-haiku-5-5"})
        self.assertEqual(HARNESSES["codex"].models, {
            "frontier": "gpt-6.2-astra", "reasoning": "gpt-6.2-astra", "coding": "gpt-6.2-sol",
            "efficient": "gpt-6-luna"})

    def test_critical_reviews_use_the_harness_pattern_without_project_models(self):
        settings = resolve_config(self.project)
        agents = resolve_agents(settings, "claude-code", "critical")
        self.assertEqual((agents["reviewer"].model, agents["reviewer"].effort), ("claude-opus-5-5", "high"))
        self.assertEqual((agents["second_reviewer"].model, agents["second_reviewer"].effort), ("claude-opus-5-6", "max"))
        (self.project / "flexus.yaml").write_text("agents:\n  reviewer: {model: reasoning}\n")
        agents = resolve_agents(resolve_config(self.project), "claude-code", "critical")
        self.assertEqual(agents["reviewer"].model, "claude-opus-5-6")

    def test_declared_fable_version_is_kept_in_either_review(self):
        for text in ("agents:\n  second_reviewer: {model: claude-fable-5-2}\n",
                     "workflows:\n  critical: {agents: {second_reviewer: {model: claude-fable-5-2}}}\n"):
            with self.subTest(config=text):
                (self.project / "flexus.yaml").write_text(text)
                agents = resolve_agents(resolve_config(self.project), "claude-code", "critical")
                self.assertEqual((agents["second_reviewer"].model, agents["second_reviewer"].effort),
                                 ("claude-fable-5-2", None))
                self.assertEqual(agents["reviewer"].model, "claude-opus-5-5")

    def test_every_version_of_the_catalog_has_a_price_and_covers_the_aliases(self):
        priced = {entry["model"] for entry in load_table()["entries"]}
        catalog = HARNESSES["claude-code"].versions
        self.assertLessEqual(set(HARNESSES["claude-code"].models.values()), set(catalog))
        self.assertEqual({model for model, efforts in catalog.items() if efforts} - priced, set())


class FirstPromptTests(unittest.TestCase):
    """The first prompt of an interactive transcript is the text of its first user line, and nothing else of it."""

    def test_first_prompt_is_the_text_of_the_first_user_line(self):
        from providers import claude_code
        lines = [{"type": "assistant", "message": {"role": "assistant", "content": "resposta"}},
                 {"type": "user", "message": {"role": "user", "content": "### Manifesto\n- item a"}},
                 {"type": "user", "message": {"role": "user", "content": "segundo prompt"}}]
        self.assertEqual(claude_code.first_prompt(lines), "### Manifesto\n- item a")

    def test_first_prompt_reads_text_blocks_of_the_first_user_line(self):
        from providers import claude_code
        lines = [{"type": "user", "message": {"role": "user", "content": [
            {"type": "text", "text": "primeiro bloco"}, {"type": "text", "text": "segundo bloco"}]}}]
        text = claude_code.first_prompt(lines)
        self.assertIn("primeiro bloco", text)
        self.assertIn("segundo bloco", text)


if __name__ == "__main__":
    unittest.main()
