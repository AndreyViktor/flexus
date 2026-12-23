"""Effective configuration and the preparation of a change. Nothing is written: a person applies and commits it."""
from __future__ import annotations

import difflib
import json
from pathlib import Path
import re

from flexus_config.configuration import ConfigError, resolve_config
from providers.claude_code import ClaudeCode
from providers.codex import Codex
from runner import prices
from runner.roles import ROLES

NAME = "flexus.yaml"
CATALOGS = ("quality-gates/dogfood.json", "quality-gates/project.json")
SCHEMA = Path(__file__).resolve().parents[1] / "schemas/flexus-0.1.0.schema.json"
AGENT = json.loads(SCHEMA.read_text(encoding="utf-8"))["$defs"]["agent"]["properties"]
CHOICES = {key: AGENT[key]["enum"] for key in ("model", "effort")}


def _gates(project: Path) -> list[dict]:
    for name in CATALOGS:
        path = project / name
        if path.is_file():
            return [{"id": gate["id"], "stages": gate.get("stages"), "required": gate.get("required", True)}
                    for gate in json.loads(path.read_text(encoding="utf-8"))["gates"]]
    return []


def settings(project: Path) -> dict:
    found = {"file": (project / NAME).is_file(), "choices": CHOICES, "gates": _gates(project), "error": None,
             "models": {harness.name: dict(harness.models) for harness in (ClaudeCode, Codex)},
             "prices": [{key: entry.get(key) for key in ("model", "valid_from", "valid_until", "source", "prices")}
                        for entry in prices.load_table()["entries"]],
             "agents": {}, "profiles": [], "paths": {}, "workflow": None}
    try:
        effective = resolve_config(project)
    except ConfigError as exc:
        return {**found, "error": str(exc)}
    return {**found, **{key: effective[key] for key in ("agents", "profiles", "paths", "workflow")}}


def propose(project: Path, role: str, model: str, effort: str) -> dict:
    """The change of flexus.yaml for one role, as a diff and the commands of a person."""
    if role not in ROLES or model not in CHOICES["model"] or effort not in CHOICES["effort"]:
        raise ValueError("Papel, modelo ou esforço desconhecido.")
    path = project / NAME
    if not path.is_file():
        raise ValueError(f"{NAME} não existe neste projeto.")
    before = path.read_text(encoding="utf-8")
    # Only the one-line form keeps the comments and the rest of the file byte by byte.
    line = re.compile(rf"^(\s+{role}:\s*)\{{([^}}\n]*)\}}", re.M)
    found = line.search(before)
    if not found:
        raise ValueError(f"{NAME} não declara {role} em uma linha. Edite o arquivo à mão.")
    kept = [item.strip() for item in found[2].split(",") if item.strip().split(":")[0] not in ("model", "effort", "")]
    values = ", ".join([*kept, f"model: {model}", f"effort: {effort}"])
    after = before[:found.start()] + f"{found[1]}{{ {values} }}" + before[found.end():]
    agent = resolve_config(project, committed_config=after)["agents"][role]
    if (agent["model"], agent["effort"]) != (model, effort):
        raise ValueError(f"A mudança não produz a configuração pedida em {NAME}.")
    diff = "".join(difflib.unified_diff(before.splitlines(True), after.splitlines(True), f"a/{NAME}", f"b/{NAME}"))
    return {"diff": diff, "commands": [] if not diff else [
        "git apply mudanca.patch", f"git add {NAME}",
        f'git commit -m "chore(config): usar {model}/{effort} em {role}"'],
        "resume": "python ../flexus-runtime/scripts/flexus-worktree.py run --resume --accept-config"}
