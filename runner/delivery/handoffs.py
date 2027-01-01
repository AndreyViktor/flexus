"""Contract of the role handoffs: versions, schema validation and identifiers."""
from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft202012Validator

from flexus_config.configuration import ConfigError, unique_json_object, validate
from runner.delivery.roles import PLANNER, REVIEWER, SECOND_REVIEWER

SCHEMAS = {version: Path(__file__).resolve().parents[2] / f"schemas/handoff-{version}.schema.json"
           for version in ("0.1.0", "0.2.0", "0.3.0", "0.4.0", "0.5.0", "0.6.0")}
# A new session writes this version. The earlier ones stay readable in the history and in a resumed delivery.
HANDOFF_VERSION = "0.6.0"
# Versions whose plan lists its files with path, symbols and reason.
PLAN_WITH_FILES = ("0.3.0", "0.4.0", "0.5.0", "0.6.0")
# Versions whose plan decides whether to split a large file that it changes.
PLAN_WITH_DIVISION = ("0.5.0", "0.6.0")
# Versions of the earlier rule, where every finding of a review returns to the developer.
EVERY_FINDING_BLOCKS = ("0.1.0", "0.2.0", "0.3.0")


def read_handoff(text: str, role: str, task_id: str, label: str) -> dict:
    # The second review writes the handoff of a reviewer.
    role = REVIEWER if role == SECOND_REVIEWER else role
    try:
        handoff = json.loads(text, object_pairs_hook=unique_json_object)
    except (ValueError, RecursionError):
        raise ConfigError(f"{label}: JSON inválido ou com chaves duplicadas.") from None
    version = handoff.get("version") if isinstance(handoff, dict) else None
    if isinstance(handoff, dict) and "version" in handoff and not (isinstance(version, str) and version in SCHEMAS):
        raise ConfigError(f"{label}.version: versão de handoff desconhecida; use {HANDOFF_VERSION}.")
    schema = SCHEMAS.get(version, SCHEMAS[HANDOFF_VERSION])
    definitions = json.loads(schema.read_text(encoding="utf-8"))["$defs"]
    validator = Draft202012Validator({"$ref": f"#/$defs/{role}", "$defs": definitions})
    error = next(validator.iter_errors(handoff), None)
    if error is not None and error.validator == "required":
        missing = next(name for name in error.validator_value if name not in error.instance)
        field = ".".join(map(str, error.absolute_path))
        raise ConfigError(f"{label}{'.' + field if field else ''}: campo obrigatório ausente: {missing}.")
    validate(handoff, validator, label)
    if handoff["task"] != task_id:
        raise ConfigError(f"{label}: handoff de {handoff['task']} em vez de {task_id}.")
    if version != "0.1.0":
        check_ids(handoff, role, label)
    if role == REVIEWER and version not in EVERY_FINDING_BLOCKS:
        check_coverage(handoff, label)
    return handoff


def check_coverage(review: dict, label: str) -> None:
    """A missing test blocks only when its criterion stayed without proof. A proven one makes the finding medium."""
    unproven = {item["criterion"] for item in review["criteria"] if item["status"] == "not_proven"}
    for item in review.get("findings", ()):
        if (item["severity"], item["category"]) == ("high", "missing_coverage") and item["criterion"] not in unproven:
            raise ConfigError(f"{label}: {item['id']} é missing_coverage high e só vale com o critério not_proven; "
                              "com o critério comprovado, o achado é medium.")


def blocking(review: dict) -> list[dict]:
    """The findings that return to the developer: all of them in an earlier version, only the high ones since 0.4.0."""
    found = review.get("findings", ())
    return [item for item in found if review["version"] in EVERY_FINDING_BLOCKS or item["severity"] == "high"]


def check_ids(handoff: dict, role: str, label: str) -> None:
    """Plan criteria are numbered C1, C2... in order, and a review names each criterion and finding once."""
    if role == PLANNER:
        ids = [item["id"] for item in handoff["criteria"]]
        if ids != [f"C{number}" for number in range(1, len(ids) + 1)]:
            raise ConfigError(f"{label}: numere os critérios em sequência a partir de C1 ({', '.join(ids)}).")
    elif role == REVIEWER:
        for field, key in (("criteria", "criterion"), ("findings", "id"), ("previous_findings", "finding")):
            ids = [item[key] for item in handoff.get(field, [])]
            if len(set(ids)) != len(ids):
                raise ConfigError(f"{label}: {field} repete um identificador ({', '.join(ids)}).")


def plan_criteria(plan: dict) -> list[str]:
    """IDs of the plan criteria. A plan 0.1.0, accepted before the promotion, is numbered by position."""
    return [item.get("id", f"C{number}") for number, item in enumerate(plan["criteria"], 1)]


def review_counts(review: dict) -> dict[str, dict[str, int]]:
    """Count a review by the values of the lists of the schema, with zero for each absent value. No text leaves it."""
    definitions = json.loads(SCHEMAS[HANDOFF_VERSION].read_text(encoding="utf-8"))["$defs"]["reviewer"]["properties"]
    finding = definitions["findings"]["items"]["properties"]
    lists = {"criteria": ("criteria", definitions["criteria"]["items"]["properties"]["status"], ("status",)),
             "severity": ("findings", finding["severity"], ("severity",)),
             "category": ("findings", finding["category"], ("category",)),
             "origin": ("findings", finding["origin"], ("origin",)),
             "basis": ("findings", finding["cause"]["properties"]["basis"], ("cause", "basis")),
             "previous": ("previous_findings", definitions["previous_findings"]["items"]["properties"]["status"],
                          ("status",))}
    counts = {}
    for name, (field, schema, path) in lists.items():
        counts[name] = dict.fromkeys(schema["enum"], 0)
        for item in review.get(field, ()):
            for key in path:
                item = item[key]
            counts[name][item] += 1
    return counts
