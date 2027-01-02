"""Refused permissions in the session records, and the effects without return that no person has marked as seen.

The report and the panel read both from here. Nothing in them is a command, an output or a free text.
"""
from __future__ import annotations

from providers.refusals import COMPLEX, EXPANSION, PATH, PROGRAM, SENSITIVE, TOOL

FIELDS = ("tool", "by", "action", "why", "paths", "repeated")
# Why an action could not be read, in the words of the review and of the report. The panel has its own.
UNREADABLE = {EXPANSION: "caminho com variável ou expansão", PROGRAM: "programa ou opção desconhecida",
              COMPLEX: "comando complexo", PATH: "caminho ilegível", TOOL: "ferramenta desconhecida"}


def items(session: int | None, denials: int | None, found: list[dict] | None) -> list[dict]:
    """The refusals of one session, each with the ID that the review and the person use.

    The ID is the session and the position. What the harness only counted comes last, as one item with the count.
    """
    found = found or []
    listed = [{"id": f"{session}.{position}", **{key: item.get(key) for key in FIELDS}}
              for position, item in enumerate(found, 1)]
    missing = (denials or 0) - len(found)
    return [*listed, {"id": str(session), "count": missing}] if missing > 0 else listed


def of_record(record: dict) -> list[dict]:
    """The refusals of a session that ended, as the report and the panel show them."""
    if record.get("result") is None:
        return []
    empty = dict.fromkeys((*FIELDS, "count"))
    return [{**empty, **item, "sensitive": item.get("action") in SENSITIVE}
            for item in items(record.get("session"), record.get("denials"), record.get("refusals"))]


def refusals(records: list[dict]) -> list[dict]:
    """Every refusal, the sensitive ones first and then by task, cycle and session."""
    rows = [{"task": record["task"], "cycle": record["cycle"], "session": record["session"], "role": record["role"],
             **item} for record in records for item in of_record(record)]
    return sorted(rows, key=lambda row: (not row["sensitive"], row["task"] or "", row["cycle"] or "",
                                         row["session"] or 0))


def unseen(events: list[dict], seen: list[dict]) -> list[dict]:
    """Effects without return that a review confirmed, each one once, until the person marks it as seen."""
    known = {(line["cycle"], line["task"], line["refusal"]) for line in seen}
    rows = {}
    for event in events:
        # A record from before the version 0.20.0 of the events has no such key.
        for item in (event.get("irreversible") or ()) if event["event"] == "review" else ():
            key = event["cycle"], event["task"], item["refusal"]
            if key not in known:
                rows.setdefault(key, {"cycle": key[0], "task": key[1], "refusal": key[2], "action": item["action"],
                                      "at": event["at"]})
    return sorted(rows.values(), key=lambda row: (row["at"], row["task"] or "", row["refusal"]))


def _action(row: dict) -> str:
    return f"{row['action']} ({UNREADABLE[row['why']]})" if row["why"] else row["action"]


def markdown(rows: list[dict], waiting: list[dict], table) -> list[str]:
    """The sections of the report. Each one is absent without anything to show."""
    lines = []
    if waiting:
        lines += ["", "## Efeitos sem volta a conferir", "",
                  "A revisão confirmou que a ação recusada aconteceu por outro meio. Depois de conferir, use "
                  "`seen --task`.", "",
                  *table(["tarefa", "ciclo", "recusa", "ação", "horário"],
                         [[row[key] for key in ("task", "cycle", "refusal", "action", "at")] for row in waiting])]
    if rows:
        lines += ["", "## Permissões recusadas", ""]
        lines += table(["destaque", "tarefa", "ciclo", "sessão", "papel", "recusa", "ferramenta", "quem recusou", "ação",
                        "caminhos", "repetição"],
                       [["**sensível**" if row["sensitive"] else None, row["task"], row["cycle"], row["session"],
                         row["role"], row["id"], row["tool"], row["by"],
                         f"{row['count']} sem detalhe" if row["count"] else _action(row),
                         ", ".join(row["paths"] or ()) or None, "suspeita" if row["repeated"] else None]
                        for row in rows])
    return lines
