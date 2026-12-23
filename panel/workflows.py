"""The steps of each workflow with the model, the version and the effort of each one, and what each choice did."""
from __future__ import annotations

from pathlib import Path

from flexus_config.configuration import ConfigError, resolve_config
from panel import runtime as promoted
from panel.records import MINIMUM, middle
from providers import HARNESSES, resolve_agent
from providers.claude_code import EFFORTS
from providers.contract import HarnessError, TOKEN_CATEGORIES
from runner import prices
from runner.roles import DEVELOPER, REVIEWER, ROLES

DEFAULT = "claude-code"
# Workflows of the Runner today. Both read the same agents until T070 gives each one its own.
FLOWS = ({"id": "feature-delivery", "roles": list(ROLES)}, {"id": "[TRIVIAL]", "roles": [DEVELOPER, REVIEWER]})
# Latest sessions of a role that estimate its cost in another model.
SAMPLE = 30
# Latest finished tasks that tell the part of each role in the cost.
DELIVERIES = 12


def harness_in_use(rows: list[dict]) -> str:
    """The harness that the cycles pass to a role without a provider, as the latest session recorded it."""
    return next((row["harness"] for row in reversed(rows) if row["harness"] in HARNESSES), DEFAULT)


def agents(project: Path, runtime: dict | None = None, harness: str = DEFAULT) -> dict:
    """The effective agent of each role. An alias has the version of the promoted runtime, which runs the cycle."""
    try:
        effective = resolve_config(project)
        declared = resolve_config(project, committed_config="{}")["agents"]
    except ConfigError as exc:
        return {"agents": {}, "error": str(exc)}
    found = {}
    for role in ROLES:
        agent = effective["agents"][role]
        name = harness if agent["provider"] == "default" else agent["provider"]
        try:
            model, error = resolve_agent(effective, role, harness).model, None
        except HarnessError as exc:
            model, error = None, str(exc)
        found[role] = {"configured": agent["model"], "harness": name, "effort": agent.get("effort"), "error": error,
                       "model": (runtime or {}).get("models", {}).get(name, {}).get(agent["model"], model),
                       "alias": agent["model"] in HARNESSES[name].models if name in HARNESSES else False,
                       "origin": "default" if agent == declared[role] else "project"}
    return {"agents": found, "error": None}


def _price(table: dict, model: str) -> dict | None:
    entries = [entry for entry in table["entries"] if entry["model"] == model and not entry.get("valid_until")]
    return entries[-1]["prices"] if entries else None


def models(table: dict, runtime: dict | None) -> list[dict]:
    """Versions that the cycle can use, with the efforts that each one applies."""
    found = []
    for harness in HARNESSES.values():
        for model in harness.versions or dict.fromkeys(harness.models.values(), EFFORTS):
            efforts = harness.versions.get(model, EFFORTS)
            if not efforts:
                continue
            aliases = [alias for alias, version in (runtime or {}).get("models", {}).get(
                harness.name, harness.models).items() if version == model]
            found.append({"id": model, "harness": harness.name, "efforts": list(efforts), "aliases": aliases,
                          "promoted": runtime is None or bool(aliases) or promoted.accepts(runtime, model),
                          "price": _price(table, model)})
    return found


def history(document: dict, rows: list[dict]) -> list[dict]:
    """What each role did with each model and effort, with the quality that the report gives the group."""
    groups: dict[tuple, list[dict]] = {}
    for row in rows:
        groups.setdefault((row["role"], row["model"], row["effort"]), []).append(row)
    found = []
    for (role, model, effort), own in groups.items():
        group = document["groups"]["configuration"].get("/".join("null" if value is None else value
                                                                 for value in (role, model, effort)))
        found.append({"role": role, "model": model, "effort": effort, "sessions": len(own),
                      "tasks": len({row["task"] for row in own}), "cost": middle(own, "cost"),
                      "seconds": middle(own, "duration_seconds"), "last": max(row["day"] for row in own),
                      "first_review": group and group["first_review"], "corrections": group and group["corrections"]})
    return sorted(found, key=lambda item: (ROLES.index(item["role"]) if item["role"] in ROLES else len(ROLES),
                                           item["last"]), reverse=False)


def _as(record: dict, model: str, stamp: str) -> dict:
    """The same tokens as if this model had answered, at the price of that moment."""
    tokens = {key: sum(own[key] for own in record["models"].values()) for key in TOKEN_CATEGORIES}
    responses = record["responses"] and [[model, *values[1:]] for values in record["responses"]]
    return {**record, "models": {model: tokens}, "responses": responses, "started_at": stamp}


def repriced(records: list[dict], offered: list[dict], current: dict, table: dict) -> dict:
    """Median cost of a session of each role with the same tokens in each model.

    Another model would use other tokens, so this compares prices and not results.
    """
    found = {}
    for role, agent in current.items():
        own = [record for record in records if record["role"] == role and record["models"]
               and record["started_at"]][-SAMPLE:]
        if len(own) < MINIMUM or not agent["model"]:
            continue
        stamp = max(record["started_at"] for record in own)
        costs = {}
        for model in {*(item["id"] for item in offered if item["harness"] == agent["harness"]), agent["model"]}:
            values = [{"cost": prices.estimate(_as(record, model, stamp), table)["usd"]} for record in own]
            if (cost := middle(values, "cost")) is not None:
                costs[model] = cost
        base = costs.get(agent["model"])
        found[role] = {model: {"cost": round(cost, 6), "change": round(cost / base - 1, 3) if base else None}
                       for model, cost in sorted(costs.items())}
    return found


def shares(rows: list[dict], finished: list[str]) -> dict:
    """The part of each role in the cost of the latest finished tasks, to weigh a change in one step."""
    recent = set(finished[:DELIVERIES])
    own = [row for row in rows if row["task"] in recent and row["cost"] is not None]
    whole = sum(row["cost"] for row in own)
    if not whole:
        return {}
    spent = {role: sum(row["cost"] for row in own if row["role"] == role) for role in ROLES}
    return {role: round(cost / whole, 4) for role, cost in spent.items() if cost}


def workflows(project: Path, document: dict, rows: list[dict], records: list[dict], table: dict,
              runtime: dict | None) -> dict:
    """The document, the rows and the records are the ones of the deliveries, without the experiment."""
    harness = harness_in_use(rows)
    current = agents(project, runtime, harness)
    offered = models(table, runtime)
    return {**current, "flows": list(FLOWS), "harness": harness, "models": offered, "history": history(document, rows),
            "repriced": repriced(records, offered, current["agents"], table),
            "runtime": runtime and {"commit": runtime["commit"], "models": runtime["models"],
                                    "versions": any(promoted.accepts(runtime, item["id"]) for item in offered)}}


def settings(project: Path) -> dict:
    """The rest of the configuration, with who chose each value: the project or the defaults of Flexus."""
    def values(found: dict) -> dict:
        # Only a project that is not Flexus says which version of the runtime it uses.
        return {**{key: found[key] for key in ("runtime", "workflow", "profiles") if key in found},
                **{f"paths.{name}": path for name, path in found["paths"].items()}}
    try:
        effective, standard = (values(resolve_config(project, committed_config=text)) for text in (None, "{}"))
    except ConfigError as exc:
        return {"error": str(exc), "values": []}
    return {"error": None, "values": [{"name": name, "value": value,
                                       "origin": "default" if value == standard.get(name) else "project"}
                                      for name, value in effective.items()]}
