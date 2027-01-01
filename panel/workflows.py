"""The steps of each workflow with the model, the version and the effort of each one, and what each choice did."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

from jsonschema import Draft202012Validator

from flexus_config import workflows as declared
from flexus_config.configuration import SCHEMA, ConfigError, read_project_config, resolve_config
from panel import costs, diagram, runtime as promoted
from panel.records import MINIMUM, STEPS, middle
from providers import HARNESSES, resolve_agent
from providers.claude_code import EFFORTS
from providers.contract import HarnessError, TOKEN_CATEGORIES
from runner import report
from runner.records import calibration, prices

DEFAULT = "claude-code"
# The agents that a workflow uses when it has none of its own.
BASE = "base"
# Who chose an agent.
WORKFLOW, PROJECT, STANDARD = "workflow", "project", "default"
# What a workflow decides besides its agents.
RULES = ("roles", "red", "gates", "corrections", "recoveries", "escalation")
# Latest sessions of a role that estimate its cost in another model.
SAMPLE = 30
# Latest finished tasks that tell the part of each role in the cost.
DELIVERIES = 12


def harness_in_use(rows: list[dict]) -> str:
    """The harness that the cycles pass to a role without a provider, as the latest session recorded it."""
    return next((row["harness"] for row in reversed(rows) if row["harness"] in HARNESSES), DEFAULT)


def flows(found: dict) -> list[dict]:
    """The workflows as the Runner resolved them, from the simplest one, and the fields that the project adjusted."""
    standard = declared.defaults()
    return [{"id": name, **{key: found[name].get(key) or None if key == "escalation" else found[name][key]
                            for key in RULES},
             "adjusted": [key for key in RULES if found[name].get(key) != standard[name].get(key)]}
            for name in declared.NAMES]


def validator() -> Draft202012Validator:
    return Draft202012Validator(json.loads(SCHEMA.read_text(encoding="utf-8")))


def written(project: Path, text: str | None = None) -> dict:
    """The configuration as the project wrote it, without any default."""
    return read_project_config(project.resolve(), validator(), text)


def pattern(runtime: dict | None, harness: str, role: str) -> tuple[str, str] | None:
    """Model and effort that the cycle gives a review without a declared model. An older runtime has none."""
    if runtime is not None:
        return runtime.get("reviews", {}).get(harness, {}).get(role)
    return HARNESSES[harness].reviews.get(role) if harness in HARNESSES else None


def _agent(settings: dict, role: str, runtime: dict | None, harness: str, origin: str,
           own: dict | None = None) -> dict:
    """One step as the cycle would open it. Settings has the agents of the project or the ones of a workflow.

    Own has what the workflow says about the step. The rest comes from the agent of all.
    """
    agent = settings["agents"][role]
    name = harness if agent["provider"] == "default" else agent["provider"]
    try:
        model, error = resolve_agent(settings, role, harness).model, None
    except HarnessError as exc:
        model, error = None, str(exc)
    # The pattern of a review replaces the alias of the defaults by a version, which is what the step shows.
    if agent.get("review_pattern") and (found := pattern(runtime, name, role)):
        agent = {**agent, "model": found[0], "effort": agent.get("effort") or found[1]}
        model = model and found[0]
    return {"configured": agent["model"], "harness": name, "effort": agent.get("effort"), "error": error,
            "model": (runtime or {}).get("models", {}).get(name, {}).get(agent["model"], model),
            "alias": agent["model"] in HARNESSES[name].models if name in HARNESSES else False, "origin": origin,
            "inherits": [] if own is None else [key for key in ("model", "effort") if key not in own]}


def agents(project: Path, runtime: dict | None = None, harness: str = DEFAULT, text: str | None = None) -> dict:
    """The effective agent of each role and the workflows, each one with its own. Text replaces the file.

    An alias has the version of the promoted runtime, which runs the cycle.
    """
    try:
        effective = resolve_config(project, committed_config=text)
        standard = resolve_config(project, committed_config="{}")["agents"]
        own = {name: flow.get("agents", {}) for name, flow in written(project, text).get("workflows", {}).items()}
    except ConfigError as exc:
        return {"agents": {}, "flows": [], "error": str(exc)}
    origins = {role: STANDARD if effective["agents"][role] == standard[role] else PROJECT for role in STEPS}
    return {"agents": {role: _agent(effective, role, runtime, harness, origins[role]) for role in STEPS},
            "flows": [{**flow, "agents": {
                role: _agent(effective["workflows"][flow["id"]], role, runtime, harness,
                             WORKFLOW if role in own.get(flow["id"], {}) else origins[role],
                             own.get(flow["id"], {}).get(role, {})) for role in flow["roles"]}}
                for flow in flows(effective["workflows"])], "error": None}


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
    return sorted(found, key=lambda item: (STEPS.index(item["role"]) if item["role"] in STEPS else len(STEPS),
                                           item["last"]), reverse=False)


def _as(record: dict, model: str, stamp: str) -> dict:
    """The same tokens as if this model had answered, at the price of that moment."""
    tokens = {key: sum(own[key] for own in record["models"].values()) for key in TOKEN_CATEGORIES}
    responses = record["responses"] and [[model, *values[1:]] for values in record["responses"]]
    return {**record, "models": {model: tokens}, "responses": responses, "started_at": stamp}


def repriced(records: list[dict], offered: list[dict], current: dict[str, list[dict]], table: dict) -> dict:
    """Median cost of a session of each role with the same tokens in each model.

    Another model would use other tokens, so this compares prices and not results. Current has the agents of each
    role in every workflow.
    """
    found = {}
    for role, used in current.items():
        own = [record for record in records if record["role"] == role and record["models"]
               and record["started_at"]][-SAMPLE:]
        if len(own) < MINIMUM:
            continue
        harnesses = {agent["harness"] for agent in used}
        stamp = max(record["started_at"] for record in own)
        costs = {}
        for model in {*(item["id"] for item in offered if item["harness"] in harnesses),
                      *(agent["model"] for agent in used if agent["model"])}:
            values = [{"cost": prices.estimate(_as(record, model, stamp), table)["usd"]} for record in own]
            if (cost := middle(values, "cost")) is not None:
                costs[model] = round(cost, 6)
        found[role] = dict(sorted(costs.items()))
    return found


def shares(rows: list[dict], finished: list[str]) -> dict:
    """The part of each role in the cost of the latest finished tasks, to weigh a change in one step."""
    recent = set(finished[:DELIVERIES])
    own = [row for row in rows if row["task"] in recent and row["cost"] is not None]
    whole = sum(row["cost"] for row in own)
    if not whole:
        return {}
    spent = {role: sum(row["cost"] for row in own if row["role"] == role) for role in STEPS}
    return {role: round(cost / whole, 4) for role, cost in spent.items() if cost}


def deliveries(rows: list[dict], done: list[dict]) -> dict:
    """What a delivery of each workflow costs, and the part of each role in it. One that never ran has nothing."""
    return {name: {"cost": item["cost"], "of": item["of"],
                   "shares": shares(rows, [task["id"] for task in done if task["workflow"]["name"] == name])}
            for name, item in costs.by_workflow(done).items()}


def by_role(*found: dict) -> dict[str, list[dict]]:
    """Agents of each role, the one of all and the ones of the workflows."""
    return {role: [item["agents"][role] for own in found for item in (own, *own["flows"]) if role in item["agents"]]
            for role in STEPS if any(role in own["agents"] for own in found)}


def effects(before: dict, after: dict, parts: dict, priced: dict) -> list[dict]:
    """What other versions do to the cost of a delivery with the same tokens, in each workflow where they change.

    Parts comes from deliveries and priced from repriced. Unknown has the steps without data for the estimate.
    """
    found = []
    for old, new in zip(before["flows"], after["flows"]):
        versions = {role: (old["agents"][role]["model"], new["agents"][role]["model"]) for role in new["roles"]}
        moved = {role: pair for role, pair in versions.items() if pair[0] != pair[1]}
        if not moved:
            continue
        delivery, known = parts.get(new["id"]) or {"cost": None, "shares": {}}, {}
        for role, (was, now) in moved.items():
            costs, share = priced.get(role, {}), delivery["shares"].get(role)
            if share and costs.get(was) and now in costs:
                known[role] = share * (costs[now] / costs[was] - 1)
        found.append({"workflow": new["id"], "cost": delivery["cost"],
                      "change": round(sum(known.values()), 4) if known else None,
                      "unknown": [role for role in moved if role not in known]})
    return found


def calibrated(document: dict) -> dict:
    """Changes of agent that the report proposes from finished tasks. A person decides each one."""
    rows = document["calibration"]["proposal"]
    return {"proposed": [row for row in rows if row["decision"] == calibration.PROPOSE],
            "without_sample": sum(row["reason"] == report.INSUFFICIENT for row in rows), "of": len(rows),
            "minimum": report.MINIMUM_TASKS}


def workflows(project: Path, document: dict, rows: list[dict], records: list[dict], table: dict,
              runtime: dict | None, usual: Callable[[str], dict] = lambda name: {}) -> dict:
    """The document, the rows and the records are the ones of the deliveries, without the experiment.

    Usual gives what each step of a workflow usually takes.
    """
    harness = harness_in_use(rows)
    current = agents(project, runtime, harness)
    current["flows"] = [{**flow, "diagram": diagram.future(flow, flow["agents"], usual(flow["id"]))}
                        for flow in current["flows"]]
    offered = models(table, runtime)
    exact = any(promoted.accepts(runtime, item["id"]) for item in offered) if runtime else None
    return {**current, "calibration": calibrated(document), "harness": harness, "models": offered,
            "history": history(document, rows), "repriced": repriced(records, offered, by_role(current), table),
            "runtime": runtime and {"versions": exact,
                                    **{key: runtime[key] for key in ("commit", "models", "workflows", "own_agents")}}}


def settings(project: Path) -> dict:
    """The rest of the configuration, with who chose each value: the project or the defaults of Flexus."""
    def values(found: dict) -> dict:
        # Only a project that is not Flexus says which version of the runtime it uses.
        changed = {f"workflows.{flow['id']}": flow["adjusted"] for flow in flows(found["workflows"])}
        minimum = [f"{rule['path']}: {rule['profile']}" for rule in found.get("minimum_profiles", ())]
        return {**{key: found[key] for key in ("runtime", "workflow", "profiles") if key in found},
                **{name: fields for name, fields in {**changed, "minimum_profiles": minimum}.items() if fields},
                **{f"paths.{name}": path for name, path in found["paths"].items()}}
    try:
        effective, standard = (values(resolve_config(project, committed_config=text)) for text in (None, "{}"))
    except ConfigError as exc:
        return {"error": str(exc), "values": []}
    return {"error": None, "values": [{"name": name, "value": value,
                                       "origin": "default" if value == standard.get(name) else "project"}
                                      for name, value in effective.items()]}
