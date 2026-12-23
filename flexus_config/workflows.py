"""Declarative workflow profiles: versioned data, the floor fixed in code, selection and the dry-run description.

Role names stay as text here, because flexus_config does not import runner.
"""

from __future__ import annotations

import json
from pathlib import Path

from flexus_config.configuration import ConfigError

DEFAULTS = Path(__file__).resolve().parents[1] / "defaults/flexus-0.1.0.json"

PLANNER, TESTER, DEVELOPER, REVIEWER = "technical_planner", "tester", "developer", "reviewer"
LIGHTWEIGHT, STANDARD, CRITICAL = "lightweight", "standard", "critical"
NAMES = (LIGHTWEIGHT, STANDARD, CRITICAL)
# The workflow name of flexus.yaml and the profile that it stands for.
WORKFLOW_PROFILES = {"feature-delivery": STANDARD}
MAX_CORRECTIONS = 2
MAX_RECOVERIES = 3
# The only orders that the Flow runs.
SEQUENCES = ((DEVELOPER, REVIEWER), (PLANNER, TESTER, DEVELOPER, REVIEWER))
SUPPORTED_GATES = ("task",)


def check_floor(name: str, profile: dict) -> None:
    """Refuse a profile below the floor of the runtime, naming the field."""
    def refuse(field: str, reason: str) -> None:
        raise ConfigError(f"workflows.{name}.{field}: {reason}.")

    roles = tuple(profile["roles"])
    if DEVELOPER not in roles:
        refuse("roles", "o perfil exige developer")
    if REVIEWER not in roles:
        refuse("roles", "o perfil exige reviewer")
    if roles not in SEQUENCES:
        refuse("roles", "sequência de papéis não suportada")
    if profile["red"] != (TESTER in roles):
        refuse("red", "red precisa acompanhar a presença do tester")
    if "task" not in profile["gates"]:
        refuse("gates", "a etapa task é obrigatória")
    if any(stage not in SUPPORTED_GATES for stage in profile["gates"]):
        refuse("gates", "etapa ainda não suportada")
    if profile["human_acceptance"] is not True:
        refuse("human_acceptance", "o aceite humano não pode ser desligado")
    if profile["corrections"] > MAX_CORRECTIONS:
        refuse("corrections", f"o teto do runtime é {MAX_CORRECTIONS}")
    if profile["recoveries"] > MAX_RECOVERIES:
        refuse("recoveries", f"o teto do runtime é {MAX_RECOVERIES}")


def effective(defaults: dict, project: dict, agents: dict) -> dict:
    """Default profiles adjusted field by field by the project, with the agents of their roles, checked by the floor."""
    adjusted = project.get("workflows", {})
    result = {}
    for name in NAMES:
        profile = {**defaults["workflows"][name], **adjusted.get(name, {})}
        check_floor(name, profile)
        result[name] = {**profile, "agents": {role: agents[role] for role in profile["roles"]}}
    return result


def select(trivial: bool) -> str:
    return LIGHTWEIGHT if trivial else WORKFLOW_PROFILES["feature-delivery"]


def record(name: str, profile: dict) -> dict:
    """The format of task.workflow in the execution state, without the agents already in task.agents."""
    return {"name": name, **{key: value for key, value in profile.items() if key != "agents"}}


def describe(task_id: str, name: str, profile: dict) -> list[str]:
    lines = [f"{task_id}: perfil {name}", f"{task_id}: sessões previstas: {' → '.join(profile['roles'])}"]
    for role in profile["roles"]:
        agent = profile["agents"][role]
        effort = f" · {agent['effort']}" if agent.get("effort") else ""
        lines.append(f"{task_id}: agente de {role}: {agent['provider']} · {agent['model']}{effort}")
    return lines


def defaults() -> dict:
    """The default profiles, read at every call, so a test can replace them."""
    data = json.loads(DEFAULTS.read_text(encoding="utf-8"))
    return effective(data, {}, data["agents"])
