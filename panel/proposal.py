"""Prepare a change of the agents in flexus.yaml. Nothing is written: a person runs the script and makes the commit."""
from __future__ import annotations

import copy
import difflib
import json
from pathlib import Path
import shlex
import subprocess

from jsonschema import Draft202012Validator
import yaml

from flexus_config.configuration import SCHEMA, StrictLoader, resolve_config, validate
from flexus_config.workflows import ALIASES
from panel import runtime as promoted, workflows
from panel.records import STEPS
from providers import HARNESSES, resolve_agent
from runner import prices
from runner.roles import REVIEWER, SECOND_REVIEWER

NAME = "flexus.yaml"
FIELDS = ("model", "effort")
BY_HAND = f"{NAME} tem uma forma que o painel não edita. Mude o arquivo à mão."


def _find(node, key: str):
    return next((value for name, value in node.value if name.value == key), None)


def _end(node) -> int:
    """End of the last value inside a node. The mark of a block mapping already includes what follows it."""
    while isinstance(node, yaml.MappingNode) and not node.flow_style and node.value:
        node = node.value[-1][1]
    return node.end_mark.index


def _line(text: str, index: int) -> int:
    """Start of the line after this position."""
    found = text.find("\n", index)
    return len(text) if found < 0 else found + 1


def _put(text: str, node: yaml.MappingNode, key: str, literal: str | None) -> str:
    """Replace or add one key of a mapping, or remove it with None, and keep every other byte."""
    place = next((index for index, (name, _) in enumerate(node.value) if name.value == key), None)
    if place is not None:
        name, value = node.value[place]
        if literal is not None:
            return text[:value.start_mark.index] + literal + text[value.end_mark.index:]
        if not node.flow_style:
            return text[:text.rfind("\n", 0, name.start_mark.index) + 1] + text[_line(text, _end(value)):]
        if place + 1 < len(node.value):
            return text[:name.start_mark.index] + text[node.value[place + 1][0].start_mark.index:]
        start = node.value[place - 1][1].end_mark.index if place else name.start_mark.index
        return text[:start] + text[value.end_mark.index:]
    if literal is None:
        return text
    if node.flow_style:
        if not node.value:
            return f"{text[:node.start_mark.index]}{{ {key}: {literal} }}{text[node.end_mark.index:]}"
        end = _end(node.value[-1][1])
        return f"{text[:end]}, {key}: {literal}{text[end:]}"
    end = _line(text, _end(node))
    before = text[:end] if text[:end].endswith("\n") else text[:end] + "\n"
    return f"{before}{' ' * node.start_mark.column}{key}: {literal}\n{text[end:]}"


def _edit(text: str, role: str, values: dict) -> str:
    """Write the model and the effort of one role."""
    literal = "{ " + ", ".join(f"{key}: {value}" for key, value in values.items() if value) + " }"
    root = yaml.compose(text, Loader=StrictLoader)
    if root is None or (isinstance(root, yaml.MappingNode) and _find(root, "agents") is None):
        return (text if not text or text.endswith("\n") else text + "\n") + f"agents:\n  {role}: {literal}\n"
    for key in FIELDS:
        agents = _find(yaml.compose(text, Loader=StrictLoader), "agents")
        if not isinstance(agents, yaml.MappingNode):
            raise ValueError(BY_HAND)
        agent = _find(agents, role)
        if agent is None:
            return _put(text, agents, role, literal)
        if not isinstance(agent, yaml.MappingNode):
            raise ValueError(BY_HAND)
        text = _put(text, agent, key, values[key])
    return text


def _uncommitted(project: Path) -> bool:
    """Whether the file is not the one of the last commit. The question takes no lock from a running cycle."""
    return bool(subprocess.run(["git", "--no-optional-locks", "-C", str(project), "status", "--porcelain", "--", NAME],
                               capture_output=True, check=True).stdout)


def _script(project: Path, diff: str, title: str) -> str:
    """Each step only runs after the one before it, and the commit has this file and nothing else.

    With --index, Git refuses a file that is no longer the one of the diff, in the directory or in the index.
    """
    steps = (f"cd {shlex.quote(str(project))}", "git apply --index <<'FIM'",
             f"git commit -m {shlex.quote(title)} -- {NAME}")
    return f"{' && '.join(steps)}\n{diff}FIM\n"


def _diff(before: str | None, after: str) -> str:
    lines = difflib.unified_diff((before or "").splitlines(True), after.splitlines(True),
                                 "/dev/null" if before is None else f"a/{NAME}", f"b/{NAME}")
    return "".join(line if line.endswith("\n") else f"{line}\n\\ No newline at end of file\n" for line in lines)


def _checked(changes: object) -> dict:
    if not isinstance(changes, dict) or not changes or set(changes) - set(STEPS) or any(
            not isinstance(values, dict) or set(values) != set(FIELDS) or not isinstance(values["model"], str)
            or not isinstance(values["effort"], (str, type(None))) for values in changes.values()):
        raise ValueError("Informe modelo e esforço de papéis conhecidos.")
    return {role: changes[role] for role in STEPS if role in changes}


def _repeated(chosen: dict, agents: dict) -> str | None:
    """The version that both reviews would use after the change. The Runner then refuses the most careful workflow."""
    if not {REVIEWER, SECOND_REVIEWER} & set(chosen):
        return None
    first, second = ((agents[role]["harness"], chosen.get(role, agents[role])["model"])
                     for role in (REVIEWER, SECOND_REVIEWER))
    return first[1] if first == second else None


def _notes(chosen: dict, runtime: dict | None, running: str | None, execution: dict | None, trial: bool,
           repeated: str | None, uncommitted: bool) -> list[dict]:
    """What the person needs to know before applying, the state of the runtime first."""
    notes = []
    if not chosen:
        return notes
    if uncommitted:
        notes.append(("critical", f"{NAME} tem mudanças sem commit, e elas entrariam junto. Faça o commit delas ou "
                                  "desfaça antes de preparar esta."))
    if runtime is None:
        notes.append(("warning", "Runtime promovido não encontrado: não dá para saber se ele aceita a mudança."))
    if absent := [role for role, item in chosen.items() if item["absent"]]:
        notes.append(("critical", f"O runtime promovido ({runtime['commit']}) não conhece a etapa {', '.join(absent)} "
                                  "e recusaria o arquivo inteiro. Promova um runtime com os workflows antes."))
    if repeated:
        notes.append(("critical", f"As duas revisões usariam {repeated}. A segunda precisa de outro modelo, e o Runner "
                                  "recusa uma tarefa do workflow critical enquanto forem iguais."))
    refused = [item["model"] for item in chosen.values() if item["refused"] and not item["absent"]]
    swapped = [item for item in chosen.values() if item["written"] != item["chosen"]]
    if refused:
        notes.append(("critical", f"O runtime promovido ({runtime['commit']}) só aceita alias, e nenhum alias dele usa "
                                  f"{', '.join(refused)}. Promova um runtime com T069 antes de aplicar."))
    if swapped:
        listed = ", ".join(f"{item['written']} é {item['chosen']}" for item in swapped)
        notes.append(("warning", f"O runtime promovido ({runtime['commit']}) só aceita alias. A mudança usa o alias da "
                                 f"mesma versão: {listed}. Depois de promover T069, prepare de novo para fixar a "
                                 "versão."))
    priced = {entry["model"] for entry in prices.load_table()["entries"]}
    unknown = [item["model"] for item in chosen.values() if item["model"] not in priced]
    if unknown:
        notes.append(("warning", f"Sem preço na tabela para {', '.join(unknown)}: o custo estimado fica ausente."))
    if running:
        notes.append(("critical", f"{running} está em execução. Espere o ciclo terminar: um commit agora muda o "
                                  "checkout que ele usa."))
    elif execution:
        notes.append(("warning", f"A execução de {execution['task']} está aberta e guarda os agentes antigos. Para "
                                 "usar os novos nela, retome com o comando abaixo depois do commit."))
    if trial:
        notes.append(("warning", "O experimento ainda tem execuções a fazer. Trocar os agentes agora impede comparar "
                                 "as próximas com as anteriores."))
    return [{"level": level, "text": text} for level, text in notes]


def _title(chosen: dict) -> str:
    if len(chosen) == 1:
        (role, item), = chosen.items()
        return f"chore(config): usar {' '.join(filter(None, (item['written'], item['effort'])))} em {role}"
    return f"chore(config): trocar os agentes de {', '.join(chosen)}"


def _verify(project: Path, before: str | None, after: str, chosen: dict, harness: str) -> None:
    """The new file is valid, differs from the old one only in what was asked, and gives the agents that were asked."""
    expected = copy.deepcopy(yaml.load(before or "", Loader=StrictLoader) or {})
    for role, item in chosen.items():
        agent = expected.setdefault("agents", {}).setdefault(role, {})
        agent.update(model=item["written"], effort=item["effort"])
        if item["effort"] is None:
            del agent["effort"]
    effective = resolve_config(project, committed_config=after)
    if yaml.load(after, Loader=StrictLoader) != expected or any(
            resolve_agent(effective, role, harness).model != item["here"] for role, item in chosen.items()
            # The runtime may give an alias a version other than the one of this checkout.
            if item["written"] == item["chosen"]):
        raise ValueError(BY_HAND)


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
    current = resolve_config(project)["agents"]
    # The schema refuses a value out of the contract before it reaches the text of the file.
    validate({"agents": {role: {key: value for key, value in values.items() if value is not None}
                         for role, values in wanted.items()}},
             Draft202012Validator(json.loads(SCHEMA.read_text(encoding="utf-8"))), NAME)
    after, chosen = before or "", {}
    for role, values in wanted.items():
        if (current[role]["model"], current[role].get("effort")) == (values["model"], values["effort"]):
            continue
        name = harness if current[role]["provider"] == "default" else current[role]["provider"]
        # The rules of the cycle: harness, usable version and supported effort.
        agent = resolve_agent({"agents": {role: {**current[role], **values}}}, role, name)
        written, refused = values["model"], False
        absent = runtime is not None and not any(promoted.accepts(runtime, alias, role) for alias in ALIASES)
        if runtime is not None and not promoted.accepts(runtime, written):
            alias = promoted.alias_of(runtime, name, agent.model, current[role]["model"])
            written, refused = alias or written, alias is None
        kept = (current[role]["model"], current[role].get("effort")) == (written, values["effort"])
        # The cycle resolves an alias with the runtime, which may name another version than this checkout.
        version = (runtime or {}).get("models", {}).get(name, {}).get(values["model"], agent.model)
        if version != agent.model:
            resolve_agent({"agents": {role: {**current[role], **values, "model": version}}}, role, name)
        chosen[role] = {"chosen": values["model"], "model": version, "here": agent.model, "written": written,
                        "effort": values["effort"], "refused": refused or absent, "absent": absent, "kept": kept}
        if kept:
            continue
        after = _edit(after, role, {"model": written, "effort": values["effort"]})
    uncommitted = _uncommitted(project)
    notes = _notes(chosen, runtime, running, execution, trial,
                   _repeated(chosen, workflows.agents(project, runtime, harness)["agents"]), uncommitted)
    # The alias in use already names this version in the runtime, so there is nothing to write yet.
    chosen = {role: item for role, item in chosen.items() if not item["kept"]}
    if chosen:
        _verify(project, before, after, chosen, harness)
    diff = _diff(before, after) if chosen else ""
    applicable = bool(diff) and not uncommitted and not any(item["refused"] for item in chosen.values())
    script = _script(project, diff, _title(chosen)) if applicable else None
    resume = None
    if applicable and execution and not running and runtime:
        resume = promoted.text(runtime["path"], project, "run", "--resume", "--accept-config")
    return {"changes": [{"role": role, "from": {key: current[role].get(key) for key in FIELDS},
                         "to": {"model": item["written"], "effort": item["effort"]}, "version": item["model"]}
                        for role, item in chosen.items()],
            "diff": diff, "script": script, "applicable": applicable, "resume": resume,
            "notes": notes}
