"""What the promoted runtime accepts. The cycle runs from it, and the panel from the development checkout."""
from __future__ import annotations

import ast
import json
import os
from pathlib import Path
import shlex
import subprocess

from jsonschema import Draft202012Validator

SCHEMA = "schemas/flexus-0.1.0.schema.json"
SCRIPT = "scripts/flexus-worktree.py"
PROVIDERS = {"claude-code": "providers/claude_code.py", "codex": "providers/codex.py"}


def _models(path: Path) -> dict:
    """The aliases of a harness, read as a literal: the module of another version is never imported."""
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, ast.Assign) and [getattr(name, "id", None) for name in item.targets] == ["models"]:
                    return ast.literal_eval(item.value)
    return {}


def read(path: Path | None) -> dict | None:
    """Commit, aliases and configuration schema of the runtime, or None when it cannot be read."""
    if path is None:
        return None
    try:
        schema = json.loads((path / SCHEMA).read_text(encoding="utf-8"))
        models = {name: _models(path / file) for name, file in PROVIDERS.items() if (path / file).is_file()}
    except (OSError, ValueError, SyntaxError):
        return None
    commit = subprocess.run(["git", "-C", str(path), "rev-parse", "--short", "HEAD"], capture_output=True, text=True)
    return {"path": path, "commit": commit.stdout.strip() or None, "models": models, "schema": schema}


def _common(path: Path) -> Path:
    """The Git directory shared by every worktree of a repository."""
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


def accepts(runtime: dict, model: str) -> bool:
    """Whether the schema of the runtime allows this value as the model of a role."""
    found = {"agents": {"developer": {"model": model}}}
    return next(Draft202012Validator(runtime["schema"]).iter_errors(found), None) is None


def alias_of(runtime: dict, harness: str, model: str, current: str) -> str | None:
    """An alias that the runtime resolves to this version, the current one of the role when it does."""
    names = [alias for alias, version in runtime["models"].get(harness, {}).items() if version == model]
    return current if current in names else next(iter(names), None)
