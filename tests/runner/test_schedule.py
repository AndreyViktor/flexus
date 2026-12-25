"""Check what a scheduled command decides from the record and the clock, and which events it leaves."""
import datetime
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from providers import HarnessError
from providers.contract import CAUSES
from runner import state
from runner.cycle import LIMIT, REFUSED, RESUME, WAIT, Schedule, scheduled_event
from runner.telemetry import Events

START = datetime.datetime(2026, 12, 14, 10, 0, 0)


def at(**delta):
    return (START + datetime.timedelta(**delta)).strftime(state.MOMENT)


def waiting(cause="quota", resumes_at=None, count=1, limit=2, used=0):
    """The fields that the decision reads. Worktree tests use records written by a real cycle."""
    return {"state": state.WAITING[cause], "cause": cause, "updated_at": at(),
            "wait": {"cause": cause, "provider": "codex", "resumes_at": resumes_at, "count": count},
            "cycle": {"authorizations": {"overage": False}, "auto_resume": {"limit": limit, "used": used}},
            "task": {"id": "T001", "attempt": 1, "stage": "developer"}}


class DecisionTests(unittest.TestCase):
    def decide(self, document, **delta):
        event = scheduled_event(document, at(**delta))
        return event and event["event"]

    def test_wait_ends_at_the_exact_second(self):
        cases = [("quota", {"hours": 5}, 2), ("quota", {"days": 7}, 2), ("provider", {"minutes": 5}, 0)]
        for cause, renewal, margin in cases:
            document = waiting(cause, at(**renewal))
            due = datetime.timedelta(**renewal) + datetime.timedelta(minutes=margin)
            for offset, expected in ((-1, WAIT), (0, RESUME), (1, RESUME)):
                with self.subTest(cause=cause, renewal=renewal, offset=offset):
                    self.assertEqual(self.decide(document, seconds=due.total_seconds() + offset), expected)
            self.assertEqual(scheduled_event(document, at())["due"], (START + due).strftime(state.MOMENT))

    def test_quota_without_a_time_grows_to_a_maximum_and_then_needs_a_person(self):
        for count, minutes in enumerate((15, 30, 60, 120, 240, 240), 1):
            with self.subTest(count=count):
                document = waiting(count=count, limit=20)
                self.assertEqual(self.decide(document, seconds=minutes * 60 - 1), WAIT)
                self.assertEqual(self.decide(document, minutes=minutes), RESUME)
        self.assertEqual(self.decide(waiting(count=7, limit=20), days=30), LIMIT)

    def test_resumption_needs_an_authorized_unit(self):
        document = waiting()
        del document["cycle"]["auto_resume"]
        self.assertIsNone(self.decide(document, days=1))
        self.assertIsNone(self.decide(None))
        self.assertEqual(scheduled_event(waiting(used=1), at(days=1))["used"], 2)
        self.assertEqual(self.decide(waiting(used=2), days=1), LIMIT)

    def test_only_a_consistent_wait_is_resumed(self):
        for name in ("running", "paused", "interrupted", "stopped", "waiting_quota", "waiting_provider"):
            for cause in (*CAUSES, None):
                if state.WAITING.get(cause) == name:
                    continue
                with self.subTest(state=name, cause=cause):
                    # An old wait that is over stays in the record.
                    event = scheduled_event({**waiting(), "state": name, "cause": cause}, at(days=1))
                    self.assertEqual((event["event"], event["cause"]), (REFUSED, cause))
        for name in state.ENDED:
            self.assertIsNone(self.decide({**waiting(), "state": name}, days=1))
        document = waiting()
        document["wait"]["cause"] = "provider"
        self.assertEqual(self.decide(document, days=1), REFUSED)

    def test_quota_of_another_project_postpones_the_resumption_without_spending_it(self):
        document = waiting(resumes_at=at(hours=1))
        held = at(hours=3)
        event = scheduled_event(document, at(hours=2), held)
        self.assertEqual((event["event"], event["due"], event["used"]), (WAIT, at(hours=3, minutes=2), 0))
        self.assertEqual(scheduled_event(document, at(hours=4), held)["event"], RESUME)
        # A shorter record never brings the resumption forward.
        self.assertEqual(scheduled_event(document, at(minutes=30), at(minutes=10))["due"], at(hours=1, minutes=2))

    def test_paid_usage_is_never_resumed(self):
        for authorized in (False, True):
            document = waiting()
            document["cycle"].update(overage=True, authorizations={"overage": authorized})
            event = scheduled_event(document, at(days=1))
            self.assertEqual((event["event"], event["cause"]), (REFUSED, "permission"))


class EventTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name) / "flexus-runs"
        self.path = self.directory / "events.jsonl"
        self.events = Events(self.directory)

    def lines(self):
        return [json.loads(line) for line in self.path.read_text().splitlines()]

    def tick(self, document, error=None, **delta):
        """One command, up to the adoption of the state or to the error that refuses it."""
        schedule = Schedule()
        with patch.object(state, "now", lambda: at(**delta)):
            event = schedule.decide(document, self.events)
            if event and event["event"] == RESUME:
                if error:
                    schedule.refuse(error)
                else:
                    schedule.adopt()
                    # An error after the adoption is the outcome of the cycle, not a refusal.
                    schedule.refuse(RuntimeError("x"))

    def test_events_are_written_only_on_transitions(self):
        first, second = waiting(limit=1), waiting(limit=1, used=1, count=2)
        for document, minutes in ((first, 0), (first, 5), (first, 15), (second, 16), (second, 30), (second, 45)):
            self.tick(document, minutes=minutes)
        common = {"task": "T001", "attempt": 1, "stage": "developer", "state": "waiting_quota", "cause": "quota",
                  "limit": 1}
        self.assertEqual(self.lines(), [
            {**common, "event": WAIT, "at": at(), "due": at(minutes=15), "used": 0},
            {**common, "event": RESUME, "at": at(minutes=15), "due": at(minutes=15), "used": 1},
            {**common, "event": WAIT, "at": at(minutes=16), "due": at(minutes=30), "used": 1},
            {**common, "event": LIMIT, "at": at(minutes=30), "due": at(minutes=30), "used": 1}])
        self.assertEqual((self.path.stat().st_mode & 0o777, self.directory.stat().st_mode & 0o777), (0o600, 0o700))

    def test_only_a_new_decision_is_notified(self):
        received = []
        for document, minutes in ((waiting(limit=1, used=1), 20), (waiting(limit=1, used=1), 35)):
            with patch.object(state, "now", lambda: at(minutes=minutes)):
                Schedule().decide(document, self.events, notify=received.append)
        self.assertEqual([(item["event"], item["task"]) for item in received], [(LIMIT, "T001")])
        refused = Schedule()
        with patch.object(state, "now", lambda: at(hours=1)):
            refused.decide(waiting(), self.events, notify=received.append)
            refused.refuse(HarnessError("x", "configuration"))
        self.assertEqual([item["event"] for item in received], [LIMIT, REFUSED])

    def test_refusal_keeps_the_cause_without_the_message(self):
        for error in (HarnessError("token=segredo-simulado", "configuration"), HarnessError("outro", "configuration"),
                      RuntimeError("token=segredo-simulado")):
            self.tick(waiting(), error, hours=1)
        self.assertEqual([(line["event"], line["cause"], line["used"]) for line in self.lines()],
                         [(REFUSED, "configuration", 0), (REFUSED, "unknown", 0)])
        self.assertNotIn("segredo", self.path.read_text())

    def test_nothing_authorized_writes_nothing(self):
        self.tick(None)
        self.assertFalse(self.directory.exists())

    def test_cut_line_does_not_swallow_the_next_event(self):
        self.directory.mkdir()
        self.path.write_text('{"at": "2026')
        self.tick(waiting())
        self.assertEqual(json.loads(self.path.read_text().splitlines()[1])["event"], WAIT)

    def test_file_that_cannot_be_trusted_prevents_the_resumption(self):
        self.directory.mkdir()
        target = self.directory.parent / "alheio"
        target.write_text("")
        for prepare in (lambda: self.path.symlink_to(target), lambda: os.mkfifo(self.path), self.path.mkdir):
            prepare()
            with self.subTest(prepare), self.assertRaisesRegex(RuntimeError, "Falha ao registrar o evento"):
                self.tick(waiting(), hours=1)
            self.path.rmdir() if self.path.is_dir() else self.path.unlink()
        self.assertEqual(target.read_text(), "")


if __name__ == "__main__":
    unittest.main()
