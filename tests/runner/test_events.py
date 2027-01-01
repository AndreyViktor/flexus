"""Rebuild attempts, recoveries, corrections, gates and RED of a simulated cycle from its events alone."""
import datetime
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock
from unittest.mock import patch

from providers import HarnessError
from providers.contract import Waiting
from runner.context import validity
from runner.cycle import cycle
from runner.gates import gates
from runner.machine import state
from runner.machine.state import CANCEL, PAUSE
from runner.records import moments, telemetry
from runner.records.telemetry import Telemetry
from delivery_case import DEVELOPER, PLANNER, REVIEWER, DeliveryCase, finding
from test_resume import ResumeCase
from test_state import CYCLE, Recorder, StateCase

START = datetime.datetime(2026, 12, 13, 10, 0, 0)
LIFECYCLE = ("wait", "wait_end", "resume", "configuration", "pause", "cancel")


def rebuild(events):
    """Use only the events: sessions by role, recoveries, correction rounds, gates by commit and RED."""
    sessions, recoveries, corrections, gates, red = [], [], [], {}, []
    for event in events:
        kind = event["event"]
        if kind == "session":
            sessions.append((event["role"], event["attempt"]))
        elif kind == "recovery":
            recoveries.append((event["role"], event["attempt"], event["cause"], event["used"], event["limit"]))
        elif kind == "correction":
            corrections.append((event["round"], event["findings"], event["review"]))
        elif kind == "gate":
            gates.setdefault(event["commit"], {})[event["gate"]] = event["status"]
        elif kind == "red":
            red.append((event["commit"], event["gate"], event["status"], event["confirmed"]))
    return sessions, recoveries, corrections, gates, red


class EventTests(DeliveryCase):
    def test_a_cycle_is_rebuilt_from_its_events(self):
        temporary = tempfile.TemporaryDirectory(prefix="flexus-events-")
        self.addCleanup(temporary.cleanup)
        self.records = Telemetry(Path(temporary.name))
        self.recoveries = 2

        def ungreen():
            self.implement()
            self.replace("product.py", "sum(values)", "0")

        def correct():
            self.write("product.py", self.read("product.py") + "# ajuste\n")
            self.hand(DEVELOPER, resolutions=[{"finding": "R1", "action": "ajuste"}])

        code, _ = self.run_task(**{PLANNER: [lambda: self.state("IN_PROGRESS")],
                                   DEVELOPER: [ungreen, self.implement, correct],
                                   REVIEWER: [lambda: self.request_changes("R1")]})
        self.assertEqual(code, 0)
        path, = Path(temporary.name).glob("*.events.ndjson")
        events = telemetry.load_events(path)
        sessions, recoveries, corrections, gates, red = rebuild(events)
        self.assertEqual([role for role, _ in sessions], self.roles())
        self.assertEqual([attempt for role, attempt in sessions if role == PLANNER], [1, 2])
        self.assertEqual([attempt for role, attempt in sessions if role == DEVELOPER], [1, 2, 1])
        self.assertEqual(recoveries, [(PLANNER, 1, "delivery", 1, 2), (DEVELOPER, 1, "delivery", 2, 2)])
        review = self.sessions[5]["handoff"]
        self.assertEqual(corrections, [(1, 1, review)])
        commits = set(self.git("log", "--format=%H").split())
        self.assertLessEqual(set(gates), commits)
        self.assertIn("FAIL", [status for results in gates.values() for status in results.values()])
        self.assertEqual(gates[self.git("rev-parse", "HEAD")]["unit"], "PASS")
        (commit, gate, status, confirmed), = red
        self.assertEqual((gate, status, confirmed), ("unit", "FAIL", True))
        self.assertIn(commit, commits)
        self.assertEqual([(event["event"], event["result"]) for event in events[-2:]],
                         [("task_end", "done"), ("cycle_end", "finished")])
        self.assertEqual((events[-2]["commit"], events[-1]["code"]), (self.git("rev-parse", "HEAD"), 0))

    def test_review_events_carry_only_counts(self):
        temporary = tempfile.TemporaryDirectory(prefix="flexus-events-")
        self.addCleanup(temporary.cleanup)
        self.records = Telemetry(Path(temporary.name))
        secret = "texto-livre-unico-7f3a"
        item = finding("R1", problem=secret, correction=secret, cause={"description": secret, "basis": "assessed"})

        def correct():
            self.write("product.py", self.read("product.py") + "# ajuste\n")
            self.hand(DEVELOPER, resolutions=[{"finding": "R1", "action": "ajuste"}])

        code, _ = self.run_task(**{DEVELOPER: [self.implement, correct], REVIEWER: [
            lambda: self.review(verdict="changes_requested", summary=secret, findings=[item], criteria=[
                {"criterion": "C1", "status": "not_proven", "evidence": secret}]),
            lambda: self.review(previous_findings=[{"finding": "R1", "status": "resolved", "reason": secret}])]})
        self.assertEqual(code, 0)
        path, = Path(temporary.name).glob("*.events.ndjson")
        reviews = [event for event in telemetry.load_events(path) if event["event"] == "review"]
        self.assertEqual({event["version"] for event in reviews}, {telemetry.EVENT_VERSION})
        first, second = reviews
        self.assertEqual((first["round"], first["verdict"], second["round"], second["verdict"]),
                         (1, "changes_requested", 2, "approved"))
        self.assertEqual(first["criteria"], {"proven": 0, "not_proven": 1, "manual_acceptance": 0})
        self.assertEqual(first["severity"], {"high": 1, "medium": 0, "low": 0, "note": 0})
        self.assertEqual((first["category"]["implementation_defect"], sum(first["category"].values())), (1, 1))
        self.assertEqual((first["origin"]["implementation"], first["basis"]), (1, {"confirmed": 0, "assessed": 1}))
        self.assertEqual(first["previous"], {"resolved": 0, "persists": 0, "withdrawn": 0})
        self.assertEqual(second["previous"]["resolved"], 1)
        self.assertEqual(sum(second["severity"].values()), 0)
        self.assertEqual({event["handoff_version"] for event in reviews}, {"0.6.0"})
        for written in Path(temporary.name).iterdir():
            if written.suffix in (".ndjson", ".jsonl"):
                self.assertNotIn(secret, written.read_text(encoding="utf-8"), written.name)

    def test_failed_tests_of_a_gate_are_recorded_masked(self):
        # T106 C3: only the identifiers, in the provisional result and in the one that counts.
        secret = "segredo-ficticio-123"
        recorder = Telemetry()
        ran = gates.Result(gates.Gate("runner", gates.PROJECT, ("x",)), gates.FAIL, "falhou", duration=2.0,
                           tests=(f"test_{secret} (test_a.Case)",))
        with mock.patch.dict(os.environ, {"FLEXUS_FAKE_TOKEN": secret}):
            recorder.gate_provisional("task", "abc", "runner", gates.FAIL, 2.0, ran.tests)
            recorder.gate("task", "abc", ran)
        self.assertEqual([event["tests"] for event in recorder.events], [["test_[MASCARADO] (test_a.Case)"]] * 2)
        self.assertNotIn(secret, json.dumps(recorder.events))

    def test_task_start_is_a_0_3_0_event(self):
        # Since 0.8.0 task_start carries the workflow; 0.7.0 and the earlier events remain readable.
        self.assertEqual(telemetry.EVENT_VERSION, "0.19.0")
        self.assertIn("workflow", telemetry.EVENT_KEYS["task_start"])
        # 0.6.0 and earlier lack the events of the lifecycle (0.7.0), escalation (0.9.0), gate_wait (0.11.0)
        # the progress of a round (0.12.0), the simultaneous executions (0.14.0) and the beginning of their waits (0.15.0).
        self.assertEqual({version: telemetry.EVENT_EARLIER[version] for version in ("0.6.0", "0.5.0", "0.4.0", "0.3.0")},
                         dict.fromkeys(("0.6.0", "0.5.0", "0.4.0", "0.3.0"),
                                       (*telemetry.LIFECYCLE, "escalation", "gate_wait", "gates_open",
                                        "gate_provisional", "cycle_start", "gates_waiting",
                                        "files_wait", "integration", "files_waiting", "integration_waiting",
                                        "integration_open", "gate_start")))
        self.assertIn("comparable", telemetry.EVENT_KEYS["task_start"])

    def test_task_start_records_comparable_and_0_5_0_remains_readable(self):
        # T036 C5: the authorization of previous attempts marks the task as not comparable.
        for authorized, comparable in ((None, True), (True, False)):
            recorder = Telemetry()
            cycle = {"purpose": "implementation", **({"previous_attempts": True} if authorized else {})}
            recorder.begin("T001", {"cycle": cycle, "task": {"attempt": 2}})
            start, = [event for event in recorder.events if event["event"] == "task_start"]
            self.assertIs(start["comparable"], comparable)
        directory = Path(tempfile.mkdtemp(prefix="flexus-events-"))
        self.addCleanup(lambda: [item.unlink() for item in directory.iterdir()] and directory.rmdir())
        path = directory / "old.events.ndjson"
        earlier = {**start, "version": "0.5.0"}
        for key in ("comparable", "context_builder", "context_version"):
            del earlier[key]
        path.write_text(json.dumps(earlier) + "\n", encoding="utf-8")
        self.assertEqual(telemetry.load_events(path)[0]["event"], "task_start")
        path.write_text(json.dumps({**earlier, "version": telemetry.EVENT_VERSION}) + "\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "task_start"):
            telemetry.load_events(path)

    def test_each_reason_has_one_fixed_quality_classification(self):
        self.assertEqual(telemetry.REASONS, {"quality": True, "configuration": False, "experiment": False,
                                             "scope": False, "infrastructure": False})
        schema = json.loads(state.SCHEMA.read_text(encoding="utf-8"))
        self.assertEqual(schema["$defs"]["reason"]["enum"], list(telemetry.REASONS))
        self.assertEqual(schema["properties"]["cycle"]["properties"]["purpose"]["enum"], list(telemetry.PURPOSES))

    def test_events_0_1_0_remain_readable_without_review(self):
        directory = Path(tempfile.mkdtemp(prefix="flexus-events-"))
        self.addCleanup(lambda: [item.unlink() for item in directory.iterdir()] and directory.rmdir())
        common = dict.fromkeys(telemetry.EVENT_COMMON)
        path = directory / "old.events.ndjson"
        path.write_text(json.dumps({**common, "version": "0.1.0", "event": "recovery", "cause": "delivery", "used": 1,
                                    "limit": 2}) + "\n", encoding="utf-8")
        self.assertEqual(telemetry.load_events(path)[0]["event"], "recovery")
        review = {**common, "version": "0.1.0", "event": "review",
                  **dict.fromkeys(telemetry.EVENT_KEYS["review"])}
        path.write_text(json.dumps(review) + "\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "review"):
            telemetry.load_events(path)

    def test_gate_records_when_it_ran_since_0_5_0(self):
        # C5: Recorder.gate writes started_at and finished_at; a 0.4.0 gate without them remains readable.
        recorder = Telemetry()
        ran = gates.Result(gates.Gate("runner", gates.PROJECT, ("x",)), gates.PASS, "", duration=2.0,
                           started=1767225600.0, finished=1767225602.0)
        recorder.gate("task", "abc", ran)
        recorder.gate("task", "abc", gates.Result(ran.gate, gates.PASS, "", same_as="other"))
        first, second = [event for event in recorder.events if event["event"] == "gate"]
        self.assertEqual((first["started_at"], first["finished_at"]), ("2026-01-01T00:00:00Z", "2026-01-01T00:00:02Z"))
        self.assertEqual((second["started_at"], second["finished_at"]), (None, None))
        directory = Path(tempfile.mkdtemp(prefix="flexus-events-"))
        self.addCleanup(lambda: [item.unlink() for item in directory.iterdir()] and directory.rmdir())
        path = directory / "old.events.ndjson"
        common = dict.fromkeys(telemetry.EVENT_COMMON)
        earlier = {**common, "event": "gate", **dict.fromkeys(telemetry.EVENT_KEYS["gate"])}
        del earlier["started_at"], earlier["finished_at"]
        path.write_text(json.dumps({**earlier, "version": "0.4.0"}) + "\n", encoding="utf-8")
        self.assertEqual(telemetry.load_events(path)[0]["event"], "gate")
        path.write_text(json.dumps({**earlier, "version": "0.5.0"}) + "\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "gate"):
            telemetry.load_events(path)

    def test_lifecycle_events_are_refused_before_0_7_0_and_task_end_0_6_0_stays_readable(self):
        # C5: the six events of the lifecycle do not exist in 0.6.0; a 0.6.0 task_end has no acceptance_pending.
        directory = Path(tempfile.mkdtemp(prefix="flexus-events-"))
        self.addCleanup(lambda: [item.unlink() for item in directory.iterdir()] and directory.rmdir())
        common = dict.fromkeys(telemetry.EVENT_COMMON)
        path = directory / "old.events.ndjson"
        task_end = {**common, "version": "0.6.0", "event": "task_end", **dict.fromkeys(telemetry.EVENT_KEYS["task_end"])}
        path.write_text(json.dumps(task_end) + "\n", encoding="utf-8")
        self.assertEqual(telemetry.load_events(path)[0]["event"], "task_end")
        for name in LIFECYCLE:
            with self.subTest(name=name):
                keys = dict.fromkeys(telemetry.EVENT_KEYS.get(name, ()))
                path.write_text(json.dumps({**common, "version": "0.6.0", "event": name, **keys}) + "\n",
                                encoding="utf-8")
                with self.assertRaisesRegex(ValueError, name):
                    telemetry.load_events(path)

    def test_earlier_events_remain_readable_without_task_start(self):
        directory = Path(tempfile.mkdtemp(prefix="flexus-events-"))
        self.addCleanup(lambda: [item.unlink() for item in directory.iterdir()] and directory.rmdir())
        common = dict.fromkeys(telemetry.EVENT_COMMON)
        path = directory / "old.events.ndjson"
        review = {**common, "version": "0.2.0", "event": "review", **dict.fromkeys(telemetry.EVENT_KEYS["review"])}
        path.write_text(json.dumps(review) + "\n", encoding="utf-8")
        self.assertEqual(telemetry.load_events(path)[0]["event"], "review")
        for version in ("0.1.0", "0.2.0"):
            with self.subTest(version=version):
                start = {**common, "version": version, "event": "task_start",
                         **dict.fromkeys(telemetry.EVENT_KEYS["task_start"])}
                path.write_text(json.dumps(start) + "\n", encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "task_start"):
                    telemetry.load_events(path)


class LifecycleEventTests(ResumeCase):
    """A wait, a resumption, a pause, a configuration and a cancellation leave events from which the cycle is rebuilt."""

    def setUp(self):
        super().setUp()
        temporary = tempfile.TemporaryDirectory(prefix="flexus-lifecycle-")
        self.addCleanup(temporary.cleanup)
        self.events = Path(temporary.name)
        self.time = START
        clock = patch.object(moments, "now", lambda: self.time.strftime(state.MOMENT))
        clock.start()
        self.addCleanup(clock.stop)

    def failing(self, error):
        def session():
            raise error
        return session

    def request(self, action, reason=None):
        return lambda: state.Execution(self.directory).request(action, reason)

    def after(self, first, second):
        return lambda: (first(), second())

    def process(self, name):
        """One process, one Telemetry: the name of the file is the moment and the PID, so each case names its own."""
        records = Telemetry(self.events)
        records.name = name
        self.records = records
        self.sessions.clear()
        return records

    def resume_settled(self, records, **overrides):
        """Resume as the script does, with the requests that the execution settles written to these records."""
        document = cycle.recorded_execution(state.Execution(self.directory))
        fixed = state.fixed_cycle(document)
        fixed["authorizations"] = {**fixed["authorizations"], "logs": False, "overage": self.allow_overage}
        self.execution = Recorder(self.directory, fixed, settled=records.request)
        self.before_action = self.after_commit = lambda: None
        return self.run_task(resume=document, selected=document["cycle"]["selection"], limit=document["cycle"]["limit"],
                             **overrides)

    def rebuilt(self):
        """Only the lifecycle events of the files, by moment; events of one file keep their order."""
        events = [event for path in sorted(self.events.glob("*.events.ndjson")) for event in telemetry.load_events(path)]
        return [event for event in sorted(events, key=lambda event: event["at"]) if event["event"] in LIFECYCLE]

    def test_a_lifecycle_is_rebuilt_from_its_events_alone(self):
        self.process("a")
        with self.assertRaises(Waiting):
            self.execute(developer=[self.failing(HarnessError("sem recurso", "quota", renews_at=self.at(hours=5)))])

        self.time += datetime.timedelta(hours=5)
        records = self.process("b")
        records.configuration([self.git("rev-parse", "HEAD")], [DEVELOPER])
        with self.assertRaises(KeyboardInterrupt):
            self.resume_settled(records, developer=[self.after(self.implement, self.request(PAUSE))])
        self.assertEqual(self.load()["state"], "paused")

        self.time += datetime.timedelta(minutes=1)
        self.process("c")
        with self.assertRaises(KeyboardInterrupt):
            self.resume_settled(self.records, reviewer=[self.failing(KeyboardInterrupt())])

        self.time += datetime.timedelta(minutes=1)
        records = self.process("d")
        state.Execution(self.directory, settled=records.request).apply(CANCEL, "scope")

        # The key that tells each event apart: resume and wait_end also carry the cause of the wait.
        shown = {"wait": "cause", "resume": "previous_state", "cancel": "reason"}
        sequence = [(event["event"], event.get(shown.get(event["event"]))) for event in self.rebuilt()]
        self.assertEqual(sequence, [("wait", "quota"), ("resume", "waiting_quota"), ("wait_end", None),
                                    ("configuration", None), ("pause", None), ("resume", "paused"),
                                    ("cancel", "scope")])

    def at(self, **delta):
        return (self.time + datetime.timedelta(**delta)).strftime(state.MOMENT)


class TaskStartTests(StateCase):
    """Each opened attempt tells its purpose and whether the restart that led to it was a quality failure."""

    def start(self, cancel=None, purpose="preparation", stop=False):
        records = tempfile.TemporaryDirectory(prefix="flexus-events-")
        self.addCleanup(records.cleanup)
        execution = self.begin(execution=Recorder(self.directory, {**CYCLE, "purpose": purpose}))
        if cancel:
            state.Execution(self.directory).apply(state.CANCEL, cancel)
        elif stop:
            execution.document["state"] = "stopped"
            execution._write(execution.document)
        execution = self.begin(execution=Recorder(self.directory, {**CYCLE, "purpose": purpose}))
        with Telemetry(Path(records.name)) as telemetry_records:
            telemetry_records.begin("T001", execution.document)
        path, = Path(records.name).glob("*.events.ndjson")
        return telemetry.load_events(path)[0]

    def test_each_reason_reaches_the_next_attempt_with_its_classification(self):
        for reason, quality in telemetry.REASONS.items():
            with self.subTest(reason=reason):
                self.setUp()
                event = self.start(cancel=reason)
                self.assertEqual((event["version"], event["event"], event["task"]), (telemetry.EVENT_VERSION, "task_start", "T001"))
                self.assertEqual({key: event[key] for key in telemetry.EVENT_KEYS["task_start"]}, {
                    "purpose": "preparation", "task_attempt": 2, "previous_attempt": 1,
                    "previous_state": "cancelled", "reason": reason, "quality_failure": quality, "comparable": True,
                    "context_builder": False, "context_version": None, "workflow": None})

    def test_restart_without_a_cancellation_has_no_reason(self):
        event = self.start(stop=True, purpose="experiment")
        self.assertEqual((event["purpose"], event["previous_state"], event["reason"], event["quality_failure"]),
                         ("experiment", "stopped", None, None))

    def test_task_start_records_the_context_builder_of_the_state(self):
        # T123 C1: a cycle that ran with the Context Builder says so in the task_start of its attempt.
        records = tempfile.TemporaryDirectory(prefix="flexus-events-")
        self.addCleanup(records.cleanup)
        execution = self.begin(execution=Recorder(self.directory, {**CYCLE, "context_builder": True}))
        with Telemetry(Path(records.name)) as telemetry_records:
            telemetry_records.begin("T001", execution.document)
        path, = Path(records.name).glob("*.events.ndjson")
        start, = [event for event in telemetry.load_events(path) if event["event"] == "task_start"]
        self.assertIs(start.get("context_builder"), True)
        self.assertEqual(start["context_version"], validity.VERSION)

    def test_first_attempt_and_a_cycle_without_state(self):
        records = tempfile.TemporaryDirectory(prefix="flexus-events-")
        self.addCleanup(records.cleanup)
        execution = self.begin()
        with Telemetry(Path(records.name)) as telemetry_records:
            telemetry_records.begin("T001", execution.document)
            telemetry_records.begin("T002")
        path, = Path(records.name).glob("*.events.ndjson")
        first, second = [event for event in telemetry.load_events(path) if event["event"] == "task_start"]
        # A state without the choice ran without the package, and without a state nothing tells.
        self.assertEqual([(event["context_builder"], event["context_version"]) for event in (first, second)],
                         [(False, None), (None, None)])
        for event, attempt in ((first, 1), (second, None)):
            self.assertEqual((event["purpose"], event["task_attempt"], event["previous_attempt"], event["reason"],
                              event["quality_failure"]), ("implementation", attempt, None, None, None))


if __name__ == "__main__":
    unittest.main()
