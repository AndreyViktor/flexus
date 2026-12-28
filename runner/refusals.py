"""Whether the refused permissions of a session were resolved inside it, and what the review is told about each one."""
from __future__ import annotations

from providers.contract import Metrics

# Refusals of the harness itself. A rule or a hook is the decision of a person, and the others do not say whose it is.
AUTOMATIC = frozenset({"classifier", "safetyCheck", "sandboxOverride", "mode", "asyncAgent"})
# Actions that stay inside the project. Push, credential, cost, network, outside and unknown wait for a person.
LOCAL = frozenset({"read", "write", "delete", "git", "test"})


def unresolved(metrics: Metrics) -> str | None:
    """Why the refusals of the session stop the cycle, or None when the delivery may continue."""
    if not metrics.denials:
        return None
    found = metrics.refusals
    if found is None or len(found) != metrics.denials:
        return "O harness não informou o que foi recusado."
    for item in found:
        if item["by"] not in AUTOMATIC:
            return f"A recusa não é automática: {item['by'] or 'não informado'}."
        if item["action"] not in LOCAL:
            return f"A ação recusada exige uma pessoa: {item['action']}."
        if item["repeated"]:
            return "A ação recusada foi repetida."
    return None


def line(item: dict) -> str:
    """One line of the facts of the review."""
    return (f"Recusa resolvida: {item['role']} · sessão {item['session']} · {item['tool']} · {item['by']} · "
            f"{item['action']} · {', '.join(item['paths']) or 'nenhum caminho'}")
