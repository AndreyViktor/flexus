"""What a recorded role has to match before its session reopens, and what its prompt says about the interruption."""
from __future__ import annotations

from flexus_config import workflows as profiles
from flexus_config.configuration import ConfigError
from runner.cycle.backlog import Task
from runner.delivery.corrections import SECOND_DONE_NOTE
from runner.delivery.handoff_checks import second_approved
from runner.delivery.outcomes import refused
from runner.delivery.resumption import Resumption
from runner.delivery.roles import DEVELOPER, REVIEWERS
from runner.machine.state import HUMAN_WAIT, VERIFICATION


def recorded_workflow(task: Task, workflows: dict, record: dict | None) -> dict:
    """The profile recorded by the task, checked against the backlog and the floor, or the one that it selects."""
    name, origin, reason = profiles.selected(task)
    if record is None or "workflow" not in record:
        # A record from before T038 has no profile and resumes as it did then.
        return profiles.record(name, workflows[name], origin, reason)
    recorded = record["workflow"]
    if recorded["name"] != name:
        raise refused(task.id, f"o perfil registrado {recorded['name']} difere do perfil {name}, que o "
                      "backlog do commit inicial seleciona")
    try:
        profiles.check_floor(recorded["name"], recorded)
    except ConfigError as exc:
        raise refused(task.id, f"o perfil registrado viola o piso do runtime: {exc}") from exc
    return recorded


def check_stage(task_id: str, role: str, resumption: Resumption) -> None:
    """The recorded stage follows from the accepted handoffs, which ask for this role."""
    stage, pending = resumption.document["task"]["stage"], resumption.pending
    # An approved review and a wait for a person are recorded as already in the verification.
    verifying = (stage == VERIFICATION and bool(pending or role in REVIEWERS)) or (stage == HUMAN_WAIT and pending)
    if (stage != role and not verifying) or (pending and pending["role"] != role):
        raise refused(task_id, f"a etapa registrada {stage} não segue dos handoffs aceitos, que pedem {role}")


def check_backlog(task_id: str, role: str, resumption: Resumption, state: str | None) -> None:
    """State is the one of the task in the backlog, read when no person is awaited."""
    stage = resumption.document["task"]["stage"]
    if stage == HUMAN_WAIT:
        raise refused(task_id, f"a etapa {stage} exige BLOCKED com [AGUARDA_HUMANO] no backlog")
    approved_second = bool(resumption.accepted) and second_approved(
        resumption.accepted[-1][0]["role"], resumption.accepted[-1][1])
    expected = ["IN_PROGRESS", *(["DONE"] if role in REVIEWERS or approved_second or resumption.rejected else []),
                *([] if resumption.accepted else ["TODO"])]
    if state not in expected:
        raise refused(task_id, f"a tarefa está {state} no backlog, e a retomada exige {' ou '.join(expected)}")


def pending_work(role: str, resumption: Resumption, state: str | None) -> list[str]:
    """The partial work kept for the role, and the backlog state that it has to put back."""
    notes = []
    snapshot = resumption.document["task"].get("snapshot")
    if snapshot and snapshot["role"] == role:
        for item in [*snapshot.get("earlier", []), snapshot]:
            notes.append(f"Trabalho parcial para consulta: {item['ref']}")
    if state == "DONE" and role == DEVELOPER and not resumption.rejected:
        notes.append(SECOND_DONE_NOTE)
    elif state == "DONE" and role != DEVELOPER:
        notes.append("Backlog em DONE por revisão não aceita: ao pedir correção, volte a tarefa para IN_PROGRESS")
    return notes
