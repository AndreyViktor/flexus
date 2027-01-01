"""Prepare a change of the agents in flexus.yaml. Nothing is written: a person runs the script and makes the commit."""
from __future__ import annotations

import copy
import difflib
from pathlib import Path
import shlex
import subprocess
from typing import Callable

import yaml

from flexus_config.configuration import ConfigError, StrictLoader, resolve_config, validate
from flexus_config.workflows import ALIASES, CRITICAL, LIGHTWEIGHT, NAMES, STANDARD
from panel import editing, runtime as promoted, workflows
from panel.editing import BY_HAND, FIELDS, NAME
from panel.records import STEPS
from panel.workflows import BASE, WORKFLOW
from providers import resolve_agent
from runner.delivery.roles import REVIEWER, SECOND_REVIEWER
from runner.records import prices

TITLES = {LIGHTWEIGHT: "Leve", STANDARD: "Padrão", CRITICAL: "Crítico"}


def _uncommitted(project: Path) -> bool:
    """Whether the file is not the one of the last commit. The question takes no lock from a running cycle."""
    return bool(subprocess.run(["git", "--no-optional-locks", "-C", str(project), "status", "--porcelain", "--", NAME],
                               capture_output=True, check=True).stdout)


def _script(project: Path, before: str | None, diff: str, title: str) -> str:
    """Each step only runs after the one before it, and the commit has this file and nothing else.

    Git looks for the lines of a diff elsewhere when they moved, and the agents of two workflows may have the same
    lines. So the diff is applied only to the very file that the page read. A new file is refused when it exists.
    """
    apply = f"git apply --index <<'FIM' && git commit -m {shlex.quote(title)} -- {NAME}"
    if before is not None:
        blob = subprocess.run(["git", "-C", str(project), "hash-object", "--stdin"], input=before.encode(),
                              capture_output=True, check=True).stdout.decode().strip()
        apply = (f'if [ "$(git hash-object {NAME})" != {blob} ]; then echo "{NAME} mudou depois da leitura. Prepare a '
                 f'mudança de novo."; false; else {apply}; fi')
    return f"cd {shlex.quote(str(project))} && {apply}\n{diff}FIM\n"


def _diff(before: str | None, after: str) -> str:
    lines = difflib.unified_diff((before or "").splitlines(True), after.splitlines(True),
                                 "/dev/null" if before is None else f"a/{NAME}", f"b/{NAME}")
    return "".join(line if line.endswith("\n") else f"{line}\n\\ No newline at end of file\n" for line in lines)


def _checked(changes: object) -> list[tuple[str, str, dict | None]]:
    """The choices as (scope, role, values). The scope is one workflow or all of them, which is the base.

    Without values, a workflow goes back to the agent of all.
    """
    def valid(scope: str, values: object) -> bool:
        if values is None:
            return scope != BASE
        return (isinstance(values, dict) and set(values) == set(FIELDS) and isinstance(values["model"], str)
                and isinstance(values["effort"], (str, type(None))))

    scopes = (BASE, *NAMES)
    if not isinstance(changes, dict) or not changes or set(changes) - set(scopes) or any(
            not isinstance(roles, dict) or not roles or set(roles) - set(STEPS)
            or not all(valid(scope, values) for values in roles.values()) for scope, roles in changes.items()):
        raise ValueError("Informe modelo e esforço de papéis conhecidos.")
    found = [(scope, role, changes[scope][role]) for scope in scopes for role in STEPS
             if role in changes.get(scope, {})]
    # What leaves the file goes last, so that nothing enters a place that was just emptied.
    return sorted(found, key=lambda item: item[2] is None)


def _path(scope: str, role: str) -> tuple[str, ...]:
    return ("agents", role) if scope == BASE else ("workflows", scope, "agents", role)


def _document(wanted: list[tuple[str, str, dict | None]]) -> dict:
    """The choices alone, in the form of the file."""
    found: dict = {}
    for scope, role, values in wanted:
        if values is not None:
            _set(found, _path(scope, role), values)
    return found


def _set(data: dict, path: tuple[str, ...], values: dict) -> None:
    for key in path:
        data = data.setdefault(key, {})
    data.update(values)
    if data.get("effort", "") is None:
        del data["effort"]


def _edited(edit: Callable, text: str, *arguments: object) -> str:
    """The text after one edit. The file was valid, so an error of YAML now means a form that the edit does not know."""
    try:
        return edit(text, *arguments)
    except yaml.YAMLError:
        raise ValueError(BY_HAND) from None


def _choice(current: dict, role: str, values: dict, runtime: dict | None, harness: str) -> dict:
    """What a choice writes and which version it runs, by the rules of the cycle and by what the runtime accepts."""
    name = harness if current["provider"] == "default" else current["provider"]
    # A chosen model is declared, so the pattern of the reviews no longer applies.
    current = {key: value for key, value in current.items() if key != "review_pattern"}
    # Harness, usable version and supported effort.
    agent = resolve_agent({"agents": {role: {**current, **values}}}, role, name)
    written, refused = values["model"], False
    if runtime is not None and not promoted.accepts(runtime, written):
        alias = promoted.alias_of(runtime, name, agent.model, current["model"])
        written, refused = alias or written, alias is None
    # The cycle resolves an alias with the runtime, which may name another version than this checkout.
    version = (runtime or {}).get("models", {}).get(name, {}).get(values["model"], agent.model)
    if version != agent.model:
        resolve_agent({"agents": {role: {**current, **values, "model": version}}}, role, name)
    absent = runtime is not None and not any(promoted.accepts(runtime, alias, role) for alias in ALIASES)
    return {"chosen": values["model"], "model": version, "written": written, "effort": values["effort"],
            "refused": refused, "absent": absent}


def _notes(chosen: list[dict], runtime: dict | None, running: str | None, execution: dict | None, trial: bool,
           repeated: list[tuple[str, str]], uncommitted: bool, foreign: bool, refusal: str | None,
           resume: bool) -> list[dict]:
    """What the person needs to know before applying, the state of the runtime first."""
    notes = []
    if not chosen:
        return notes
    agents = [item for item in chosen if not item["removed"]]
    if uncommitted:
        notes.append(("critical", f"{NAME} tem mudanças sem commit, e elas entrariam junto. Faça o commit delas ou "
                                  "desfaça antes de preparar esta."))
    if runtime is None:
        notes.append(("warning", "Runtime promovido não encontrado: não dá para saber se ele aceita a mudança."))
    if foreign:
        notes.append(("critical", f"O runtime promovido ({runtime['commit']}) não aceita um agente só de um workflow e "
                                  "recusaria o arquivo inteiro. Promova um runtime com T070 antes."))
    if absent := list(dict.fromkeys(item["role"] for item in agents if item["absent"])):
        notes.append(("critical", f"O runtime promovido ({runtime['commit']}) não conhece a etapa {', '.join(absent)} "
                                  "e recusaria o arquivo inteiro. Promova um runtime com os workflows antes."))
    if refusal:
        notes.append(("critical", f"O runtime promovido ({runtime['commit']}) recusaria o arquivo inteiro. {refusal} "
                                  "Promova um runtime mais novo antes."))
    for workflow, model in repeated:
        notes.append(("critical", f"As duas revisões usariam {model}. A segunda precisa de outro modelo, e o Runner "
                                  f"recusa uma tarefa do workflow {TITLES[workflow]} enquanto forem iguais."))
    refused = [item["model"] for item in agents if item["refused"] and not item["absent"]]
    swapped = {item["written"]: item["chosen"] for item in agents if item["written"] != item["chosen"]}
    if refused:
        listed = ", ".join(dict.fromkeys(refused))
        notes.append(("critical", f"O runtime promovido ({runtime['commit']}) só aceita alias, e nenhum alias dele usa "
                                  f"{listed}. Promova um runtime com T069 antes de aplicar."))
    if swapped:
        listed = ", ".join(f"{alias} é {version}" for alias, version in swapped.items())
        notes.append(("warning", f"O runtime promovido ({runtime['commit']}) só aceita alias. A mudança usa o alias da "
                                 f"mesma versão: {listed}. Depois de promover T069, prepare de novo para fixar a "
                                 "versão."))
    priced = {entry["model"] for entry in prices.load_table()["entries"]}
    unknown = [item["model"] for item in agents if item["model"] not in priced]
    if unknown:
        notes.append(("warning", f"Sem preço na tabela para {', '.join(dict.fromkeys(unknown))}: o custo estimado fica "
                                 "ausente."))
    if running:
        notes.append(("critical", f"{running} está em execução. Espere o ciclo terminar: um commit agora muda o "
                                  "checkout que ele usa."))
    elif execution:
        notes.append(("warning", f"A execução de {execution['task']} está aberta e guarda os agentes antigos."
                                 + " Para usar os novos nela, retome com o comando abaixo depois do commit." * resume))
    if trial:
        notes.append(("warning", "O experimento ainda tem execuções a fazer. Trocar os agentes agora impede comparar "
                                 "as próximas com as anteriores."))
    return [{"level": level, "text": text} for level, text in notes]


def _title(chosen: list[dict]) -> str:
    if len(chosen) > 1:
        return f"chore(config): trocar os agentes de {', '.join(dict.fromkeys(item['role'] for item in chosen))}"
    item, = chosen
    if item["removed"]:
        return f"chore(config): usar em {item['role']} do perfil {item['scope']} o agente de todos"
    where = "" if item["scope"] == BASE else f" do perfil {item['scope']}"
    return f"chore(config): usar {' '.join(filter(None, (item['written'], item['effort'])))} em {item['role']}{where}"


def _pairs(before: dict, after: dict) -> list[tuple[str, str, dict, dict]]:
    """Each step of each workflow, before and after. Only its agents change, never its roles."""
    return [(old["id"], role, old["agents"][role], new["agents"][role])
            for old, new in zip(before["flows"], after["flows"]) for role in new["roles"]]


def _verify(text: str, data: dict, chosen: list[dict], before: dict, after: dict) -> None:
    """The new file is valid, differs from the old one only in what was asked, and gives the agents that were asked."""
    if yaml.load(text, Loader=StrictLoader) != data:
        raise ValueError(BY_HAND)
    if after["error"]:
        raise ConfigError(after["error"])
    flows = {flow["id"]: flow["agents"] for flow in after["flows"]}
    for item in (item for item in chosen if not item["removed"]):
        scope, role = item["scope"], item["role"]
        used = (after["agents"] if scope == BASE else flows[scope])[role]
        if item["effort"] is None and used["effort"]:
            raise ValueError(f"No workflow {TITLES[scope]}, {role} herda o esforço {used['effort']} do agente de "
                             "todos. Escolha um esforço.")
        if (used["configured"], used["effort"]) != (item["written"], item["effort"]):
            raise ValueError(BY_HAND)
    # A workflow that inherits a part of its agent may not accept the rest of the new one.
    for name, role, old, new in _pairs(before, after):
        if new["error"] and not old["error"]:
            raise ValueError(f"Workflow {TITLES[name]}: {new['error']}")


def _effects(before: dict, after: dict, chosen: list[dict]) -> list[dict]:
    """The agents that really change, with the workflows of each one. Equal changes are one."""
    def side(agent: dict) -> dict:
        return {"model": agent["configured"], "effort": agent["effort"], "own": agent["origin"] == WORKFLOW}

    pairs, found = _pairs(before, after), []
    for role in STEPS:
        reached = [(name, old, new) for name, step, old, new in pairs if step == role and side(old) != side(new)]
        if not reached and any((item["scope"], item["role"]) == (BASE, role) for item in chosen):
            # Every workflow with this step has an agent of its own.
            reached = [(None, before["agents"][role], after["agents"][role])]
        for name, old, new in reached:
            change = {"role": role, "from": side(old), "to": side(new), "version": new["model"]}
            same = next((item for item in found if all(item[key] == change[key] for key in change)), None)
            if same is None:
                found.append(same := {**change, "where": []})
            same["where"] += [name] if name else []
    return found


def _repeated(after: dict, chosen: list[dict]) -> list[tuple[str, str]]:
    """Workflows whose two reviews would use the same version. The Runner then refuses their tasks."""
    touched = {item["scope"] for item in chosen if item["role"] in (REVIEWER, SECOND_REVIEWER)}
    found = []
    for flow in after["flows"]:
        if SECOND_REVIEWER in flow["roles"] and touched & {BASE, flow["id"]}:
            first, second = (flow["agents"][role] for role in (REVIEWER, SECOND_REVIEWER))
            if (first["harness"], first["model"]) == (second["harness"], second["model"]):
                found.append((flow["id"], first["model"]))
    return found


def propose(project: Path, changes: object, runtime: dict | None, *, harness: str = "claude-code",
            running: str | None = None, execution: dict | None = None, trial: bool = False) -> dict:
    """The diff of flexus.yaml, the script that applies it and what to know before that.

    The harness is the one that a role without a provider inherits.
    """
    wanted = _checked(changes)
    path = project / NAME
    before = path.read_bytes().decode() if path.is_file() else None
    if before and "\r" in before:
        raise ValueError(BY_HAND)
    effective, data = resolve_config(project), copy.deepcopy(workflows.written(project))
    # The schema refuses a value out of the contract before it reaches the text of the file.
    validate(_document(wanted), workflows.validator(), NAME)
    text, chosen, idle = before or "", [], []
    for scope, role, values in wanted:
        agents = (effective if scope == BASE else effective["workflows"][scope])["agents"]
        if role not in agents:
            raise ValueError(f"O workflow {TITLES[scope]} não tem a etapa {role}.")
        place, current = _path(scope, role), agents[role]
        own = {} if scope == BASE else data.get("workflows", {}).get(scope, {}).get("agents", {}).get(role)
        item = {"scope": scope, "role": role, "removed": values is None, "kept": False}
        if values is None:
            if own is None:
                idle.append([scope, role])
                continue
            chosen.append(item)
            text = _edited(editing.drop, text, place)
            editing.without(data, place)
            continue
        # What the step would use without this choice. A field that the workflow does not have comes from the agent of
        # all, already with the choice made there.
        general = {} if scope == BASE else changes.get(BASE, {}).get(role, {})
        now = {key: value for key, value in {**current, **general, **(own or {})}.items() if key in FIELDS}
        # A review without a declared model runs the pattern of the harness, so that is the version it inherits.
        inherited = harness if current["provider"] == "default" else current["provider"]
        if (current.get("review_pattern") and "model" not in general
                and (pattern := workflows.pattern(runtime, inherited, role))):
            now["model"] = pattern[0]
        if own is not None and all(now.get(key) == values[key] for key in FIELDS):
            idle.append([scope, role])
            continue
        item.update(_choice(current, role, values, runtime, harness))
        chosen.append(item)
        new = {"model": item["written"], "effort": item["effort"]}
        if scope != BASE and own is not None:
            # A field that the workflow inherits, and that nobody changed, stays inherited.
            new = {key: value for key, value in new.items() if key in own or value != now.get(key)}
        # The alias in use already names this version in the runtime, so there is nothing to write yet.
        item["kept"] = own is not None and all(now.get(key) == value for key, value in new.items())
        if not item["kept"]:
            text = _edited(editing.write, text, place, new)
            _set(data, place, new)
    every, chosen = chosen, [item for item in chosen if not item["kept"]]
    old = workflows.agents(project, runtime, harness)
    new = workflows.agents(project, runtime, harness, text) if chosen else old
    if chosen:
        _verify(text, data, chosen, old, new)
    uncommitted, repeated = _uncommitted(project), _repeated(new, every)
    foreign = bool(runtime) and not runtime["own_agents"] and any(
        "agents" in flow for flow in data.get("workflows", {}).values())
    unknown = foreign or any(item["refused"] or item["absent"] for item in chosen if not item["removed"])
    refusal = promoted.refusal(runtime, data) if chosen and runtime and not unknown else None
    diff = _diff(before, text) if chosen else ""
    applicable = bool(diff) and not (uncommitted or unknown or refusal or repeated)
    resume = None
    if applicable and execution and not running and runtime:
        resume = promoted.text(runtime["path"], project, "run", "--resume", "--accept-config")
    notes = _notes(every, runtime, running, execution, trial, repeated, uncommitted, foreign, refusal, bool(resume))
    return {"changes": _effects(old, new, chosen), "after": {key: new[key] for key in ("agents", "flows")},
            "idle": idle, "diff": diff, "applicable": applicable, "resume": resume, "notes": notes,
            "script": _script(project, before, diff, _title(chosen)) if applicable else None}
