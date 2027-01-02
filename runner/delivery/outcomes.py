"""Errors that end a delivery or a session and the result name of each one."""
from __future__ import annotations

from providers.contract import DELIVERY, HUMAN, MODEL_ACCESS, NO_PROGRESS, PERMISSION, SECURITY
from runner.gates.gates import GateFailure
from runner.records import telemetry


class DeliveryError(RuntimeError):
    """A session broke the role contract. Its commits and the backlog state are preserved."""

    cause = DELIVERY
    # What else a person is told, as a refused permission. It never identifies the failure.
    probable = ""

    def __str__(self) -> str:
        return super().__str__() + self.probable


class ScopeViolation(DeliveryError):
    """A session changed files that do not belong to its role."""

    cause = SECURITY


class ModelUnavailable(DeliveryError):
    """The account cannot use the model of the role. A person chooses another one before a resumption."""

    cause = MODEL_ACCESS


class NoProgress(DeliveryError):
    """Another session would repeat a failure or exceed a limit."""

    cause = NO_PROGRESS


class RecoverableError(DeliveryError):
    """Another session of the same role can correct this, within the authorization of the operator."""


class OverageNotAuthorized(DeliveryError):
    """The next session would add to paid extra usage that nobody authorized."""

    cause = PERMISSION


class HumanWait(Exception):
    """A role recorded a wait for a person, which ends the flow without an error."""

    cause = HUMAN
    probable = ""


class ResumeRefused(DeliveryError):
    """The record and Git disagree about an interrupted delivery. Nothing was written and no session opened."""


def refused(task_id: str, problem: str) -> ResumeRefused:
    return ResumeRefused(f"{task_id}: retomada recusada: {problem}.")


class _Reached(Exception):
    """A preview of a resumed flow arrived at the role that would open a session. Committed is the handoff already in a
    commit that may be accepted without one."""

    def __init__(self, role: str, committed: str | None = None):
        super().__init__(role)
        self.role = role
        self.committed = committed


def message(error: BaseException) -> str:
    """The text that identifies a failure, without its probable reason."""
    return RuntimeError.__str__(error)


def outcome(error: BaseException) -> str:
    """Name the result of a session that was not accepted."""
    if isinstance(error, (RecoverableError, GateFailure)):
        return telemetry.REJECTED
    return telemetry.HUMAN_WAIT if isinstance(error, HumanWait) else telemetry.FAILED
