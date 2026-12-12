"""Claude Code sessions through `claude --print` with JSON events."""
from __future__ import annotations

import json
import os
from pathlib import Path

from .contract import Harness, HarnessError, Transcript

PERMISSION_MODE = "auto"
# Auto mode would otherwise accept a push to the working repository.
SETTINGS = {
    "sandbox": {"enabled": True, "failIfUnavailable": True},
    "permissions": {"deny": ["Bash(git push)", "Bash(git push *)"]},
}
# Identity of a supervising Claude Code session. Provider and credential variables are kept.
SUPERVISOR_VARIABLES = frozenset({
    "CLAUDECODE", "CLAUDE_AGENT_SDK_VERSION", "CLAUDE_CODE_CHILD_NOTES_DIR", "CLAUDE_CODE_CHILD_SESSION",
    "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_EXECPATH", "CLAUDE_CODE_MESSAGING_SOCKET",
    "CLAUDE_CODE_MESSAGING_TOKEN", "CLAUDE_CODE_SESSION_ATTENDED", "CLAUDE_CODE_SESSION_ID",
    "CLAUDE_EFFORT", "CLAUDE_PID",
})
# It would override --effort, so the recorded effort would not be the one in use.
EFFORT_VARIABLE = "CLAUDE_CODE_EFFORT_LEVEL"


class ClaudeTranscript(Transcript):
    def read(self, event: dict) -> None:
        kind = event.get("type")
        if kind == "system" and event.get("subtype") == "init":
            self._verify(event)
            self.start(event["session_id"])
        elif kind == "assistant" and event.get("parent_tool_use_id") is None:
            for block in event["message"]["content"]:
                if block["type"] == "text":
                    self.report("message", block["text"])
        elif kind == "result":
            # API failures arrive as subtype "success" with is_error set.
            self.completed = event["subtype"] == "success" and not event["is_error"]
            causes = (event["subtype"] if event["subtype"] != "success" else None, event.get("result"))
            self.error = None if self.completed else ": ".join(filter(None, causes))
            usage = event["modelUsage"].values()
            cached = sum(item["cacheReadInputTokens"] for item in usage)
            self.metrics = {"cost_usd": event["total_cost_usd"], "denials": len(event["permission_denials"])}
            if usage:
                self.metrics.update(
                    input_tokens=cached + sum(item["inputTokens"] + item["cacheCreationInputTokens"] for item in usage),
                    cached_input_tokens=cached, output_tokens=sum(item["outputTokens"] for item in usage))

    def _verify(self, event: dict) -> None:
        # The CLI falls back to Manual mode, without failing, when auto mode is unavailable.
        for label, actual, expected in (("modo de permissão", event["permissionMode"], PERMISSION_MODE),
                                        ("modelo", event["model"], self.model),
                                        ("diretório", Path(event["cwd"]).resolve(), self.cwd.resolve())):
            if actual != expected:
                raise HarnessError(f"Claude Code iniciou com {label} {actual} em vez de {expected}. Sessão encerrada.")


class ClaudeCode(Harness):
    name = "claude-code"
    label = "Claude Code"
    executable = "claude"
    help_command = ("--help",)
    capabilities = ("--print", "--output-format", '"stream-json"', "--verbose", "--model", "--permission-mode",
                    '"auto"', "--permission-prompts", "--strict-mcp-config", "--settings", "--effort")
    models = {"frontier": "claude-fable-5-2", "reasoning": "claude-opus-5-5", "coding": "claude-sonnet-5-5",
              "efficient": "claude-haiku-5-5"}
    transcript = ClaudeTranscript

    def command(self, model: str, effort: str | None = None) -> list[str]:
        return ["claude", "--print", "--output-format", "stream-json", "--verbose", "--model", model,
                "--permission-mode", PERMISSION_MODE, "--permission-prompts", "none", "--strict-mcp-config",
                "--settings", json.dumps(SETTINGS), *(("--effort", effort) if effort else ())]

    def environment(self) -> dict[str, str]:
        return {name: value for name, value in os.environ.items()
                if name not in SUPERVISOR_VARIABLES and name != EFFORT_VARIABLE}
