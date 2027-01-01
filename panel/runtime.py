"""What the promoted runtime accepts. The cycle runs from it, and the panel from the development checkout."""
from __future__ import annotations

import ast
import datetime
import functools
import json
import os
from pathlib import Path
import re
import shlex
import subprocess

from jsonschema import Draft202012Validator

from flexus_config.configuration import ConfigError, validate
from panel.editing import NAME
from runner.cycle.backlog import parse_tasks
from runner.gates.gates import METHODOLOGY_CATALOG
from runner.records.moments import MOMENT
from runner.runtimes import COMMIT

OWN = Path(__file__).resolve().parents[1]
SCHEMA = "schemas/flexus-0.1.0.schema.json"
SCRIPT = "scripts/flexus-worktree.py"
PROVIDERS = {"claude-code": "providers/claude_code.py", "codex": "providers/codex.py"}


def _declared(path: Path, attribute: str) -> dict:
    """An attribute of a harness, read as a literal: the module of another version is never imported."""
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, ast.Assign) and [getattr(name, "id", None) for name in item.targets] == [attribute]:
                    return ast.literal_eval(item.value)
    return {}


def _git(path: Path, *arguments: str) -> str:
    """The answer of Git, or nothing when it refuses."""
    found = subprocess.run(["git", "-C", str(path), *arguments], capture_output=True, text=True, encoding="utf-8")
    return "" if found.returncode else found.stdout.strip()


def _promoted_at(path: Path) -> str | None:
    """When the worktree received its commit: the promotion only moves its HEAD."""
    moment = re.search(r"@\{(\d+)\}", _git(path, "reflog", "-1", "--date=unix", "--format=%gd"))
    return moment and datetime.datetime.fromtimestamp(int(moment[1]), datetime.timezone.utc).strftime(MOMENT)


def read(path: Path | None) -> dict | None:
    """Commit, aliases, review patterns and configuration schema of the runtime, or None when it cannot be read."""
    if path is None:
        return None
    try:
        schema = json.loads((path / SCHEMA).read_text(encoding="utf-8"))
        files = {name: path / file for name, file in PROVIDERS.items() if (path / file).is_file()}
        models, reviews = ({name: _declared(file, attribute) for name, file in files.items()}
                           for attribute in ("models", "reviews"))
    except (OSError, ValueError, SyntaxError):
        return None
    return {"path": path, "commit": _git(path, "rev-parse", "--short", "HEAD") or None, "models": models, "reviews": reviews,
            "schema": schema, "workflows": "workflows" in schema.get("properties", {}),
            "own_agents": "agents" in schema.get("$defs", {}).get("workflow", {}).get("properties", {})}


def reads_marks(path: Path | None) -> bool:
    """Whether the runtime knows the workflows. An older one ignores the mark of a task without a word."""
    found = read(path)
    return found is None or found["workflows"]


def methodology(path: Path | None) -> list[dict]:
    """The catalog of the gates that Flexus runs in every delivery, whatever the catalog of the project has."""
    file = next(root / METHODOLOGY_CATALOG for root in (path, OWN) if root and (root / METHODOLOGY_CATALOG).is_file())
    return json.loads(file.read_text(encoding="utf-8"))["gates"]


def gates(path: Path | None) -> list[str]:
    """The names of the gates of methodology."""
    return [gate["id"] for gate in methodology(path)]


def pin(path: Path, project: Path, wanted: str | None) -> dict | None:
    """The version that a project fixes. The Runner refuses the cycle when it is not a validated one."""
    if _common(project) == _common(path):
        return None
    active = _git(path, "rev-parse", "HEAD")
    validated = (isinstance(wanted, str) and COMMIT.fullmatch(wanted) is not None
                 and _git(path, "for-each-ref", "--format=%(objectname)", f"refs/flexus/validated/{wanted}") == wanted)
    return {"wanted": wanted, "active": active, "accepted": wanted == active or validated}


def details(path: Path, project: Path, backlog: str) -> dict:
    """Since when this version runs and, for Flexus itself, what its development has and the runtime does not."""
    found = {"promoted_at": _promoted_at(path), "ahead": None}
    if _common(project) == _common(path):
        base = _git(path, "rev-parse", "HEAD")
        done = [{task.id for task in parse_tasks(_git(project, "show", f"{revision}:{backlog}"))
                 if task.state == "DONE"} for revision in (base, "HEAD")]
        found["ahead"] = {"commits": int(_git(project, "rev-list", "--count", f"{base}..HEAD") or 0),
                          "tasks": sorted(done[1] - done[0])}
    return found


@functools.lru_cache(maxsize=None)
def _common(path: Path) -> Path:
    """The Git directory shared by every worktree of a repository, which does not change while the panel runs."""
    found = subprocess.run(["git", "-C", str(path), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                           check=True, capture_output=True, text=True).stdout.strip()
    return Path(found).resolve()


def arguments(path: Path, project: Path, action: str, *options: str) -> list[str]:
    """Arguments of the runtime command for this project. It refuses --project-dir with Flexus itself."""
    target = [] if _common(project) == _common(path) else ["--project-dir", str(project)]
    return [action, *target, *options]


def text(path: Path, project: Path, action: str, *options: str) -> str:
    """The same command as a person writes it in the root of the project."""
    script = os.path.relpath(path / SCRIPT, project)
    return shlex.join(["python", script, *arguments(path, project, action, *options)])


def accepts(runtime: dict, model: str, role: str = "developer") -> bool:
    """Whether the schema of the runtime allows this value as the model of a role, and the role itself."""
    found = {"agents": {role: {"model": model}}}
    return next(Draft202012Validator(runtime["schema"]).iter_errors(found), None) is None


def refusal(runtime: dict, data: dict) -> str | None:
    """Why the runtime would refuse this configuration, as it would say it."""
    try:
        validate(data, Draft202012Validator(runtime["schema"]), NAME)
    except ConfigError as exc:
        return str(exc)
    return None


def alias_of(runtime: dict, harness: str, model: str, current: str) -> str | None:
    """An alias that the runtime resolves to this version, the current one of the role when it does."""
    names = [alias for alias, version in runtime["models"].get(harness, {}).items() if version == model]
    return current if current in names else next(iter(names), None)
