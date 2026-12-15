"""Claude Code sessions through `claude --print` with JSON events."""
from __future__ import annotations

import datetime
import json
import os
from pathlib import Path

from .contract import (CONFIGURATION, PROVIDER, QUOTA, SECURITY, TOKEN_CATEGORIES, UNKNOWN, Harness, HarnessError,
                       Interruption, Transcript, model_name, renewal)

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
# Category of an API error, as the CLI reports it. Any other one is unknown.
CATEGORIES = {
    "rate_limit": QUOTA, "overloaded": PROVIDER, "server_error": PROVIDER,
    **dict.fromkeys(("model_not_found", "authentication_failed", "oauth_org_not_allowed", "cloud_credential_error",
                     "account_on_hold", "verification_required", "billing_error"), CONFIGURATION)}
# Fields of the usage of one response, in the order of TOKEN_CATEGORIES.
USAGE = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")
LIMITS = ("five_hour", "seven_day", "seven_day_opus", "seven_day_sonnet", "seven_day_overage_included", "overage")


class ClaudeTranscript(Transcript):
    # Category of the last API error and details of the last refused limit, until the session answers again.
    category: object = None
    refused: dict | None = None

    def read(self, event: dict) -> None:
        kind = event.get("type")
        if kind == "system" and event.get("subtype") == "init":
            self._verify(event)
            self.observed_model = model_name(event["model"])
            self.start(event["session_id"])
        if kind == "assistant":
            self._count(event)
        if kind == "assistant" and event.get("parent_tool_use_id") is None:
            if event.get("is_api_error_message") is True:
                self.category = event.get("error") or UNKNOWN
            else:
                self.category = self.refused = None
            for block in event["message"]["content"]:
                if block["type"] == "text":
                    self.report("message", block["text"])
        elif kind == "rate_limit_event":
            self._limit(event.get("rate_limit_info"))
        elif kind == "result":
            # API failures arrive as subtype "success" with is_error set.
            self.completed = event["subtype"] == "success" and not event["is_error"]
            if self.completed or event["subtype"] != "success":
                self.category = self.refused = None
            causes = (event["subtype"] if event["subtype"] != "success" else None, event.get("result"))
            self.error = None if self.completed else ": ".join(filter(None, causes))
            models = {name: {"uncached_input_tokens": item["inputTokens"],
                             "cache_write_tokens": item["cacheCreationInputTokens"],
                             "cache_read_tokens": item["cacheReadInputTokens"], "output_tokens": item["outputTokens"]}
                      for name, item in event["modelUsage"].items()}
            self.metrics = {"cost_usd": event["total_cost_usd"], "denials": len(event["permission_denials"])}
            if models:
                totals = {key: sum(item[key] for item in models.values()) for key in next(iter(models.values()))}
                self.metrics.update(totals, models=models, cached_input_tokens=totals["cache_read_tokens"],
                                    input_tokens=sum(totals[key] for key in (
                                        "uncached_input_tokens", "cache_write_tokens", "cache_read_tokens")))
            validity = (event.get("usage") or {}).get("cache_creation")
            if isinstance(validity, dict):
                self.metrics.update(cache_write_5m_tokens=validity.get("ephemeral_5m_input_tokens"),
                                    cache_write_1h_tokens=validity.get("ephemeral_1h_input_tokens"))

    def _count(self, event: dict) -> None:
        """Keep the last usage of each response. Synthetic errors and responses without ID or usage stay out."""
        message = event.get("message")
        if event.get("is_api_error_message") is True or not isinstance(message, dict):
            return
        usage, identity = message.get("usage"), message.get("id")
        if not isinstance(usage, dict) or not isinstance(identity, str):
            return
        values = [usage.get(key) for key in USAGE]
        if not all(type(value) is int for value in values):
            return
        model = model_name(message.get("model", event.get("model")))
        current = (model, dict(zip(TOKEN_CATEGORIES, values)), event.get("parent_tool_use_id") is None)
        if self.usage.get(identity) != current:
            self.usage[identity] = current
            self.progress()

    def _limit(self, info: object) -> None:
        """Read a limit notice. It also arrives in sessions that work, so an unexpected form is ignored."""
        if not isinstance(info, dict):
            return
        self.refused = info if info.get("status") == "rejected" else None
        usage = [info.get(name) for name in ("isUsingOverage", "overageInUse")]
        if True in usage:
            if not self.overage:
                self.overage = True
                # The Runner keeps this fact at once, since the session may never return.
                self.report("overage", "")
        elif False in usage and self.overage is None:
            self.overage = False

    def interruption(self) -> Interruption:
        if self.category is None:
            cause = QUOTA if self.refused else UNKNOWN
        else:
            cause = CATEGORIES.get(self.category, UNKNOWN) if isinstance(self.category, str) else UNKNOWN
        if cause != QUOTA or not self.refused:
            return Interruption(cause)
        limit = self.refused.get("rateLimitType")
        return Interruption(cause, self._renews_at(self.refused.get("resetsAt")), limit if limit in LIMITS else None)

    @staticmethod
    def _renews_at(seconds: object) -> str | None:
        if type(seconds) not in (int, float):
            return None
        try:
            return renewal(datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc))
        except (OverflowError, ValueError, OSError):
            return None

    def _verify(self, event: dict) -> None:
        # The CLI falls back to Manual mode, without failing, when auto mode is unavailable.
        for label, actual, expected, cause in (
                ("modo de permissão", event["permissionMode"], PERMISSION_MODE, SECURITY),
                ("diretório", Path(event["cwd"]).resolve(), self.cwd.resolve(), SECURITY),
                ("modelo", event["model"], self.model, CONFIGURATION)):
            if actual != expected:
                raise HarnessError(f"Claude Code iniciou com {label} {actual} em vez de {expected}. Sessão encerrada.",
                                   cause)


class ClaudeCode(Harness):
    name = "claude-code"
    label = "Claude Code"
    executable = "claude"
    help_command = ("--help",)
    capabilities = ("--print", "--output-format", '"stream-json"', "--verbose", "--model", "--permission-mode",
                    '"auto"', "--permission-prompts", "--strict-mcp-config", "--settings", "--effort")
    models = {"frontier": "claude-fable-5-2", "reasoning": "claude-opus-5-5", "coding": "claude-opus-5-5",
              "efficient": "claude-haiku-5-5"}
    transcript = ClaudeTranscript

    def command(self, model: str, effort: str | None = None) -> list[str]:
        return ["claude", "--print", "--output-format", "stream-json", "--verbose", "--model", model,
                "--permission-mode", PERMISSION_MODE, "--permission-prompts", "none", "--strict-mcp-config",
                "--settings", json.dumps(SETTINGS), *(("--effort", effort) if effort else ())]

    def environment(self) -> dict[str, str]:
        return {name: value for name, value in os.environ.items()
                if name not in SUPERVISOR_VARIABLES and name != EFFORT_VARIABLE}
