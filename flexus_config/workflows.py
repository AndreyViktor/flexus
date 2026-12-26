"""Declarative workflow profiles: versioned data, the floor fixed in code, selection and the dry-run description.

Role names stay as text here, because flexus_config does not import runner.
"""

from __future__ import annotations

import json
from pathlib import Path

from flexus_config.configuration import ConfigError

DEFAULTS = Path(__file__).resolve().parents[1] / "defaults/flexus-0.1.0.json"

PLANNER, TESTER, DEVELOPER, REVIEWER = "technical_planner", "tester", "developer", "reviewer"
# The second review of a profile that requires it, with an agent of its own.
SECOND_REVIEWER = "second_reviewer"
LIGHTWEIGHT, STANDARD, CRITICAL = "lightweight", "standard", "critical"
NAMES = (LIGHTWEIGHT, STANDARD, CRITICAL)
# The workflow name of flexus.yaml and the profile that it stands for.
WORKFLOW_PROFILES = {"feature-delivery": STANDARD}
MAX_CORRECTIONS = 2
MAX_RECOVERIES = 3
# The only orders that the Flow runs.
SEQUENCES = ((DEVELOPER, REVIEWER), (PLANNER, TESTER, DEVELOPER, REVIEWER),
             (DEVELOPER, REVIEWER, SECOND_REVIEWER), (PLANNER, TESTER, DEVELOPER, REVIEWER, SECOND_REVIEWER))
SUPPORTED_GATES = ("task", "feature")
# Aliases and efforts from the lowest to the highest: an escalation step only moves up these orders.
ALIASES = ("efficient", "coding", "reasoning", "frontier")
EFFORTS = ("low", "medium", "high", "xhigh", "max")
TRIGGERS = ("failures", "corrections")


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


def same_agent(second: dict | None, reviewer: dict) -> bool:
    """A second review without an agent, or with the provider and model of the reviewer, is not independent."""
    return second is None or (second["provider"], second["model"]) == (reviewer["provider"], reviewer["model"])


def effective(defaults: dict, project: dict, agents: dict) -> dict:
    """Default profiles adjusted field by field by the project, checked by the floor, with the agents of their roles.

    Each field of an agent comes from workflows.<profile>.agents and, when absent there, from agents.
    """
    adjusted = project.get("workflows", {})
    result = {}
    for name in NAMES:
        profile = {**defaults["workflows"][name], **adjusted.get(name, {})}
        check_floor(name, profile)
        own = profile.get("agents", {})
        for role in own:
            if role not in profile["roles"]:
                raise ConfigError(f"workflows.{name}.agents.{role}: o papel não faz parte do perfil.")
        used = {role: {**agent, **own.get(role, {})} for role, agent in agents.items()}
        if SECOND_REVIEWER in profile["roles"] and same_agent(used.get(SECOND_REVIEWER), used[REVIEWER]):
            raise ConfigError(f"workflows.{name}.roles: {SECOND_REVIEWER} precisa de provider e model diferentes "
                              f"dos de {REVIEWER}.")
        # Internal mark: the project chose no model for this review, so the harness may apply its own pattern.
        if SECOND_REVIEWER in profile["roles"]:
            for role in (REVIEWER, SECOND_REVIEWER):
                if "model" not in {**project.get("agents", {}).get(role, {}), **own.get(role, {})}:
                    used[role] = {**used[role], "review_pattern": True}
        check_escalation(name, profile, used)
        result[name] = {**profile, "agents": {role: used[role] for role in profile["roles"]}}
    return result


def check_escalation(name: str, profile: dict, agents: dict) -> None:
    """Refuse a policy that does not only grow, from the agent of each role, naming the field.

    `agents` maps a role to {model, effort}, with the alias in model.
    """
    for role, steps in profile.get("escalation", {}).items():
        def refuse(reason: str) -> None:
            raise ConfigError(f"workflows.{name}.escalation.{role}: {reason}.")

        if role not in profile["roles"]:
            refuse("o papel não faz parte do perfil")
        if role in (REVIEWER, SECOND_REVIEWER) and any("failures" in step for step in steps):
            refuse("revisões não se recuperam, então failures nunca seria atingido")
        base = agents.get(role) or {}
        model, effort = base.get("model"), base.get("effort")
        last = dict.fromkeys(TRIGGERS, 0)
        for step in steps:
            trigger = next(key for key in TRIGGERS if key in step)
            if step[trigger] <= last[trigger]:
                refuse(f"as contagens de {trigger} precisam crescer na ordem declarada")
            last[trigger] = step[trigger]
            grew = False
            if "model" in step:
                if model not in ALIASES:
                    refuse("o papel usa uma versão exata, então o passo só pode alterar effort")
                if ALIASES.index(step["model"]) < ALIASES.index(model):
                    refuse(f"o alias {step['model']} não pode ficar abaixo de {model}")
                grew = grew or step["model"] != model
                model = step["model"]
            if "effort" in step:
                if effort is None:
                    refuse("o agente base não declara effort, então o passo não pode alterá-lo")
                if EFFORTS.index(step["effort"]) < EFFORTS.index(effort):
                    refuse(f"o esforço {step['effort']} não pode ficar abaixo de {effort}")
                grew = grew or step["effort"] != effort
                effort = step["effort"]
            if not grew:
                refuse("cada passo precisa aumentar o alias ou o esforço")


def escalated(steps: list[dict] | None, model: str | None, effort: str | None, failures: int,
              corrections: int) -> dict | None:
    """The active step of highest index, as {model, effort, reason, count}, or None before any trigger."""
    active = None
    for step in steps or ():
        reached = step.get("failures", 0) and failures >= step["failures"] or \
            step.get("corrections", 0) and corrections >= step["corrections"]
        model, effort = step.get("model", model), step.get("effort", effort)
        if reached:
            reason = "delivery" if "failures" in step else "correction"
            active = {"model": model, "effort": effort, "reason": reason,
                      "count": failures if reason == "delivery" else corrections}
    return active


def level(name: str) -> int:
    """The level of a profile: lightweight < standard < critical, the order of NAMES."""
    return NAMES.index(name)


def select(trivial: bool, declared: str | None = None) -> str:
    """The profile declared by [FLUXO:<perfil>], else lightweight for [TRIVIAL], else the default."""
    return declared or (LIGHTWEIGHT if trivial else WORKFLOW_PROFILES["feature-delivery"])


def origin(trivial: bool, declared: str | None = None) -> str:
    return "declared" if declared else "trivial" if trivial else "default"


def record(name: str, profile: dict, origin: str | None = None, reason: str | None = None) -> dict:
    """The format of task.workflow in the execution state, without the agents already in task.agents."""
    values = {"name": name, **{key: value for key, value in profile.items() if key != "agents"}}
    if origin is not None:
        values.update(origin=origin, reason=reason)
    return values


def selected(task) -> tuple[str, str, str | None]:
    """Name, origin and reason of the profile of a backlog task, which carries trivial, profile and the reasons."""
    declared = task.profile
    reason = task.profile_reason if declared else task.trivial_reason if task.trivial else None
    return select(task.trivial, declared), origin(task.trivial, declared), reason


def describe(task_id: str, name: str, profile: dict) -> list[str]:
    lines = [f"{task_id}: perfil {name}", f"{task_id}: sessões previstas: {' → '.join(profile['roles'])}"]
    for role in profile["roles"]:
        agent = profile["agents"][role]
        effort = f" · {agent['effort']}" if agent.get("effort") else ""
        lines.append(f"{task_id}: agente de {role}: {agent['provider']} · {agent['model']}{effort}")
    for role, steps in profile.get("escalation", {}).items():
        described = (f"{next(f'{key} {step[key]}' for key in TRIGGERS if key in step)} → "
                     + " · ".join(step[key] for key in ("model", "effort") if key in step) for step in steps)
        lines.append(f"{task_id}: escalonamento de {role}: {'; '.join(described)}")
    return lines


def defaults() -> dict:
    """The default profiles, read at every call, so a test can replace them."""
    data = json.loads(DEFAULTS.read_text(encoding="utf-8"))
    return effective(data, {}, data["agents"])
