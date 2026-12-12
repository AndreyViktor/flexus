"""Codex CLI sessions through `codex exec --json`."""
from __future__ import annotations

from .contract import Harness, Transcript


class CodexTranscript(Transcript):
    def read(self, event: dict) -> None:
        kind = event.get("type")
        if kind == "thread.started":
            self.start(event["thread_id"])
        elif kind == "item.completed":
            item = event["item"]
            if item.get("status") == "declined":
                self.metrics["denials"] = self.metrics.get("denials", 0) + 1
            if item["type"] == "agent_message":
                self.report("message", item["text"])
            elif item["type"] == "error":
                self.report("warning", item["message"])
        elif kind == "turn.completed":
            usage = event.get("usage") or {}
            self.completed = True
            self.metrics.update({key: usage.get(key) for key in ("input_tokens", "cached_input_tokens", "output_tokens")})
        elif kind == "turn.failed":
            self.completed = False
            self.error = event["error"]["message"]
        elif kind == "error":
            # Also emitted for reconnections. It only explains a session that fails.
            self.error = event["message"]


class Codex(Harness):
    name = "codex"
    label = "Codex"
    executable = "codex"
    help_command = ("exec", "--help")
    capabilities = ("--approve-for-me", "--json", "--model", "--config")
    models = {"frontier": "gpt-6.2-astra", "reasoning": "gpt-6.2-astra", "coding": "gpt-6.2-sol", "efficient": "gpt-6-luna"}
    transcript = CodexTranscript

    def command(self, model: str, effort: str | None = None) -> list[str]:
        # --approve-for-me selects workspace-write itself. The CLI rejects --sandbox alongside it.
        return ["codex", "exec", "--approve-for-me", "--json", "--model", model,
                *(("--config", f"model_reasoning_effort={effort}") if effort else ()), "-"]
