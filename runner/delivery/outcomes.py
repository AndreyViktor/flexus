"""Errors that end a delivery or a session and the result name of each one."""
from __future__ import annotations

from providers.contract import DELIVERY, HUMAN, MODEL_ACCESS, NO_PROGRESS, PERMISSION, SECURITY
from runner.gates.gates import GateFailure
from runner.records import telemetry


class DeliveryError(RuntimeError):
    """A session broke the role contract. Its commits and the backlog state are preserved."""

    cause = DELIVERY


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


class PermissionDenied(DeliveryError):
    """A refused permission that the session did not resolve. Nothing follows without a person."""

    cause = PERMISSION


class OverageNotAuthorized(DeliveryError):
    """The next session would add to paid extra usage that nobody authorized."""

    cause = PERMISSION


class HumanWait(Exception):
    """A role recorded a wait for a person, which ends the flow without an error."""

    cause = HUMAN


class ResumeRefused(DeliveryError):
    """The record and Git disagree about an interrupted delivery. Nothing was written and no session opened."""


def refused(task_id: str, problem: str) -> ResumeRefused:
    return ResumeRefused(f"{task_id}: retomada recusada: {problem}.")


class _Reached(Exception):
    """A preview of a resumed flow arrived at the role that would open a session."""

    def __init__(self, role: str):
        super().__init__(role)
        self.role = role


def outcome(error: BaseException) -> str:
    """Name the result of a session that was not accepted."""
    if isinstance(error, PermissionDenied):
        return telemetry.DENIED
    if isinstance(error, (RecoverableError, GateFailure)):
        return telemetry.REJECTED
    return telemetry.HUMAN_WAIT if isinstance(error, HumanWait) else telemetry.FAILED
