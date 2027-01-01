"""Numbers of the panel that go with a message, because the assistant cannot read the records of the Runner.

The keys are in Portuguese: the person reads this text before sending it.
"""
from __future__ import annotations

import json
import re

from flexus_config import workflows
from panel.source import Source
from runner.records.telemetry import mask

MAXIMUM = 12000
RECENT = 8
TASK = re.compile(r"\bT\d{3}\b")


def _round(value: float | None, digits: int = 2) -> float | None:
    return None if value is None else round(value, digits)


def _minutes(seconds: float | None) -> float | None:
    return None if seconds is None else round(seconds / 60, 1)


def _costs(source: Source) -> dict:
    found = source.costs()["delivery"]
    if not found:
        return {}
    time, reviews, typical = source.performance(), source.quality(), found["typical"]
    kinds: dict[str, float] = {}
    for own in found["parts"]["roles"].values():
        for kind, value in own.items():
            kinds[kind] = kinds.get(kind, 0) + value
    return {"custo_total_usd": _round(found["total"]), "sessoes": found["sessions"],
            "sessoes_sem_custo": found["without_cost"], "custo_mediano_por_entrega_usd": _round(typical["all"]["cost"]),
            "custo_mediano_das_ultimas_entregas_usd": _round(typical["recent"]["cost"]),
            "por_workflow": {name: {"entregas": item["of"], "custo_mediano_usd": _round(item["cost"]),
                                    "aprovadas_na_primeira_revisao": f"{item['approved']} de {item['reviewed']}"}
                             for name, item in found["workflows"].items()},
            "custo_por_tipo_de_token_usd": {key: _round(value) for key, value in kinds.items()},
            "custo_por_passagem": {key: {**item, "cost": _round(item["cost"])}
                                   for key, item in found["passes"].items()},
            "ultimas_tarefas": [{"tarefa": item["task"], **{role: _round(cost) for role, cost in item["roles"].items()}}
                                for item in found["tasks"][:RECENT]],
            "por_papel_modelo_e_esforco": [
                {"papel": item["role"], "modelo": item["model"], "esforco": item["effort"], "sessoes": item["sessions"],
                 "custo_mediano_usd": _round(item["cost"]), "minutos_medianos": _minutes(item["seconds"])}
                for item in source.workflows()["history"] if item["sessions"] >= 5],
            "rodada_de_gates_minutos": {key: _minutes(value)
                                        for key, value in (time["rounds"]["elapsed"] or {}).items()},
            "gate_que_segura_a_rodada": [
                {"gate": item["gate"], "rodadas": item["rounds"], "minutos_sozinho": _minutes(item["alone"])}
                for item in time["rounds"]["held"]],
            "aprovadas_na_primeira_revisao": reviews["first_review"]}


def _failures(source: Source) -> dict:
    found = source.status()
    return {"avisos": [{key: item.get(key) for key in ("kind", "task", "cause", "text") if item.get(key)}
                       for item in found["attention"]],
            "ultimos_ciclos": [{"ciclo": item["cycle"], "tarefa": item["task"], "estado": item["state"],
                                "causa": item["cause"], "correcoes": item["corrections"],
                                "recuperacoes": item["recoveries"],
                                "gates_reprovados": [gate["gate"] for gate in item["gates"]
                                                     if gate["status"] != "PASS"]}
                               for item in found["cycles"][:RECENT]]}


def _backlog(source: Source) -> dict:
    found = source.tasks()
    return {"proxima": found["next"], "impedem_o_runner": found["blocking"],
            "abertas": [{"tarefa": item["id"], "titulo": item["title"], "estado": item["state"],
                         "falta": item["missing"], "espera_pessoa": item["awaits"],
                         "workflow": item["workflow"]["name"]}
                        for item in found["tasks"] if item["state"] != "DONE"],
            "ultimas_concluidas": [{"tarefa": item["id"], "titulo": item["title"], "custo_usd": _round(item["cost"])}
                                   for item in found["done"][:RECENT]]}


def _workflows(source: Source) -> dict:
    """The workflows of the project, with the mark that a person writes in the backlog to choose each one."""
    marks = {workflows.LIGHTWEIGHT: "[TRIVIAL] motivo", workflows.STANDARD: None}
    return {flow["id"]: {"marca": marks.get(flow["id"], f"[FLUXO:{flow['id']}] motivo"), "etapas": flow["roles"],
                         "gates": flow["gates"], "correcoes": flow["corrections"]}
            for flow in source.workflows()["flows"]}


def _specification(source: Source) -> dict:
    names = [int(item["id"][1:]) for item in source.tasks()["tasks"]]
    return {"proximo_id_livre": f"T{max(names, default=0) + 1:03d}", "workflows": _workflows(source),
            **_backlog(source)}


def _findings(source: Source) -> dict:
    found = source.quality()
    return {"problemas_por_categoria": {str(key): value for key, value in found["category"].items()},
            "ultimos_problemas": [{key: item[key] for key in ("task", "severity", "category", "file", "problem")}
                                  for item in found["findings"][:RECENT]]}


def _task(source: Source, name: str) -> dict:
    found = source.task(name)
    cycles = [{"ciclo": item["cycle"], "finalidade": item["purpose"], "resultado": item["result"],
               "causa": item["cause"], "custo_usd": _round(item["cost"]), "minutos": _minutes(item["seconds"]),
               "etapas": [{key: value for key, value in step.items() if value not in (None, [], False)
                           and key in ("kind", "role", "result", "pass", "failed", "verdict", "cause", "round")}
                          for step in item["steps"]]} for item in found["history"][:3]]
    task = found["task"]
    return {"titulo": task and task["title"], "estado": task and task["state"], "falta": task and task["missing"],
            "workflow": task and task["workflow"]["name"],
            "documentos": task and task["links"], "ciclos": cycles}


# Data of each skill, by the name of its file. The others only receive the tasks that the message names.
SKILLS = {"costs": _costs, "debug": _failures, "plan": _backlog, "specify": _specification, "review": _findings}


def build(source: Source, skill: str, text: str) -> str:
    """The text that goes with the message, or an empty one. The last items leave first when it does not fit."""
    found = {name: _task(source, name) for name in list(dict.fromkeys(TASK.findall(text)))[:2]}
    found = {name: value for name, value in found.items() if value["titulo"] or value["ciclos"]}
    if skill in SKILLS:
        found.update(SKILLS[skill](source))
    while found:
        written = mask(json.dumps(found, ensure_ascii=False, indent=1))
        if len(written) <= MAXIMUM:
            return written
        found.popitem()
    return ""
