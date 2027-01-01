"""Codex CLI sessions through `codex exec --json`."""
from __future__ import annotations

import datetime
import re

from . import contract, tools
from .contract import CONFIGURATION, MODEL_ACCESS, PROVIDER, QUOTA, Harness, Interruption, Transcript, renewal

# The CLI only explains a failure in text. Each pattern matches the start of its own error message, with a straight
# apostrophe. A text that no pattern knows is unknown. The first match applies.
MESSAGES = tuple((re.compile(pattern), cause) for pattern, cause in (
    (r"You've hit your usage limit\b", QUOTA),
    (r"Missing environment variable: |Quota exceeded\.|Your workspace is out of credits\.|You hit your spend cap "
     r"|To use Codex with your ChatGPT plan, upgrade ", CONFIGURATION),
    (r"(?:unexpected status |exceeded retry limit, last status: )?40[13]\b", CONFIGURATION),
    (r"(?:unexpected status 40[04] [A-Za-z ]+: )?The (?:model [`'][^`']+[`'] does not exist|'[^']+' model is not supported)",
     MODEL_ACCESS),
    (r"Selected model is at capacity\.|We're currently experiencing high demand\b|Connection failed: "
     r"|stream disconnected before completion(?!: Incomplete response)|exceeded retry limit\b"
     r"|unexpected status 5\d\d\b", PROVIDER),
))
# Local time, with the date only when the renewal falls on another day.
RENEWAL = re.compile(r"\btry again at (?:([A-Z][a-z]{2} \d{1,2})(?:st|nd|rd|th), (\d{4}) )?(\d{1,2}:\d{2} [AP]M)\b")


def renews_at(message: str) -> str | None:
    match = RENEWAL.search(message)
    if not match:
        return None
    day, year, time = match.groups()
    try:
        if day:
            return renewal(datetime.datetime.strptime(f"{day} {year} {time}", "%b %d %Y %I:%M %p").astimezone())
        clock = datetime.datetime.strptime(time, "%I:%M %p").time()
        # Never the next day: the CLI writes the date when the renewal is not today.
        return renewal(datetime.datetime.combine(contract.now().astimezone().date(), clock).astimezone())
    except (OverflowError, ValueError, OSError):
        return None


class CodexTranscript(Transcript):
    # Last error message, until the session answers again.
    failure: str | None = None

    def _command(self, command: str, output: object, declined: bool) -> None:
        kind, directory, paths = tools.classify(command)
        self.tool(kind, len(output) if isinstance(output, str) else 0)
        for path, spec in paths:
            # A declined command did not run, so none of its lines were seen.
            self.files.add(path, directory, None if declined else spec)

    def read(self, event: dict) -> None:
        kind = event.get("type")
        if kind == "thread.started":
            self.start(event["thread_id"])
        elif kind == "item.completed":
            item = event["item"]
            if item.get("status") == "declined":
                self.metrics["denials"] = self.metrics.get("denials", 0) + 1
            if item["type"] == "agent_message":
                self.failure = None
                self.report("message", item["text"])
            elif item["type"] == "error":
                self.report("warning", item["message"])
            elif item["type"] == "command_execution" and isinstance(item.get("command"), str):
                self._command(item["command"], item.get("aggregated_output"), item.get("status") == "declined")
            elif item["type"] == "file_change":
                self.tool(tools.EDIT, 0)
            elif item["type"] in ("mcp_tool_call", "web_search"):
                self.tool(tools.OTHER, 0)
        elif kind == "turn.completed":
            usage = event.get("usage") or {}
            self.completed = True
            self.failure = None
            self.metrics.update({key: usage.get(key) for key in ("input_tokens", "cached_input_tokens", "output_tokens")})
            total, cached = usage.get("input_tokens"), usage.get("cached_input_tokens")
            if type(total) is int and type(cached) is int:
                self.metrics.update(uncached_input_tokens=total - cached, cache_read_tokens=cached)
        elif kind == "turn.failed":
            self.completed = False
            self.error = self.failure = event["error"]["message"]
        elif kind == "error":
            # Also emitted for reconnections. It only explains a session that fails.
            self.error = self.failure = event["message"]

    def interruption(self) -> Interruption:
        message = self.failure.replace("\u2019", "'") if isinstance(self.failure, str) else ""
        cause = next((cause for pattern, cause in MESSAGES if pattern.match(message)), None)
        if cause is None:
            return Interruption()
        return Interruption(cause, renews_at(message) if cause == QUOTA else None)


class Codex(Harness):
    name = "codex"
    label = "Codex"
    executable = "codex"
    help_command = ("exec", "--help")
    capabilities = ("--approve-for-me", "--json", "--model", "--config")
    models = {"frontier": "gpt-6.2-astra", "reasoning": "gpt-6.2-astra", "coding": "gpt-6.2-sol", "efficient": "gpt-6-luna"}
    prefix = "gpt-"
    transcript = CodexTranscript

    def command(self, model: str, effort: str | None = None) -> list[str]:
        # --approve-for-me selects workspace-write itself. The CLI rejects --sandbox alongside it.
        return ["codex", "exec", "--approve-for-me", "--json", "--model", model,
                *(("--config", f"model_reasoning_effort={effort}") if effort else ()), "-"]
