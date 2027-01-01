"""One session of a role, with the numbers that are recorded whatever its outcome."""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from providers import Agent, HarnessError
from providers.contract import Metrics
from runner.delivery.handoff_checks import check_denials
from runner.delivery.session import open_session
from runner.machine.state import SESSION_ID
from runner.records import telemetry
from runner.records.moments import now

if TYPE_CHECKING:
    from runner.delivery.delivery import Delivery


class StageSession:
    def __init__(self, delivery: Delivery, agent: Agent, task_id: str, role: str, attempt: int, stage: int,
                 number: int):
        self.delivery = delivery
        self.agent = agent
        self.task_id = task_id
        self.role = role
        self.attempt = attempt
        self.stage = stage
        self.number = number
        self.metrics = Metrics()
        self.overage: bool | None = None
        self.observed: str | None = None
        self.identity: str | None = None
        self.started_at: str | None = None
        self.ended_at: str | None = None
        # What only a harness error reports: when a limit renews and which one it is.
        self.reported: dict = {}

    def _charge(self) -> None:
        self.overage = True
        self.delivery.charge()

    def _identify(self, session: str) -> None:
        # The ID comes from outside, so an unexpected format is left out, as in the execution state.
        if self.identity is None and SESSION_ID.fullmatch(session) and telemetry.mask(session) == session:
            self.identity = session
        self.delivery.execution.identify(session)

    def _entry(self, metrics: Metrics, result: str | None, cause: str | None = None, **reported) -> telemetry.Record:
        return telemetry.Record(
            self.task_id, self.role, self.attempt, self.agent.harness.name, self.agent.model, self.agent.effort, metrics,
            result, cause, overage=self.overage, stage=self.stage, session=self.number, session_id=self.identity,
            started_at=self.started_at, ended_at=self.ended_at, alias=self.agent.alias, observed_model=self.observed,
            **reported)

    def _progress(self, known: Metrics) -> None:
        # The last known consumption stays on disk if the harness or the Runner stops without a result.
        self.delivery.records.progress(self._entry(known, None))

    def open(self, root: Path, prompt: str) -> None:
        """Run the session until the harness ends it. A refused permission stops the delivery."""
        delivery = self.delivery
        try:
            self.started_at = now()
            session = open_session(self.agent, self.role, self.task_id, prompt, root, delivery.records.log,
                                   self._identify, self._charge, lease=delivery.lease,
                                   identify_process=delivery.execution.identify_process, progress=self._progress)
            self._measure(session)
        except HarnessError as exc:
            # A refused permission replaces the cause, not what the harness reported.
            self._measure(exc)
            self.reported = {"renews_at": exc.renews_at, "limit": exc.limit}
            check_denials(self.task_id, self.role, self.metrics, str(exc))
            raise
        finally:
            self.ended_at = now()
            if self.overage:
                delivery.charge()
        check_denials(self.task_id, self.role, self.metrics)

    def _measure(self, ended) -> None:
        """Keep the numbers of a session that ended or of the error that ended it."""
        self.metrics, self.overage, self.observed = ended.metrics, self.overage or ended.overage, ended.observed_model

    def refusals(self) -> list[dict]:
        """The refused permissions that the session resolved by itself."""
        return [{"role": self.role, "session": self.number, **{key: item[key] for key in
                 ("tool", "by", "action", "paths")}} for item in self.metrics.refusals or ()]

    def record(self, result: str | None, cause: str | None) -> None:
        self.delivery.records.record(self._entry(self.metrics, result, cause, **self.reported))
