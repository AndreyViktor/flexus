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
    # The alias of the configuration. None when it names a version or the agent was not resolved from one.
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
    chosen, effort, selected = configured["model"], configured.get("effort"), HARNESSES[name]
    alias = chosen if chosen in selected.models else None
    if alias is None and not chosen.startswith(selected.prefix):
        raise HarnessError(f"O modelo {chosen} do papel {role} não está disponível em {name}.", CONFIGURATION)
    model = selected.models.get(chosen, chosen)
    efforts = selected.versions.get(model)
    if efforts == ():
        raise HarnessError(f"O modelo {model} do papel {role} não roda no modo auto, que o Runner exige.", CONFIGURATION)
    if effort and efforts is not None and effort not in efforts:
        raise HarnessError(f"O modelo {model} do papel {role} não aplica o esforço {effort}. Use {', '.join(efforts)}.",
                           CONFIGURATION)
    return Agent(selected, model, effort, alias)
