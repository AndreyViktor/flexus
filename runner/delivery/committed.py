"""Accept, in a resumption, the delivery that the last session of the open role had already committed.

A person authorized the resumption. The same rules and the same gates judge the commit, so the only thing spared is the
session that would write it again.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Callable

from runner.context.prompt import failed_note, one_line
from runner.cycle.reading import checkout, clean_checkout
from runner.delivery.handoff_checks import check_scope
from runner.delivery.outcomes import DeliveryError, ScopeViolation
from runner.delivery.resumption import CONFIG, Resumption, _only_configurations, recorded_configurations
from runner.delivery.roles import DEVELOPER, REVIEWERS, altered_tests, changes, handoff_number, handoff_path
from runner.gates.gates import GateFailure
from runner.records import telemetry

if TYPE_CHECKING:
    from runner.delivery.flow import Flow


def _own(flow: Flow, role: str, resumption: Resumption) -> str | None:
    """The handoff that the last session had to write, when what it committed may be accepted."""
    snapshot = resumption.document["task"].get("snapshot")
    # No gate checks a review, and partial work kept aside means that the session had not finished.
    if role in REVIEWERS or not resumption.pending or (snapshot and snapshot["role"] == role):
        return None
    # The preview comes before the partial work is kept aside, which opens a session.
    if flow.preview and checkout(flow.root).dirty:
        return None
    own = handoff_path(flow.task.id, resumption.document["task"]["sessions"], role)
    return own if changes(flow.root, resumption.pending["base"], "HEAD").get(own) in ("A", "M") else None


def _read(flow: Flow, role: str, own: str, resumption: Resumption) -> dict:
    """Read what the sessions of the role committed since its start, as if the last one had just ended."""
    start, head = resumption.pending["base"], clean_checkout(flow.root).head
    changed = changes(flow.root, start, head)
    # The resumption already checked each commit: the handoffs of the refused sessions and the configuration that a
    # person accepted stay in it.
    kept = {path for path in changed if handoff_number(flow.task.id, role, path)} - {own}
    if _only_configurations(flow.root, start, head, recorded_configurations(resumption.document)):
        kept.add(CONFIG)
    check_scope(flow.root, flow.task.id, role, own, start, head,
                {path: status for path, status in changed.items() if path not in kept})
    justified = set(altered_tests(flow.root, flow.stages)) if role == DEVELOPER else set()
    return flow.read_handoff(role, own, start, justified, head, changed)


def accept_committed(flow: Flow, role: str, resumption: Resumption,
                     accept: Callable[[dict, str], None]) -> tuple[str | None, dict | None, list[str]]:
    """Return the path and the handoff accepted without a session, or what the next session is told about the refusal.

    The path alone, without handoff, is never returned. A change outside the role still stops the cycle.
    """
    own = _own(flow, role, resumption)
    if own is None:
        return None, None, []
    try:
        handoff = _read(flow, role, own, resumption)
        accept(handoff, own)
    except ScopeViolation:
        raise
    except (DeliveryError, GateFailure) as exc:
        reason = one_line(telemetry.mask(str(exc)))
        if not flow.preview:
            print(f"{flow.task.id}: entrega em commit de {role} recusada, abre uma sessão: {reason}", flush=True)
        return None, None, [f"Entrega em commit recusada: {own} · {reason}",
                            *([f"Testes que falharam: {failed_note(exc)}"] if isinstance(exc, GateFailure) else [])]
    if not flow.preview:
        print(f"{flow.task.id}: entrega em commit de {role} aceita sem sessão nova · {own}", flush=True)
    return own, handoff, []
