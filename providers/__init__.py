"""Harness adapters and role resolution."""
from __future__ import annotations

from dataclasses import dataclass

from .claude_code import ClaudeCode
from .codex import Codex
from .contract import CONFIGURATION, Harness, HarnessError

HARNESSES: dict[str, Harness] = {harness.name: harness for harness in (Codex(), ClaudeCode())}


@dataclass(frozen=True)
class Agent:
    harness: Harness
    model: str
    effort: str | None = None
    # The alias of the configuration. None when the agent was not resolved from one.
    alias: str | None = None

    def __str__(self) -> str:
        return " · ".join(filter(None, (self.harness.label, self.model, self.effort)))


def resolve_agent(settings: dict, role: str, harness: str | None) -> Agent:
    """Resolve a role. `harness` identifies the supervisor and only replaces `provider: default`."""
    configured = settings["agents"][role]
    name = harness if configured["provider"] == "default" else configured["provider"]
    if name is None:
        raise HarnessError(f"O papel {role} herda o harness de origem: informe --harness {' ou '.join(HARNESSES)}.",
                           CONFIGURATION)
    if name not in HARNESSES:
        raise HarnessError(f"Harness desconhecido: {name}. Use {' ou '.join(HARNESSES)}.", CONFIGURATION)
    alias = configured["model"]
    model = HARNESSES[name].models.get(alias)
    if model is None:
        raise HarnessError(f"O alias {alias} do papel {role} não está disponível em {name}.", CONFIGURATION)
    return Agent(HARNESSES[name], model, configured.get("effort"), alias)
