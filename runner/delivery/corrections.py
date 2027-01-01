"""What returns to the developer after a round of reviews or a refused integration."""
from __future__ import annotations

from runner.context.prompt import listed
from runner.delivery.handoffs import blocking

SECOND_DONE_NOTE = ("Backlog em DONE pela aprovação da segunda revisão, sem a primeira aprovada: volte a tarefa para "
                    "IN_PROGRESS")


def requested(reviews: list[tuple[str, dict, str]]) -> tuple[list[str], str]:
    """The findings to answer and the handoffs they come from, given the role, the review and the path of each one.

    The developer learns only of what blocks; the rest returns to the review that found it.
    """
    asking = [(review, path) for _, review, path in reviews if review["verdict"] != "approved" or blocking(review)]
    # Both reviews may repeat an ID, so with a second review each finding names its handoff.
    findings = [f"{path}#{item['id']}" if len(reviews) > 1 else item["id"]
                for review, path in asking for item in blocking(review)]
    return findings, ", ".join(path for _, path in asking)


def integration_correction(rejection: dict, failed_tests: str | None) -> list[str]:
    """What the developer is told when the approval could not be integrated."""
    lines = [f"Correção dirigida: integração recusada depois de {rejection['review']}",
             f"Origem integrada: {rejection['source']} · atualização {rejection['commit']}"]
    if rejection["conflicts"]:
        lines.append(f"Conflitos a resolver nesse commit, com os marcadores do Git quando houver: "
                     f"{listed(rejection['conflicts'])}. Mantenha o que os dois lados pretendem.")
    else:
        lines.append("Os gates da etapa task reprovaram nesse commit. Corrija a mudança sobre a origem.")
        if failed_tests:
            lines.append(f"Testes que falharam: {failed_tests}")
    return [*lines, "Backlog em DONE pela aprovação recusada: volte a tarefa para IN_PROGRESS",
            "Não há achados a responder: não inclua resolutions."]
