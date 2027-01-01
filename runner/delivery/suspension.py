"""What the error of a harness means to the cycle: a model without access, a wait or a stop."""
from __future__ import annotations

from providers import Agent, HarnessError
from providers.contract import MODEL_ACCESS, PROVIDER, Waiting, cause_of
from runner.delivery.outcomes import ModelUnavailable, NoProgress
from runner.machine.state import WAITING, Execution, later

# Minutes before each new attempt while the provider fails in a row. The next failure stops the cycle.
PROVIDER_WAITS = (5, 10, 20, 40, 60, 60)


def stop_or_wait(execution: Execution, task_id: str, role: str, agent: Agent, profile: str, error: HarnessError) -> None:
    """Raise what a model without access or a wait means to the cycle. Any other error is left to the caller."""
    if cause_of(error) == MODEL_ACCESS:
        raise ModelUnavailable(
            f"{task_id}: {role} parou · o modelo {agent.model} não está disponível para "
            f"a conta. Troque o modelo em agents.{role} ou workflows.{profile}.agents.{role}, "
            f"faça o commit e continue com run --resume --accept-config. {error}") from error
    if cause_of(error) in WAITING:
        raise _suspension(execution, task_id, role, agent, error) from error


def _suspension(execution: Execution, task_id: str, role: str, agent: Agent,
                error: HarnessError) -> Waiting | NoProgress:
    """Turn a lack of quota or of provider into a wait, until the provider fails too many times in a row."""
    count = execution.waits(error.cause) + 1
    resumes_at = error.renews_at
    if error.cause == PROVIDER:
        if count > len(PROVIDER_WAITS):
            return NoProgress(f"{task_id}: {role} parou após {len(PROVIDER_WAITS)} esperas seguidas pelo "
                              f"provedor: {error}")
        resumes_at = later(PROVIDER_WAITS[count - 1])
    provider = agent.harness.name
    return Waiting(f"{task_id}: {role} em espera · causa {error.cause} · provedor {provider} · "
                   f"{f'retomada a partir de {resumes_at}' if resumes_at else 'renovação não informada'}. "
                   f"Continue com run --resume. {error}", error.cause, provider, resumes_at, count)
