"""Check the waits for quota and provider: when they start, when they end and what they never change."""
import contextlib
import datetime
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from providers import HarnessError
from providers.contract import Waiting
from runner.cycle import cycle
from runner.delivery.delivery import NoProgress
from runner.delivery.outcomes import ModelUnavailable
from runner.machine import state
from runner.machine.state import StateError
from runner.records import moments, telemetry
from runner.records.telemetry import Telemetry
from delivery_case import DEVELOPER, PLANNER, REVIEWER, TESTER
from test_resume import ResumeCase

START = datetime.datetime(2026, 12, 13, 10, 0, 0)


class WaitTests(ResumeCase):
    def setUp(self):
        super().setUp()
        self.recoveries = 0
        self.time = START
        clock = patch.object(moments, "now", lambda: self.time.strftime(state.MOMENT))
        clock.start()
        self.addCleanup(clock.stop)

    def at(self, **delta):
        return (self.time + datetime.timedelta(**delta)).strftime(state.MOMENT)

    def failing(self, cause, **fields):
        def session():
            raise HarnessError("sem recurso", cause, **fields)
        return session

    def waits(self, run, **overrides):
        """Run until the wait. Return the recorded state and what the summary printed."""
        self.sessions.clear()
        self.records = Telemetry()
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(Waiting) as caught:
            run(**overrides)
        self.assertEqual(caught.exception.cause, self.load()["cause"])
        return self.load()

    def summary(self, kind):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.records.__exit__(kind)
        return output.getvalue()

    def test_three_quota_waits_spend_nothing_and_end_in_done(self):
        agents = None
        run = self.execute
        for count in (1, 2, 3):
            document = self.waits(run, developer=[self.failing("quota", renews_at=self.at(hours=5))])
            self.assertEqual((document["state"], document["cause"], document["task"]["stage"]),
                             ("waiting_quota", "quota", DEVELOPER))
            self.assertEqual(document["wait"], {"cause": "quota", "provider": "claude-code",
                                                "resumes_at": self.at(hours=5), "count": count})
            self.assertEqual(document["task"]["recoveries_left"], 0)
            self.assertEqual(self.roles(), [PLANNER, TESTER, DEVELOPER] if count == 1 else [DEVELOPER])
            self.assertEqual(self.sessions[-1]["model"], "model-developer")
            self.assertIn("Recuperações: 0 · Paradas que exigem uma pessoa: 0", self.summary(Waiting))
            agents = agents or document["task"]["agents"]
            self.assertEqual(document["task"]["agents"], agents)
            self.time += datetime.timedelta(hours=5)
            run = self.resume
        self.sessions.clear()
        result, _ = self.resume()
        self.assertEqual((result, self.roles()), (0, [DEVELOPER, REVIEWER]))
        self.assertEqual(self.sessions[0]["model"], "model-developer")
        document = self.load()
        self.assertEqual((document["state"], document["task"]["agents"]), ("finished", agents))
        self.assertNotIn("wait", document)

    def test_model_without_access_stops_without_a_wait_or_any_spending(self):
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(
                ModelUnavailable, r"developer parou .* model-developer .*workflows\.standard\.agents\.developer.*"
                                  r"--accept-config.*sem recurso"):
            self.execute(developer=[self.failing("model_access")])
        document = self.load()
        self.assertEqual((document["state"], document["cause"], document["task"]["recoveries_left"]),
                         ("stopped", "model_access", 0))
        self.assertNotIn("wait", document)
        self.assertEqual(self.roles(), [PLANNER, TESTER, DEVELOPER])

    def test_resumption_is_refused_only_before_the_time_unless_requested(self):
        for cause, minutes in (("quota", 90), ("provider", 5)):
            for offset, early, opens in ((-1, False, False), (-1, True, True), (0, False, True), (1, False, True)):
                with self.subTest(cause=cause, offset=offset, early=early):
                    start = self.git("rev-parse", "HEAD")
                    self.time = START
                    self.waits(self.execute, technical_planner=[self.failing(cause, renews_at=self.at(minutes=90))])
                    self.time += datetime.timedelta(minutes=minutes, seconds=offset)
                    before = self.current.read_bytes()
                    execution = state.Execution(self.directory)
                    if opens:
                        document = cycle.recorded_execution(execution, early=early)
                        self.assertEqual(document, json.loads(before))
                        with patch.object(cycle, "recorded_execution", return_value=document):
                            self.sessions.clear()
                            self.assertEqual(self.resume()[0], 0)
                        self.assertEqual(self.roles()[0], PLANNER)
                    else:
                        self.assertRefused("Faltam 0h00min01s.*--now")
                        with self.assertRaisesRegex(RuntimeError, "Faltam 0h00min01s"):
                            self.preview()
                    self.rewind(start)

    def test_each_quota_wait_has_its_start_end_and_duration_apart_from_sessions(self):
        # C3: two quota waits, resumed 5 h and 2 h later. Each wait_end starts when its wait was written.
        temporary = tempfile.TemporaryDirectory(prefix="flexus-waits-")
        self.addCleanup(temporary.cleanup)
        moment = lambda hours: (START + datetime.timedelta(hours=hours)).strftime(state.MOMENT)
        self.sessions.clear()
        self.records = Telemetry(Path(temporary.name))
        self.records.name = "a"
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(Waiting):
            self.execute(developer=[self.failing("quota", renews_at=self.at(hours=5))])
        self.time += datetime.timedelta(hours=5)
        self.records = Telemetry(Path(temporary.name))
        self.records.name = "b"
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(Waiting):
            self.resume(developer=[self.failing("quota", renews_at=self.at(hours=2))])
        self.time += datetime.timedelta(hours=2)
        self.records = Telemetry(Path(temporary.name))
        self.records.name = "c"
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(self.resume()[0], 0)

        events = [event for path in sorted(Path(temporary.name).glob("*.events.ndjson"))
                  for event in telemetry.load_events(path)]
        ordered = sorted(events, key=lambda event: event["at"])
        waits = [event for event in ordered if event["event"] == "wait"]
        ends = [event for event in ordered if event["event"] == "wait_end"]
        self.assertEqual([(event["cause"], event["provider"], event["resumes_at"], event["count"]) for event in waits],
                         [("quota", "claude-code", moment(5), 1), ("quota", "claude-code", moment(7), 2)])
        self.assertEqual([(event["started_at"], event["duration_seconds"]) for event in ends],
                         [(moment(0), 18000), (moment(5), 7200)])
        self.assertEqual([event["at"] for event in waits], [event["started_at"] for event in ends])
        second_end = ordered.index(ends[1])
        self.assertEqual(next(event["role"] for event in ordered[second_end:] if event["event"] == "session"), DEVELOPER)

    def test_quota_without_a_time_can_be_resumed_at_once(self):
        self.assertIsNone(self.waits(self.execute, technical_planner=[self.failing("quota")])["wait"]["resumes_at"])
        self.assertEqual(self.resume()[0], 0)

    def test_provider_waits_grow_to_a_maximum_and_then_stop(self):
        run = self.execute
        for minutes in (5, 10, 20, 40, 60, 60):
            document = self.waits(run, technical_planner=[self.failing("provider")])
            self.assertEqual((document["state"], document["wait"]["resumes_at"]),
                             ("waiting_provider", self.at(minutes=minutes)))
            self.time += datetime.timedelta(minutes=minutes)
            run = self.resume
        self.records = Telemetry()
        with self.assertRaisesRegex(NoProgress, "6 esperas"):
            self.resume(technical_planner=[self.failing("provider")])
        document = self.load()
        self.assertEqual((document["state"], document["cause"]), ("stopped", "no_progress"))
        self.assertNotIn("wait", document)
        self.assertEqual([record.cause for record in self.records.records], ["provider"])
        self.assertIn("Paradas que exigem uma pessoa: 1", self.summary(NoProgress))

    def test_another_end_of_session_restarts_the_provider_waits(self):
        def accepted():
            self.waits(self.resume, tester=[self.failing("provider")])

        def quota():
            self.waits(self.resume, technical_planner=[self.failing("quota")])
            self.waits(self.resume, technical_planner=[self.failing("provider")])

        def stopped():
            with self.assertRaises(HarnessError):
                self.resume(technical_planner=[self.failing("configuration")])
            self.waits(self.resume, technical_planner=[self.failing("provider")])

        def recovered():
            self.recoveries = 1
            self.waits(self.resume, technical_planner=[lambda: self.state("IN_PROGRESS"), self.failing("provider")])

        start = self.git("rev-parse", "HEAD")
        for between in (accepted, quota, stopped, recovered):
            with self.subTest(between.__name__):
                self.time = START
                self.recoveries = 1 if between is recovered else 0
                self.waits(self.execute, technical_planner=[self.failing("provider")])
                self.time += datetime.timedelta(minutes=5)
                self.waits(self.resume, technical_planner=[self.failing("provider")])
                self.time += datetime.timedelta(minutes=10)
                between()
                self.assertEqual((self.load()["wait"]["count"], self.load()["wait"]["resumes_at"]),
                                 (1, self.at(minutes=5)))
                self.rewind(start)

    def test_killed_runner_keeps_the_count(self):
        self.waits(self.execute, technical_planner=[self.failing("provider")])
        self.time += datetime.timedelta(minutes=5)
        # A killed Runner leaves the adopted record as it was during the session.
        document, execution = self.recorded()
        execution.adopt(document)
        self.assertEqual((self.load()["state"], self.load()["wait"]["count"]), ("running", 1))
        self.assertEqual(self.waits(self.resume, technical_planner=[self.failing("provider")])["wait"]["count"], 2)

    def test_wait_that_cannot_be_written_is_an_error(self):
        def session():
            self.execution._write = broken
            raise HarnessError("sem recurso", "quota")

        def broken(document):
            raise StateError("disco cheio")

        with self.assertRaisesRegex(StateError, "disco cheio"):
            self.execute(technical_planner=[session])

    def test_invalid_wait_is_refused(self):
        self.waits(self.execute, technical_planner=[self.failing("quota", renews_at=self.at(hours=1))])
        self.forge(lambda _, document: document["wait"].update(resumes_at="2026-13-45T10:00:00Z"))
        self.assertRefused("horário inválido")
        self.forge(lambda _, document: document.pop("wait"))
        self.assertRefused("fora do contrato")


if __name__ == "__main__":
    unittest.main()
