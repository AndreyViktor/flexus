"""Check requests to pause or cancel: how they reach the disk, when a cycle attends them and what prevails."""
import contextlib
import io
from unittest.mock import patch

from providers.contract import Waiting
from runner.cycle import cycle
from runner.machine import state
from runner.machine.state import CANCEL, PAUSE, Execution, StateError
from runner.records import moments

REASONS = {PAUSE: None, CANCEL: "scope"}
from delivery_case import DEVELOPER, TESTER
from test_resume import ResumeCase
from test_state import StateCase


class RequestTests(StateCase):
    def setUp(self):
        super().setUp()
        self.path = self.directory / state.REQUEST

    def close(self, error=None, action=None):
        """End a cycle that has a pending request. Return the state on disk."""
        with contextlib.suppress(RuntimeError, KeyboardInterrupt), contextlib.redirect_stdout(io.StringIO()):
            with self.begin():
                if action:
                    Execution(self.directory).request(action, REASONS[action])
                if error:
                    raise error
        return self.load()

    def test_failed_exchange_leaves_no_request(self):
        for action, call in ((CANCEL, "os.replace"), (PAUSE, "os.link")):
            with self.subTest(action=action), patch(f"runner.machine.state.{call}", side_effect=OSError(5, "I/O error")), \
                    self.assertRaisesRegex(StateError, "Falha ao gravar o pedido"):
                Execution(self.directory).request(action, REASONS[action])
            self.assertEqual(self.files(), {})

    def test_cancellation_replaces_a_pause_and_never_the_opposite(self):
        execution = Execution(self.directory)
        for action, expected in ((PAUSE, PAUSE), (CANCEL, CANCEL), (PAUSE, CANCEL)):
            execution.request(action, REASONS[action])
            self.assertEqual(execution.requested()["action"], expected)
        self.assertEqual(list(self.files()), [state.REQUEST])

    def test_closing_applies_the_request_by_outcome(self):
        wait = Waiting("cota", "quota", "codex", "2026-12-14T10:00:00Z", 1)
        for error, paused in ((None, "finished"), (RuntimeError("x"), "stopped"), (KeyboardInterrupt(), "paused"),
                              (wait, "paused")):
            for action, expected in ((PAUSE, paused), (CANCEL, "cancelled" if error else "finished")):
                with self.subTest(error=error, action=action):
                    document = self.close(error, action)
                    self.assertEqual(document["state"], expected)
                    self.assertEqual(document.get("reason"), "scope" if expected == "cancelled" else None)
                    self.assertNotIn("runner", document)
                    self.assertFalse(self.path.exists())
                    if error is wait:
                        self.assertEqual((document["cause"], document["wait"]["resumes_at"]),
                                         ("quota", wait.resumes_at))

    def test_request_outlives_a_closing_that_was_not_written(self):
        for failure in (StateError("disco cheio"), KeyboardInterrupt()):
            with self.subTest(failure=failure):
                execution = self.begin()
                execution.request(PAUSE)
                with contextlib.redirect_stdout(io.StringIO()), patch.object(execution, "_write", side_effect=failure), \
                        contextlib.suppress(KeyboardInterrupt):
                    with execution:
                        raise KeyboardInterrupt
                self.assertTrue(self.path.exists())
                self.assertEqual(self.load()["state"], "running")
                Execution(self.directory).apply_request()
                self.assertEqual(self.load()["state"], "paused")
                self.assertFalse(self.path.exists())

    def test_newer_request_is_not_discarded_with_the_attended_one(self):
        execution = self.begin()
        execution.request(PAUSE)
        real = execution._write

        def write(document):
            real(document)
            Execution(self.directory).request(CANCEL, "scope")

        with contextlib.suppress(KeyboardInterrupt), patch.object(execution, "_write", write), execution:
            raise KeyboardInterrupt
        self.assertEqual((self.load()["state"], execution.requested()["action"]), ("paused", CANCEL))

    def test_pause_without_a_cycle_keeps_the_time_of_the_stop(self):
        self.close(Waiting("cota", "quota", "codex", None, 1))
        before = self.load()
        with patch.object(moments, "now", lambda: "2030-01-01T00:00:00Z"):
            self.assertTrue(Execution(self.directory).apply(PAUSE))
            self.assertEqual(self.load(), {**before, "state": "paused"})
            self.assertFalse(Execution(self.directory).apply(PAUSE))

    def test_request_without_an_execution_is_dropped(self):
        execution = Execution(self.directory)
        execution.request(CANCEL, "scope")
        execution.apply_request()
        self.assertEqual(self.files(), {})

    def test_cancellation_needs_a_listed_reason(self):
        with self.assertRaises(StateError):
            Execution(self.directory).request(CANCEL)
        self.assertFalse(self.path.exists())

    def test_cancellation_reason_outside_the_list_is_refused(self):
        with self.assertRaises(StateError):
            Execution(self.directory).request(CANCEL, "outro")
        self.assertFalse(self.path.exists())

    def test_pause_takes_no_reason(self):
        with self.assertRaises(StateError):
            Execution(self.directory).request(PAUSE, "scope")
        self.assertFalse(self.path.exists())

    def test_reason_of_a_request_reaches_the_state_without_a_cycle(self):
        self.close(RuntimeError("x"))
        execution = Execution(self.directory)
        execution.request(CANCEL, "experiment")
        execution.apply_request()
        self.assertEqual((self.load()["state"], self.load()["reason"]), ("cancelled", "experiment"))


class AttendanceTests(ResumeCase):
    def after(self, deliver, prepare):
        """Make something happen outside the session while it is still open."""
        return lambda: (deliver(), prepare())

    def request(self, action):
        return lambda: Execution(self.directory).request(action, REASONS[action])

    def test_request_stops_before_the_next_session(self):
        for action, expected in ((PAUSE, "paused"), (CANCEL, "cancelled")):
            with self.subTest(action=action):
                self.setUp()
                with self.assertRaises(KeyboardInterrupt):
                    self.execute(tester=[self.after(self.red, self.request(action))])
                document = self.load()
                self.assertEqual((document["state"], document["task"]["stage"]), (expected, DEVELOPER))
                self.assertEqual(document.get("reason"), REASONS[action])
                self.assertEqual(document["task"]["roles"][-1]["role"], TESTER)
                self.assertEqual(len(self.sessions), 2)

    def test_request_also_stops_before_a_recovery(self):
        with self.assertRaises(KeyboardInterrupt):
            self.execute(developer=[self.after(self.ungreen, self.request(PAUSE))])
        self.assertEqual((self.load()["state"], self.load()["task"]["stage"], len(self.sessions)),
                         ("paused", DEVELOPER, 3))

    def test_invalid_or_linked_request_stops_before_the_next_session(self):
        for content in ("{", '{"version": "0.1.0", "action": "x"}', None):
            with self.subTest(content=content):
                self.setUp()
                path = self.directory / state.REQUEST
                prepare = (lambda: path.symlink_to(self.current)) if content is None else (lambda: path.write_text(content))
                with self.assertRaises(StateError):
                    self.execute(technical_planner=[self.after(self.plan, prepare)])
                self.assertEqual((self.load()["state"], len(self.sessions)), ("stopped", 1))
                self.assertTrue(path.is_symlink() or path.exists())
                with self.assertRaises(StateError):
                    Execution(self.directory).apply_request()

    def test_paused_execution_refuses_a_new_run(self):
        with self.assertRaises(KeyboardInterrupt):
            self.execute(technical_planner=[self.after(self.plan, self.request(PAUSE))])
        with self.assertRaisesRegex(RuntimeError, "run --resume"):
            cycle.refuse_paused(Execution(self.directory))
        self.sessions.clear()
        self.resume()
        self.assertEqual((self.load()["state"], len(self.sessions)), ("finished", 3))
