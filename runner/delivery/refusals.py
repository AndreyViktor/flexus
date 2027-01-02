"""What a refused permission means for a delivery: a fact for the review and the probable reason of an incomplete one.

A refusal never stops the cycle by itself. The harness already blocked the action, and the review judges the rest.
"""
from __future__ import annotations

from typing import Iterable, Sequence

from providers.contract import DELIVERY, HUMAN
from runner.context.prompt import one_line
from runner.delivery.outcomes import DeliveryError, HumanWait
from runner.delivery.roles import OTHER_REVIEW
from runner.records.refusal_report import UNREADABLE


def received(refused: Sequence[dict], role: str) -> dict[str, dict]:
    """The refusals of the task that a review is told about, by ID. Neither review learns of those of the other."""
    # An item recorded before the IDs takes its position, which no later session repeats.
    return {item.get("id", f"{item['session']}.{position}"): item for position, item in enumerate(refused, 1)
            if item["role"] != OTHER_REVIEW[role]}


def _action(item: dict) -> str:
    return item["action"] + (f" ({UNREADABLE[item['why']]})" if item.get("why") else "")


def line(identity: str, item: dict) -> str:
    """One line of the facts of the review."""
    start = f"Permissão recusada: {identity} · {item['role']} · sessão {item['session']}"
    if "count" in item:
        return f"{start} · {item['count']} sem detalhe: o harness só informou a quantidade"
    return one_line(" · ".join([start, item["tool"], item["by"] or "quem recusou não informado", _action(item),
                                ", ".join(item["paths"]) or "nenhum caminho",
                                *(["suspeita de repetição"] if item.get("repeated") else [])]))


def explain(error: BaseException, refused: Sequence[dict]) -> None:
    """Keep the refusals of the session as the probable reason of an incomplete delivery, out of the message that
    identifies a repeated failure."""
    if refused and isinstance(error, (DeliveryError, HumanWait)) and error.cause in (DELIVERY, HUMAN):
        found = [f"{item['count']} sem detalhe" if "count" in item
                 else f"{_action(item)}, por {item['by'] or 'quem o harness não informou'}" for item in refused]
        error.probable = f" Motivo provável: permissão recusada na sessão: {'; '.join(dict.fromkeys(found))}."


def confirmed(review: dict) -> Iterable[str]:
    """The refusals whose action happened by other means and cannot be undone, each ID once."""
    return dict.fromkeys(item["refusal"] for item in review.get("irreversible", ()))


def news(review: dict, known: set[str], refused: Sequence[dict], role: str) -> list[dict]:
    """What the event of an accepted review tells of its effects without return. No earlier one had told them."""
    found = received(refused, role)
    return [{"refusal": identity, "action": found[identity].get("action", "unknown")}
            for identity in confirmed(review) if identity not in known]
