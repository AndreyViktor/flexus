"""Resolve Flexus project settings without executing project commands."""

from __future__ import annotations

import json
from pathlib import Path, PureWindowsPath

from jsonschema import Draft202012Validator
import yaml


CHECKOUT = Path(__file__).resolve().parents[1]
SCHEMA = CHECKOUT / "schemas/flexus-0.1.0.schema.json"
DEFAULTS = CHECKOUT / "defaults/flexus-0.1.0.json"
DEPENDENCY_GROUPS = ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies")


class ConfigError(ValueError):
    """A configuration or detection input cannot be resolved safely."""


class YamlStructureError(yaml.MarkedYAMLError):
    """A rejected YAML construct with a safe diagnostic."""


class StrictLoader(yaml.SafeLoader):
    def compose_node(self, parent, index):
        event = self.peek_event()
        if getattr(event, "anchor", None) is not None:
            raise YamlStructureError(problem="âncoras e aliases são inválidos", problem_mark=event.start_mark)
        return super().compose_node(parent, index)

    def construct_mapping(self, node, deep=False):
        seen = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str) or key in seen:
                raise YamlStructureError(problem="chave inválida ou duplicada", problem_mark=key_node.start_mark)
            seen.add(key)
        return super().construct_mapping(node, deep=deep)


def inside_project(root: Path, path: Path, label: str) -> Path:
    try:
        resolved = path.resolve()
        resolved.relative_to(root)
    except (ValueError, OSError, RuntimeError) as exc:
        raise ConfigError(f"{label}: use um caminho resolvível dentro do projeto.") from exc
    return resolved


def read_text(path: Path, label: str) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise ConfigError(f"{label}: não foi possível ler o arquivo como UTF-8.") from exc


def read_project_config(root: Path, validator: Draft202012Validator, content: str | None = None) -> dict:
    if content is None:
        path = inside_project(root, root / "flexus.yaml", "flexus.yaml")
        if not path.exists() and not (root / "flexus.yaml").is_symlink():
            return {}
        content = read_text(path, "flexus.yaml")
    try:
        project = yaml.load(content, Loader=StrictLoader)
    except (yaml.YAMLError, ValueError, RecursionError) as exc:
        location = ""
        mark = getattr(exc, "problem_mark", None)
        if mark is not None:
            location = f" (linha {mark.line + 1}, coluna {mark.column + 1})"
        detail = f" — {exc.problem}" if isinstance(exc, YamlStructureError) else ""
        raise ConfigError(f"flexus.yaml: YAML inválido{location}{detail}.") from None
    validate(project, validator, "flexus.yaml")
    return project


def project_declares(project_dir: Path, field: str) -> bool:
    """Whether flexus.yaml sets the field instead of taking the default, to name where a value came from."""
    validator = Draft202012Validator(json.loads(SCHEMA.read_text(encoding="utf-8")))
    return field in read_project_config(project_dir.resolve(), validator)


def validate(data: object, validator: Draft202012Validator, source: str) -> None:
    error = next(validator.iter_errors(data), None)
    if error is None:
        return
    field = ".".join(map(str, error.absolute_path))
    context = f"{source}.{field}" if field else source
    if error.validator == "additionalProperties":
        # Name the unknown field itself, so the message points at what to remove.
        known = error.schema.get("properties", {})
        extra = sorted(key for key in error.instance if key not in known)
        if extra:
            context = f"{context}.{extra[0]}"
        message = "campo desconhecido"
    elif error.validator == "type" and not field:
        message = "esperava um objeto"
    else:
        message = "valor fora do contrato Flexus 0.1.0"
    raise ConfigError(f"{context}: {message}.")


def unique_json_object(pairs: list) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def read_manifest(path: Path, label: str) -> dict:
    content = read_text(path, label)
    try:
        manifest = json.loads(content, object_pairs_hook=unique_json_object)
    except (ValueError, RecursionError):
        raise ConfigError(f"{label}: JSON inválido ou com chaves duplicadas.") from None
    if not isinstance(manifest, dict):
        raise ConfigError(f"{label}: esperava um objeto JSON.")
    return manifest


def direct_dependencies(root: Path) -> set[str]:
    manifest = inside_project(root, root / "package.json", "package.json")
    label = "package.json"
    if manifest.exists() or (root / label).is_symlink():
        metadata = read_manifest(manifest, label)
    else:
        label = "package-lock.json"
        lockfile = inside_project(root, root / label, label)
        if not lockfile.exists() and not (root / label).is_symlink():
            return set()
        lock = read_manifest(lockfile, label)
        version = lock.get("lockfileVersion")
        if type(version) is not int or version not in {1, 2, 3}:
            raise ConfigError(f"{label}: versão de lockfile inválida ou desconhecida.")
        if version == 1:
            return set()
        packages = lock.get("packages", {})
        if not isinstance(packages, dict) or not isinstance(packages.get("", {}), dict):
            raise ConfigError(f"{label}: metadados do pacote raiz inválidos.")
        metadata = packages.get("", {})

    dependencies = set()
    for group in DEPENDENCY_GROUPS:
        entries = metadata.get(group, {})
        if not isinstance(entries, dict) or any(not isinstance(value, str) for value in entries.values()):
            raise ConfigError(f"{label}: grupo {group} inválido.")
        dependencies.update(entries)
    return dependencies


def detect_profiles(root: Path) -> list[str]:
    dependencies = direct_dependencies(root)
    typescript = "typescript" in dependencies or any(
        inside_project(root, path, path.name).is_file() for path in sorted(root.glob("tsconfig*.json"))
    )
    native = inside_project(root, root / "native", "native")
    swift_manifests = [root / "Package.swift", native / "Package.swift", *sorted(native.glob("*/Package.swift"))]
    swift = any(inside_project(root, path, "Package.swift").is_file() for path in swift_manifests)
    evidence = {
        "typescript": typescript,
        "react": "react" in dependencies,
        "electron": "electron" in dependencies,
        "swift": swift,
    }
    return [profile for profile, detected in evidence.items() if detected]


def validate_document_paths(root: Path, paths: dict) -> None:
    destinations = set()
    for document, path in paths.items():
        label = f"paths.{document}"
        if any(part in {"", ".", ".."} for part in path.split("/")):
            raise ConfigError(f"{label}: use um caminho relativo sem segmentos vazios, '.' ou '..'.")
        if any(part.endswith((" ", ".")) or PureWindowsPath(part).is_reserved() for part in path.split("/")):
            raise ConfigError(f"{label}: use segmentos de caminho válidos em Unix e Windows.")
        resolved = inside_project(root, root / path, label)
        if resolved.exists() and not resolved.is_file():
            raise ConfigError(f"{label}: esperava um arquivo Markdown.")
        destination = str(resolved.relative_to(root)).casefold()
        if destination in destinations:
            raise ConfigError(f"{label}: documentos precisam ter caminhos distintos.")
        destinations.add(destination)


def resolve_config(project_dir: Path, *, profile_override: list[str] | None = None,
                   committed_config: str | None = None) -> dict:
    try:
        root = project_dir.resolve()
    except (OSError, RuntimeError):
        raise ConfigError("A raiz informada precisa ser um diretório resolvível.") from None
    if not root.is_dir():
        raise ConfigError("A raiz informada precisa ser um diretório existente.")

    validator = Draft202012Validator(json.loads(SCHEMA.read_text(encoding="utf-8")))
    defaults = json.loads(DEFAULTS.read_text(encoding="utf-8"))
    validate(defaults, validator, "defaults")
    project = read_project_config(root, validator, committed_config)

    profiles = project.get("profiles", defaults["profiles"])
    if profile_override is not None:
        if not isinstance(profile_override, list):
            raise ConfigError("override.profiles: informe uma lista explícita.")
        validate({"profiles": profile_override}, validator, "override")
        profiles = profile_override

    paths = {**defaults["paths"], **project.get("paths", {})}
    # During resume the working files are still the interrupted session's. The caller
    # validates them with the regular resolver after restoring the committed tree.
    if committed_config is None:
        validate_document_paths(root, paths)
    project_agents = project.get("agents", {})
    agents = {
        role: {**agent, **project_agents.get(role, {})}
        for role, agent in defaults["agents"].items()
    }
    # import interno: workflows importa este módulo, e no topo os dois fariam um ciclo
    from flexus_config.workflows import effective

    return {
        **defaults,
        **project,
        "profiles": detect_profiles(root) if profiles == "auto" else list(profiles),
        "paths": paths,
        "agents": agents,
        "workflows": effective(defaults, project, agents),
    }
