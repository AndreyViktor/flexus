"""Calibration of the profiles from the baseline report (T042): comparison, exclusions and proposal.

Pure functions over the internal sessions of report.build. Nothing here writes defaults or flexus.yaml: the proposal is
text for a person, who approves or refuses each change.
"""

from __future__ import annotations

from collections import defaultdict

from runner.records import telemetry

# Purposes that never enter the comparison.
APART = ("experiment", "preparation")
PROPOSE, KEEP = "propor", "manter"
BETTER = "menor custo por tarefa aceita sem aprovação menor na primeira revisão"
NO_BETTER = "sem alternativa melhor"


def _order(value) -> tuple:
    return tuple("" if item is None else str(item) for item in value)


def _cost(sessions: list[dict]) -> float:
    return round(sum(session["estimated_cost_usd"] or 0 for session in sessions), 6)


def _restarts(events: list[dict]) -> dict:
    """Reason of the restart that followed each attempt, by (task, attempt)."""
    return {(event["task"], event["previous_attempt"]): event["reason"] for event in events
            if event["event"] == "task_start" and event["previous_attempt"] is not None and event["reason"]}


def apart(session: dict, restarts: dict) -> str | None:
    """Why a session stays out of the comparison: its purpose or a deliberate restart of its attempt."""
    if session["purpose"] in APART:
        return session["purpose"]
    reason = restarts.get((session["task"], session["task_attempt"]))
    return reason if reason is not None and telemetry.REASONS.get(reason) is False else None


def _kept_events(events: list[dict], restarts: dict) -> list[dict]:
    """The events of the attempts that stay in the comparison: those of a separated attempt are dropped.

    Each event belongs to the last task_start of its cycle and task; an event without one stays.
    """
    current, kept = {}, []
    for event in events:
        key = (event["cycle"], event["task"])
        if event["event"] == "task_start":
            current[key] = event
        start = current.get(key)
        if start is None or apart({"purpose": start.get("purpose"), "task": start["task"],
                                   "task_attempt": start.get("task_attempt")}, restarts) is None:
            kept.append(event)
    return kept


def build(sessions: list[dict], events: list[dict], accepted: set, profiles: dict, workflows: dict) -> dict:
    """Comparison rows by (profile, role, alias, effort, review rule), the sessions apart by reason and the proposal per role.

    The alias of a row is the configured model: an alias, an exact version, or None in a record without the field.

    The quality, approval and rework calculations are those of runner.report, imported here because it imports this.
    """
    # import interno: report importa este módulo, e no topo os dois fariam um ciclo
    from runner import report

    restarts = _restarts(events)
    escalated = {(event["cycle"], event["task"], event["session"]) for event in events
                 if event["event"] == "escalation"}
    groups, outside, by_task, kept = defaultdict(list), defaultdict(list), defaultdict(list), []
    for session in sessions:
        reason = apart(session, restarts)
        if reason:
            outside[reason].append(session)
            continue
        kept.append(session)
        by_task[session["task"]].append(session)
    task_ids = sorted({session["task"] for session in kept if session["task"]})
    quality = report._quality(_kept_events(events, restarts), kept, task_ids)
    for session in kept:
        profile = session["workflow"] or profiles.get(session["task"])
        rule = quality["tasks"][session["task"]]["review_rule"] if session["task"] else None
        groups[(profile, session["role"], session["configured"], session["effort"], rule)].append(session)
    comparison = []
    for (profile, role, alias, effort, rule), members in sorted(groups.items(), key=lambda item: _order(item[0])):
        tasks = sorted({session["task"] for session in members if session["task"] in accepted})
        done = [session for session in members if session["task"] in accepted]
        priced = sum(session["estimated_cost_usd"] is not None for session in done)
        cost = _cost(done) if priced else None
        comparison.append({
            "profile": profile, "role": role, "alias": alias, "effort": effort, "review_rule": rule, "sessions": len(members),
            "models": sorted({session["model"] for session in members if session["model"]}), "tasks": len(tasks),
            "priced_sessions": priced, "estimated_cost_usd": cost,
            "cost_per_task_usd": round(cost / len(tasks), 6) if tasks and cost is not None else None,
            "first_review": report._approval(quality, tasks),
            "rework": report._rework([s for task in tasks for s in by_task[task]], done),
            "corrections": sum(quality["tasks"][task]["corrections"] for task in tasks),
            "escalations": sum((s["cycle"], s["task"], s["session"]) in escalated for s in members)})
    excluded = [{"reason": reason, "sessions": len(members), "tasks": len({s["task"] for s in members}),
                 "estimated_cost_usd": _cost(members)} for reason, members in sorted(outside.items())]
    return {"comparison": comparison, "excluded": excluded,
            "proposal": propose(comparison, workflows, report.MINIMUM_TASKS, report.INSUFFICIENT)}


def _cited(row: dict | None, alias, effort, insufficient: str) -> dict:
    if row is None:
        return {"alias": alias, "effort": effort, "tasks": 0, "cost_per_task_usd": None,
                "first_review": {"tasks": 0, "approved": 0, "percent": insufficient}}
    return {key: row[key] for key in ("alias", "effort", "tasks", "cost_per_task_usd", "first_review")}


def propose(comparison: list[dict], workflows: dict, minimum: int, insufficient: str) -> list[dict]:
    """One row per profile and role: the cheapest alternative with the sample and no lower approval, or the default."""
    # Only the latest rule present is compared, so an alternative measured only under the earlier one is not proposed.
    latest = next((row["review_rule"] for row in comparison if row["review_rule"]), None)
    proposal = []
    for name, profile in workflows.items():
        for role in profile["roles"]:
            agent = profile["agents"][role]
            alias, effort = agent["model"], agent.get("effort")
            rows = [row for row in comparison if (row["profile"], row["role"], row["review_rule"]) == (name, role, latest)]
            current = next((row for row in rows if (row["alias"], row["effort"]) == (alias, effort)), None)
            alternatives = [row for row in rows if row is not current and row["alias"] is not None]
            others = [row for row in alternatives if row["tasks"] >= minimum]
            cited = _cited(current, alias, effort, insufficient)
            decision, reason, alternative = KEEP, NO_BETTER, None
            if cited["tasks"] < minimum or (alternatives and not others):
                reason = insufficient
            else:
                approval = cited["first_review"]["percent"]
                better = [row for row in others if cited["cost_per_task_usd"] is not None
                          and row["cost_per_task_usd"] is not None
                          and row["cost_per_task_usd"] < cited["cost_per_task_usd"]
                          and approval != insufficient and row["first_review"]["percent"] != insufficient
                          and row["first_review"]["percent"] >= approval]
                if better:
                    chosen = min(better, key=lambda row: (row["cost_per_task_usd"],
                                                          _order((row["alias"], row["effort"]))))
                    decision, reason, alternative = PROPOSE, BETTER, _cited(chosen, None, None, insufficient)
            proposal.append({"profile": name, "role": role, "decision": decision, "reason": reason,
                             "current": cited, "alternative": alternative})
    return proposal


def _agent(value: dict | None) -> str | None:
    if value is None:
        return None
    return " · ".join(str(item) for item in (value["alias"], value["effort"]) if item is not None) or None


def markdown(section: dict, table) -> list[str]:
    """The three tables of the calibration, rendered with report._table."""
    lines = ["", "## Calibração por perfil", "",
             "Custo e aprovação contam só as tarefas aceitas; aprovação e correções são da tarefa inteira.", ""]
    lines += table(["perfil", "papel", "alias", "esforço", "regra", "sessões", "modelos", "amostra", "com custo",
                    "custo estimado", "custo por tarefa", "1ª revisão", "retrabalho (sessões · custo)", "correções", "escalonamentos"],
                   [[row["profile"], row["role"], row["alias"], row["effort"], row["review_rule"], row["sessions"],
                     ", ".join(row["models"]), row["tasks"], row["priced_sessions"], row["estimated_cost_usd"],
                     row["cost_per_task_usd"], row["first_review"]["percent"], f"{row['rework']['sessions']} · {row['rework']['estimated_cost_usd']}",
                     row["corrections"], row["escalations"]] for row in section["comparison"]])
    lines += ["", "## Fora da calibração", ""]
    if section["excluded"]:
        lines += table(["motivo", "sessões", "tarefas", "custo estimado"],
                       [[row["reason"], row["sessions"], row["tasks"], row["estimated_cost_usd"]]
                        for row in section["excluded"]])
    else:
        lines.append("Nenhuma sessão de experimento, preparação ou reinício deliberado.")
    lines += ["", "## Proposta de padrão", "", "Uma pessoa aprova ou recusa cada mudança; nada é gravado.", ""]

    def stats(value: dict | None) -> list:
        if value is None:
            return [None, None, None]
        return [value["tasks"], value["cost_per_task_usd"], value["first_review"]["percent"]]

    lines += table(["perfil", "papel", "atual", "amostra", "custo por tarefa", "1ª revisão", "decisão", "motivo",
                    "alternativa", "amostra alt.", "custo alt.", "1ª revisão alt."],
                   [[row["profile"], row["role"], _agent(row["current"]), *stats(row["current"]), row["decision"],
                     row["reason"], _agent(row["alternative"]), *stats(row["alternative"])]
                    for row in section["proposal"]])
    return lines
