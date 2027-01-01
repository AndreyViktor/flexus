"""Claude Code sessions through `claude --print` with JSON events."""
from __future__ import annotations

import datetime
import json
import os
from pathlib import Path
import re

from . import line_ranges, tools
from .refusals import Refusals
from .contract import (CONFIGURATION, MODEL_ACCESS, PROVIDER, QUOTA, SECURITY, TOKEN_CATEGORIES, UNKNOWN, Harness, HarnessError,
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
EFFORTS = ("low", "medium", "high", "xhigh", "max")
# It would override --effort, so the recorded effort would not be the one in use.
EFFORT_VARIABLE = "CLAUDE_CODE_EFFORT_LEVEL"
# Category of an API error, as the CLI reports it. Any other one is unknown.
CATEGORIES = {
    "rate_limit": QUOTA, "overloaded": PROVIDER, "server_error": PROVIDER,
    "model_not_found": MODEL_ACCESS,
    **dict.fromkeys(("authentication_failed", "oauth_org_not_allowed", "cloud_credential_error",
                     "account_on_hold", "verification_required", "billing_error"), CONFIGURATION)}
# A model that the account cannot pay for arrives as a limit, so it needs signals of its own: the type of the API error,
# the code of the refused limit or, when both are absent, the start of the error message of the CLI.
CREDIT_ERRORS = ("model_requires_usage_credits", "long_context_credits_required")
CREDIT_CODE = "credits_required"
CREDIT_TEXT = re.compile(r"[^\n]{1,60}? requires usage credits\b")
# Fields of the usage of one response, in the order of TOKEN_CATEGORIES.
USAGE = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")
# Class of each tool of Claude Code. Bash is classified by its command, and any other tool is other.
TOOLS = {"Read": tools.READ, "Grep": tools.SEARCH, "Glob": tools.SEARCH, "Edit": tools.EDIT, "MultiEdit": tools.EDIT,
         "Write": tools.EDIT, "NotebookEdit": tools.EDIT}
LIMITS = ("five_hour", "seven_day", "seven_day_opus", "seven_day_sonnet", "seven_day_overage_included", "overage")


def supervisor_responses(lines: list) -> dict[str, dict]:
    """Reduce the assistant lines of an interactive transcript to time, model and tokens, keeping the last line of each
    message.id. Errors, synthetic responses and lines without ID, usage, model or a time with zone stay out. Nothing
    else of the line is read."""
    responses = {}
    for line in lines:
        if not isinstance(line, dict) or line.get("type") != "assistant":
            continue
        message = line.get("message")
        if line.get("isApiErrorMessage") is True or line.get("is_api_error_message") is True \
                or not isinstance(message, dict):
            continue
        usage, identity, model = message.get("usage"), message.get("id"), model_name(message.get("model"))
        if not isinstance(usage, dict) or not isinstance(identity, str) or model is None:
            continue
        values = [usage.get(key) for key in USAGE]
        if not all(type(value) is int for value in values):
            continue
        try:
            at = datetime.datetime.fromisoformat(str(line.get("timestamp")).replace("Z", "+00:00"))
        except ValueError:
            continue
        if at.tzinfo is None:
            continue
        validity = usage.get("cache_creation") if isinstance(usage.get("cache_creation"), dict) else {}
        windows = [validity.get(key) for key in ("ephemeral_5m_input_tokens", "ephemeral_1h_input_tokens")]
        responses[identity] = {"at": at.astimezone(datetime.timezone.utc), "model": model,
                               **dict(zip(TOKEN_CATEGORIES, values)),
                               **dict(zip(("cache_write_5m_tokens", "cache_write_1h_tokens"),
                                          (value if type(value) is int else None for value in windows)))}
    return responses


def first_prompt(lines: list) -> str | None:
    """Text of the first user line of an interactive transcript, joining its text blocks. Nothing else is read."""
    for line in lines:
        if not isinstance(line, dict) or line.get("type") != "user" or not isinstance(line.get("message"), dict):
            continue
        content = line["message"].get("content")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            return "\n".join(block["text"] for block in content
                             if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str))
        return None
    return None


def _text(output: object) -> str:
    """The text of the result of a tool, in either of its forms."""
    if isinstance(output, str):
        return output
    if not isinstance(output, list):
        return ""
    return "".join(item["text"] for item in output
                   if isinstance(item, dict) and item.get("type") == "text" and isinstance(item.get("text"), str))


def _seen(paths: list, numbered: bool, text: str, failed: object) -> list:
    """The paths of a call with the lines that its result really showed. A failed call may not have run at all."""
    if numbered:
        spec = None if failed else line_ranges.numbered(text)
        return [(path, spec) for path, _ in paths]
    # The harness kept a long output in a file and showed only its start.
    if failed or text.startswith("<persisted-output>"):
        return [(path, None) for path, _ in paths]
    return paths


class ClaudeTranscript(Transcript):
    # Category of the last API error and details of the last refused limit, until the session answers again.
    category: object = None
    refused: dict | None = None
    # Whether the last API error says that the model needs usage credits.
    credits: bool = False
    # Tool calls of the main session waiting for their result: class, directory and candidate paths.
    pending: dict | None = None
    # Tool calls of every agent and the permissions refused among them.
    refusals: Refusals | None = None
    # Message being streamed by parent_tool_use_id, from its message_start.
    streaming: dict | None = None

    def read(self, event: dict) -> None:
        kind = event.get("type")
        if self.refusals is None:
            self.refusals = Refusals(self.cwd)
        if kind == "system" and event.get("subtype") == "permission_denied":
            self.refusals.deny(event)
        if kind == "assistant":
            message = event.get("message")
            for block in message.get("content") or () if isinstance(message, dict) else ():
                if isinstance(block, dict) and block.get("type") == "tool_use":
                    self.refusals.call(block)
        if kind == "system" and event.get("subtype") == "init":
            self._verify(event)
            self.observed_model = model_name(event["model"])
            self.start(event["session_id"])
        if kind == "assistant":
            self._count(event)
        elif kind == "stream_event":
            self._stream(event)
        if kind == "assistant" and event.get("parent_tool_use_id") is None:
            if event.get("is_api_error_message") is True:
                self.category = event.get("error") or UNKNOWN
                self.credits = event.get("api_error") in CREDIT_ERRORS or any(
                    block["type"] == "text" and CREDIT_TEXT.match(block["text"]) for block in event["message"]["content"])
            else:
                self.category, self.refused, self.credits = None, None, False
            for block in event["message"]["content"]:
                if block["type"] == "text":
                    self.report("message", block["text"])
                elif block["type"] == "tool_use":
                    self._call(block)
        elif kind == "user" and event.get("parent_tool_use_id") is None:
            self._results(event.get("message"))
        elif kind == "rate_limit_event":
            self._limit(event.get("rate_limit_info"))
        elif kind == "result":
            # API failures arrive as subtype "success" with is_error set.
            self.completed = event["subtype"] == "success" and not event["is_error"]
            if self.completed or event["subtype"] != "success":
                self.category, self.refused, self.credits = None, None, False
            causes = (event["subtype"] if event["subtype"] != "success" else None, event.get("result"))
            self.error = None if self.completed else ": ".join(filter(None, causes))
            models = {name: {"uncached_input_tokens": item["inputTokens"],
                             "cache_write_tokens": item["cacheCreationInputTokens"],
                             "cache_read_tokens": item["cacheReadInputTokens"], "output_tokens": item["outputTokens"]}
                      for name, item in event["modelUsage"].items()}
            self.metrics = {"cost_usd": event["total_cost_usd"], "denials": len(event["permission_denials"]),
                            "refusals": self.refusals.resolve(event["permission_denials"])}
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

    def _stream(self, event: dict) -> None:
        """Keep the final output count of each message from its message_delta. Any other form is ignored."""
        inner, parent = event.get("event"), event.get("parent_tool_use_id")
        if not isinstance(inner, dict):
            return
        if self.streaming is None:
            self.streaming = {}
        if inner.get("type") == "message_start":
            identity = inner.get("message", {}).get("id") if isinstance(inner.get("message"), dict) else None
            if isinstance(identity, str):
                self.streaming[parent] = identity
        elif inner.get("type") == "message_delta":
            usage, identity = inner.get("usage"), self.streaming.get(parent)
            output = usage.get("output_tokens") if isinstance(usage, dict) else None
            if identity is not None and type(output) is int and self.final.get(identity) != output:
                self.final[identity] = output
                self.progress()

    def _call(self, block: dict) -> None:
        identity, name, arguments = block.get("id"), block.get("name"), block.get("input")
        if not isinstance(identity, str) or not isinstance(arguments, dict):
            return
        kind, directory, paths = TOOLS.get(name, tools.OTHER), None, []
        if name == "Read" and isinstance(arguments.get("file_path"), str):
            # The lines come from the result, which numbers them.
            paths = [(arguments["file_path"], None)]
        elif name == "Bash" and isinstance(arguments.get("command"), str):
            kind, directory, paths = tools.classify(arguments["command"])
        if self.pending is None:
            self.pending = {}
        self.pending[identity] = (kind, directory, paths, name == "Read")

    def _results(self, message: object) -> None:
        """Count each result of a known call once. A result in another form stays out."""
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, list) or not self.pending:
            return
        for block in content:
            if not isinstance(block, dict) or block.get("type") != "tool_result":
                continue
            call = self.pending.pop(block.get("tool_use_id"), None) if isinstance(block.get("tool_use_id"), str) else None
            if call is None:
                continue
            kind, directory, paths, numbered = call
            text = _text(block.get("content"))
            self.tool(kind, len(text))
            for path, spec in _seen(paths, numbered, text, block.get("is_error")):
                self.files.add(path, directory, spec)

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
        # No renewal helps: a person has to change the model.
        if self.credits or (self.refused or {}).get("errorCode") == CREDIT_CODE:
            return Interruption(MODEL_ACCESS)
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
                    '"auto"', "--permission-prompts", "--strict-mcp-config", "--settings", "--effort",
                    "--include-partial-messages")
    # frontier stays last: the panel names a version by its first alias.
    models = {"reasoning": "claude-opus-5-6", "coding": "claude-opus-5-6", "efficient": "claude-haiku-5-5",
              "frontier": "claude-opus-5-6"}
    reviews = {"reviewer": ("claude-opus-5-5", "high"), "second_reviewer": ("claude-opus-5-6", "max")}
    prefix = "claude-"
    versions = {
        **dict.fromkeys(("claude-fable-5-2", "claude-fable-5-1", "claude-fable-5", "claude-opus-5-6", "claude-opus-5-5",
                         "claude-opus-5", "claude-opus-4-8", "claude-opus-4-7", "claude-sonnet-5-6",
                         "claude-sonnet-5-5", "claude-sonnet-5", "claude-haiku-5-5"), EFFORTS),
        # The CLI replaces xhigh with high in these two, without a warning.
        **dict.fromkeys(("claude-opus-4-6", "claude-sonnet-4-6"), ("low", "medium", "high", "max")),
        # The CLI drops the effort and leaves the auto permission mode.
        "claude-haiku-4-5": ()}
    transcript = ClaudeTranscript
    linux_sandbox = (("bwrap", "bubblewrap"), ("socat", "socat"))

    def command(self, model: str, effort: str | None = None) -> list[str]:
        return ["claude", "--print", "--output-format", "stream-json", "--verbose", "--include-partial-messages",
                "--model", model,
                "--permission-mode", PERMISSION_MODE, "--permission-prompts", "none", "--strict-mcp-config",
                "--settings", json.dumps(SETTINGS), *(("--effort", effort) if effort else ())]

    def environment(self) -> dict[str, str]:
        return {name: value for name, value in os.environ.items()
                if name not in SUPERVISOR_VARIABLES and name != EFFORT_VARIABLE}
