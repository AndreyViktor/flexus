"""Check what the execution state records, how it reaches the disk and what it refuses."""
import contextlib
import copy
import io
import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from providers import HarnessError
from providers.contract import Metrics
from runner.cycle import cycle
from runner.delivery.delivery import altered_tests
from runner.machine import state
from runner.machine.state import Execution, StateError
from delivery_case import (BACKLOG, CAUSE, DEVELOPER, FULL, OLD_TEST, PLANNER, RED_TEST, REVIEWER, ROLES, TESTER,
                           DeliveryCase, case, declare, judge)

COMMIT = "a" * 40
AGENTS = {role: {"harness": "claude-code", "model": f"model-{role}", "effort": None} for role in ROLES}
CYCLE = {"project": "/projeto", "branch": "main", "base": COMMIT, "runtime": "b" * 40, "harness": "claude-code",
         "authorizations": {"recoveries": 2, "logs": False, "overage": False}}
BEGIN = {"selection": None, "queue": None, "limit": 1, "started": 1, "corrections": 2}


class Recorder(Execution):
    """Keep a copy of every document that reached the disk."""

    def __init__(self, directory, cycle=CYCLE, **options):
        super().__init__(directory, cycle, AGENTS, **options)
        self.history = []

    def _write(self, document, **options):
        super()._write(document, **options)
        self.history.append(json.loads((self.directory / state.CURRENT).read_text()))


class StateCase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="flexus-state-")
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name) / state.DIRECTORY
        self.current = self.directory / state.CURRENT

    def load(self, name=state.CURRENT):
        return json.loads((self.directory / name).read_text())

    def files(self):
        return {path.name: path.read_bytes() for path in self.directory.iterdir()}

    def begin(self, task="T001", execution=None):
        execution = execution or Recorder(self.directory)
        execution.begin(task, COMMIT, PLANNER, **BEGIN)
        return execution


class TransitionTests(DeliveryCase):
    """Compare the complete sequence of states of each flow. Commits are numbered from the start of the task."""

    def setUp(self):
        super().setUp()
        self.recoveries = 2
        self.directory = self.root / ".git" / state.DIRECTORY
        self.execution = Recorder(self.directory)

    def assertStates(self, *changes, trivial=False):
        """Each change lists only what differs from the previous state."""
        start = self.sessions[0]["before"]
        commits = [start, *self.git("rev-list", "--reverse", f"{start}..HEAD").splitlines()]
        numbers = {commit: number for number, commit in enumerate(commits)}

        def numbered(value):
            if isinstance(value, dict):
                return {key: numbered(item) for key, item in value.items()}
            if isinstance(value, list):
                return [numbered(item) for item in value]
            return numbers.get(value, value) if isinstance(value, str) else value

        fields = {"state": "running", "cause": None, "stage": DEVELOPER if trivial else PLANNER, "roles": [],
                  "sessions": 0, "session": None, "red": None, "correction": None, "approved_commit": 0,
                  "recoveries_left": 2, "corrections_left": 2,
                  "workflow": {"name": "lightweight" if trivial else "standard",
                               "roles": [DEVELOPER, REVIEWER] if trivial else [PLANNER, TESTER, DEVELOPER, REVIEWER],
                               "red": not trivial, "gates": ["task"], "corrections": 2, "recoveries": 3,
                               "human_acceptance": True, "origin": "trivial" if trivial else "default",
                               "reason": "só texto" if trivial else None}}
        expected = [fields]
        for change in changes:
            following = copy.deepcopy(expected[-1])
            change = dict(change)
            if "opened" in change:
                role, base = change.pop("opened")
                following["roles"].append({"role": role, "base": base, "handoff": None, "commit": None})
            if "accepted" in change:
                following["roles"][-1].update(commit=change["accepted"], handoff=self.path(change.pop("accepted")))
            expected.append({**following, **change})
        actual = []
        for document in self.execution.history:
            task = numbered(document["task"])
            self.assertEqual((task.pop("id"), task.pop("attempt"), task.pop("base"), task.pop("agents")),
                             ("T001", 1, 0, AGENTS))
            self.assertRegex(task.pop("started_at"), r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
            self.assertEqual(document["cycle"], {**CYCLE, "selection": None, "queue": None, "limit": 1, "started": 1})
            actual.append({"state": document["state"], "cause": document["cause"], **task})
        self.maxDiff = None
        self.assertEqual(actual, expected)

    def path(self, number):
        return self.sessions[number - 1]["handoff"]

    @staticmethod
    def session(role, number, base=None):
        """The two writes of a session: opened, then identified by the harness."""
        opened = {} if base is None else {"opened": (role, base)}
        return ({"stage": role, "sessions": number, "session": None, **opened}, {"session": f"session-{number}"})

    def until_red(self):
        return (*self.session(PLANNER, 1, 0), {"accepted": 1, "stage": TESTER},
                *self.session(TESTER, 2, 1),
                {"accepted": 2, "stage": DEVELOPER, "red": {"gate": "unit", "commit": 2, "handoff": self.path(2)}})

    def test_complete_flow(self):
        self.run_task()
        self.assertStates(
            *self.until_red(),
            *self.session(DEVELOPER, 3, 2), {"accepted": 3, "stage": REVIEWER, "approved_commit": 3},
            *self.session(REVIEWER, 4, 3), {"accepted": 4, "stage": "verification"},
            {"stage": "done", "approved_commit": 4}, {"state": "finished"})

    def test_directed_correction(self):
        def correct():
            self.replace("product.py", "sum(values)", "sum(values or ())")
            self.hand(DEVELOPER, resolutions=[{"finding": "R1", "action": "trata vazio"}])

        self.run_task(reviewer=[lambda: self.request_changes("R1")], developer=[self.implement, correct])
        self.assertStates(
            *self.until_red(),
            *self.session(DEVELOPER, 3, 2), {"accepted": 3, "stage": REVIEWER, "approved_commit": 3},
            *self.session(REVIEWER, 4, 3),
            {"accepted": 4, "stage": DEVELOPER, "correction": self.path(4), "corrections_left": 1},
            *self.session(DEVELOPER, 5, 4), {"accepted": 5, "stage": REVIEWER, "approved_commit": 5},
            *self.session(REVIEWER, 6, 5), {"accepted": 6, "stage": "verification"},
            {"stage": "done", "approved_commit": 6}, {"state": "finished"})

    def test_recovery_keeps_the_initial_commit_of_the_role(self):
        self.run_task(developer=[lambda: self.implement(evidence=["docs/evidence/ausente.md"])])
        self.assertStates(
            *self.until_red(),
            *self.session(DEVELOPER, 3, 2), {"recoveries_left": 1},
            *self.session(DEVELOPER, 4), {"accepted": 4, "stage": REVIEWER, "approved_commit": 4},
            *self.session(REVIEWER, 5, 4), {"accepted": 5, "stage": "verification"},
            {"stage": "done", "approved_commit": 5}, {"state": "finished"})

    def test_recorded_roles_rebuild_the_history_that_the_review_received(self):
        def develop():
            self.implement()
            self.write(RED_TEST, case("Total", "self.assertIsNotNone(product.total([1, 2]))"))

        def correct():
            self.correct(test_changes=declare(OLD_TEST, RED_TEST))
            self.write(OLD_TEST, case("Name", "self.assertTrue(product.NAME)"))
            (self.root / RED_TEST).unlink()

        self.run_task(developer=[develop, lambda: self.hand(DEVELOPER, test_changes=declare(RED_TEST)), correct], reviewer=[
            lambda: self.request_changes("R1", test_changes=judge(RED_TEST)),
            lambda: self.review(test_changes=judge(OLD_TEST, RED_TEST))])
        roles = json.loads((self.directory / state.CURRENT).read_text())["task"]["roles"]
        pending = {"role": DEVELOPER, "base": roles[0]["base"], "handoff": None, "commit": None}
        history = altered_tests(self.root, [*roles, pending])
        self.assertEqual(self.fields("Mudança em teste existente"), [
            f"{path} · {stage['role']} · {'remoção' if stage['removed'] else 'alteração'} · "
            f"{stage['base']}..{stage['commit']} · {stage['handoff']}" for path in sorted(history) for stage in history[path]])
        self.assertEqual({path: [(stage["handoff"], stage["removed"]) for stage in stages] for path, stages in history.items()},
                         {OLD_TEST: [(self.path(6), False)], RED_TEST: [(self.path(4), False), (self.path(6), True)]})

    def test_trivial_task(self):
        self.backlog("T001 | TODO | — | corrigir texto | [TRIVIAL] só texto. total soma a lista")
        self.run_task(reviewer=[lambda: self.review(exception={"approved": True, "reason": "procede"})])
        self.assertStates(
            *self.session(DEVELOPER, 1, 0), {"accepted": 1, "stage": REVIEWER, "approved_commit": 1},
            *self.session(REVIEWER, 2, 1), {"accepted": 2, "stage": "verification"},
            {"stage": "done", "approved_commit": 2}, {"state": "finished"}, trivial=True)

    def test_justified_exception_makes_the_developer_pending(self):
        self.run_task(**{PLANNER: [lambda: self.plan(exception="sem comportamento testável")], REVIEWER: [
            lambda: self.review(exception={"approved": True, "reason": "procede"})]})
        self.assertEqual(self.execution.history[3]["task"]["stage"], DEVELOPER)

    def test_human_wait(self):
        def wait():
            self.state("BLOCKED")
            self.replace(BACKLOG, "total soma a lista", "[AGUARDA_HUMANO] autorizar captura")

        self.run_task(**{PLANNER: [wait]})
        self.assertStates(*self.session(PLANNER, 1, 0), {"stage": "verification", "cause": "human"},
                          {"stage": "human_wait", "approved_commit": 1}, {"state": "finished"})

    def test_exhausted_corrections_leave_the_refused_review_as_the_last_stage(self):
        def correct():
            self.write("product.py", self.read("product.py") + "# ajuste\n")
            self.hand(DEVELOPER, resolutions=[{"finding": "R1", "action": "ajuste"}])

        with self.assertRaisesRegex(RuntimeError, "não aprovada"):
            self.run_task(reviewer=[lambda: self.request_changes("R1")] * 3, developer=[self.implement] + [correct] * 2)
        document = self.execution.history[-1]
        self.assertEqual((document["state"], document["task"]["stage"], document["task"]["corrections_left"]),
                         ("stopped", REVIEWER, 0))
        self.assertEqual(document["task"]["roles"][-1]["handoff"], self.path(8))

    def test_stops_record_only_the_causes_that_the_errors_distinguish(self):
        def interrupt():
            raise KeyboardInterrupt

        def broken():
            raise HarnessError("falha do harness")

        def outside():
            self.plan()
            self.write("product.py", "alterado = True\n")

        self.recoveries = 0
        start = self.git("rev-parse", "HEAD")
        for planner, denials, expected in (
            (interrupt, 0, ("interrupted", "interrupted")), (broken, 0, ("stopped", "unknown")),
            (outside, 0, ("stopped", "security")), (self.plan, 1, ("stopped", "permission")),
            (lambda: self.state("IN_PROGRESS"), 0, ("stopped", "delivery")),
        ):
            with self.subTest(expected=expected):
                self.sessions.clear()
                self.metrics = {1: Metrics(1.0, denials=denials)}
                with self.assertRaises((RuntimeError, KeyboardInterrupt)):
                    self.run_task(**{PLANNER: [planner]})
                document = self.execution.history[-1]
                self.assertEqual((document["state"], document["cause"]), expected)
                self.assertEqual(document["task"]["stage"], PLANNER)
                self.git("reset", "-q", "--hard", start)
                self.git("clean", "-fdq")

    def test_text_of_the_handoffs_stays_out_of_the_state(self):
        secret = "segredo-ficticio-123"

        def red():
            self.red(red={"gate": "unit", "test": "test_total", "cause": CAUSE})

        def correct():
            self.write("product.py", self.read("product.py") + "# ajuste\n")
            self.hand(DEVELOPER, summary=secret, resolutions=[{"finding": secret, "action": secret}])

        accepted = {"approved": True, "reason": secret}
        self.run_task(**{PLANNER: [lambda: self.plan(steps=[secret])], TESTER: [red],
                         DEVELOPER: [lambda: self.implement(summary=secret), correct],
                         REVIEWER: [lambda: self.request_changes(secret), lambda: self.review(summary=secret)]})
        self.git("reset", "-q", "--hard", self.sessions[0]["before"])
        self.sessions.clear()
        self.run_task(**{PLANNER: [lambda: self.plan(exception=secret)],
                         REVIEWER: [lambda: self.review(exception=accepted)]})
        self.assertEqual(sorted(path.name for path in self.directory.iterdir()), ["T001-1.json", state.CURRENT])
        text = json.dumps(self.execution.history)
        for absent in (secret, CAUSE, "test_total"):
            self.assertNotIn(absent, text)

    def test_write_failure_opens_no_other_session(self):
        real, calls = os.replace, []

        def fail(source, target):
            calls.append(target)
            if len(calls) >= 4:  # begin, open, identify and then the acceptance of the plan
                raise OSError(28, "No space left on device")
            real(source, target)

        with patch("runner.machine.state.os.replace", fail), self.assertRaisesRegex(StateError, "No space left"):
            self.run_task()
        self.assertEqual(self.roles(), [PLANNER])

    def test_write_failure_while_closing_keeps_the_original_error(self):
        real, output = Recorder._write, io.StringIO()

        def fail(execution, document):
            if document["state"] != "running":
                raise StateError("disco cheio")
            real(execution, document)

        self.recoveries = 0
        redirect = contextlib.redirect_stdout
        with patch.object(Recorder, "_write", fail), patch("contextlib.redirect_stdout", lambda _: redirect(output)), \
                self.assertRaisesRegex(RuntimeError, "não gravou"):
            self.run_task(**{PLANNER: [lambda: self.state("IN_PROGRESS")]})
        self.assertIn("Aviso: disco cheio", output.getvalue())

    def test_queue_and_limit_follow_the_selection(self):
        self.backlog("T001 | TODO | — | a | aceite", "T002 | TODO | T001 | b | aceite", "T003 | TODO | — | c | aceite")
        outcomes = {"T001": "BLOCKED", "T003": "DONE"}

        class Stub:
            def check(self):
                pass

            def __call__(stub, task):
                text = self.read(BACKLOG).replace(f"| {task.id} | TODO", f"| {task.id} | {outcomes[task.id]}")
                self.write(BACKLOG, text.replace("a | aceite", "a | [AGUARDA_HUMANO] decidir"))
                self.commit(f"feat({task.id}): x")

        def run(selected):
            with contextlib.redirect_stdout(io.StringIO()), self.execution:
                cycle.run(self.root, 3, False, selected, delivery=Stub(), execution=self.execution,
                          check_clean_git=cycle.BASELINE["check_clean_git"])

        run(["T001", "T002", "T003"])
        self.assertEqual([(item["task"]["id"], item["task"]["stage"], item["cycle"]["queue"], item["cycle"]["limit"],
                           item["cycle"]["started"], item["state"]) for item in self.execution.history], [
            ("T001", PLANNER, ["T002", "T003"], 3, 1, "running"), ("T001", "human_wait", ["T002", "T003"], 3, 1, "running"),
            ("T001", "human_wait", ["T003"], 3, 1, "running"), ("T003", PLANNER, [], 3, 2, "running"),
            ("T003", "done", [], 3, 2, "running"), ("T003", "done", [], 3, 2, "finished")])
        self.assertEqual({tuple(item["cycle"]["selection"]) for item in self.execution.history}, {("T001", "T002", "T003")})


class StorageTests(StateCase):
    def test_without_a_directory_nothing_is_recorded(self):
        with Execution() as execution:
            execution.begin("T001", COMMIT, PLANNER, **BEGIN)
            execution.open(PLANNER, COMMIT, 1, 1)
        self.assertIsNone(execution.document)

    def test_files_are_private(self):
        self.directory.mkdir(mode=0o755)
        previous = os.umask(0)
        self.addCleanup(os.umask, previous)
        self.begin()
        self.begin()
        self.assertEqual(stat.S_IMODE(self.directory.stat().st_mode), 0o700)
        for name in ("T001-1.json", state.CURRENT):
            self.assertEqual(stat.S_IMODE((self.directory / name).stat().st_mode), 0o600)

    def test_failure_before_the_exchange_keeps_the_previous_document(self):
        execution = self.begin()
        before = self.current.read_bytes()
        with patch("runner.machine.state.os.replace", side_effect=OSError(5, "I/O error")), \
                self.assertRaisesRegex(StateError, re.escape(str(self.current))):
            execution.open(PLANNER, COMMIT, 1, 1)
        self.assertEqual(self.current.read_bytes(), before)
        # The abandoned temporary file, even when it is a link, does not prevent the next write.
        temporary = self.directory / "current.json.tmp"
        self.assertTrue(temporary.exists())
        temporary.unlink()
        outside = self.directory.parent / "fora.txt"
        outside.write_text("intacto")
        temporary.symlink_to(outside)
        execution.recover(1)
        self.assertEqual((self.load()["task"]["sessions"], self.load()["task"]["recoveries_left"]), (1, 1))
        self.assertEqual(outside.read_text(), "intacto")
        self.assertEqual(list(self.files()), [state.CURRENT])

    def test_killed_writer_leaves_a_valid_document(self):
        code = ("import sys; from pathlib import Path; from test_state import *\n"
                "execution = Execution(Path(sys.argv[1]), CYCLE, AGENTS)\n"
                "execution.begin('T001', COMMIT, PLANNER, **BEGIN)\n"
                "execution.open(PLANNER, COMMIT, 1, 1)\n"
                "print(1, flush=True)\n"
                "for number in range(2, 10**6):\n"
                "    execution.open(PLANNER, COMMIT, number, 2)\n"
                "    print(number, flush=True)\n")
        environment = dict(os.environ, PYTHONPATH=os.pathsep.join(filter(None, sys.path)))
        for round_number in range(8):
            with self.subTest(round=round_number), subprocess.Popen(
                    [sys.executable, "-B", "-c", code, str(self.directory)], env=environment,
                    stdout=subprocess.PIPE, text=True) as writer:
                first = writer.stdout.readline()
                time.sleep(0.011 * round_number)
                writer.send_signal(signal.SIGKILL)
                confirmed = [int(line) for line in (first + writer.stdout.read()).splitlines(keepends=True)
                             if line.endswith("\n")]
                document = self.load()
                state.validate(document, Recorder(self.directory).validator, "estado")
                self.assertIn(document["task"]["sessions"] - confirmed[-1], (0, 1))
                self.assertEqual(document["task"]["attempt"], round_number + 1)
            self.assertEqual(writer.returncode, -signal.SIGKILL)

    def test_document_outside_the_schema_is_never_written(self):
        execution = self.begin()
        before = self.current.read_bytes()
        valid = copy.deepcopy(execution.document)

        def extra(document):
            document["task"]["extra"] = 1

        for change in (extra, lambda document: document.update(version="9"), lambda document: document.update(state="other"),
                       lambda document: document.update(cause="other"),
                       lambda document: document["task"].update(stage="other"),
                       lambda document: document["task"].update(red={"gate": "a b", "commit": COMMIT, "handoff": "x"})):
            document = copy.deepcopy(valid)
            change(document)
            with self.assertRaises(StateError):
                execution._write(document)
            self.assertEqual(self.current.read_bytes(), before)

    def test_session_id_outside_the_format_is_not_recorded(self):
        execution = self.begin()
        for value in ("texto livre", "a" * 129, "id\n", "ghp_" + "Ab1" * 12, ""):
            execution.identify(value)
            self.assertIsNone(self.load()["task"]["session"], value)
        execution.identify("0199c0de-aaaa-7bbb-8ccc-0123456789ab")
        self.assertEqual(self.load()["task"]["session"], "0199c0de-aaaa-7bbb-8ccc-0123456789ab")


class SpendTests(StateCase):
    def test_spending_a_resumption_keeps_the_state_the_wait_and_its_time(self):
        # T103 C4
        execution = Recorder(self.directory, {**CYCLE, "auto_resume": {"limit": 2, "used": 1}})
        self.begin(execution=execution)
        recorded = execution.load()
        recorded["cycle"]["auto_resume"]["used"] = 0
        recorded["updated_at"] = "2026-01-01T00:00:00Z"
        execution._write(recorded, touch=False)

        execution.spend()

        recorded["cycle"]["auto_resume"]["used"] = 1
        self.assertEqual(execution.load(), recorded)


class AttemptTests(StateCase):
    def test_new_attempt_archives_the_previous_one_unchanged(self):
        with self.assertRaises(RuntimeError), self.begin():
            raise RuntimeError("parada")
        first = self.current.read_bytes()
        self.begin()
        self.assertEqual(self.load()["task"]["attempt"], 2)
        self.assertEqual((self.directory / "T001-1.json").read_bytes(), first)
        second = self.current.read_bytes()
        self.begin("T002")
        self.assertEqual((self.load()["task"]["id"], self.load()["task"]["attempt"]), ("T002", 1))
        self.assertEqual((self.directory / "T001-2.json").read_bytes(), second)
        self.begin()
        self.assertEqual(self.load()["task"]["attempt"], 3)
        self.assertEqual(sorted(self.files()), ["T001-1.json", "T001-2.json", "T002-1.json", state.CURRENT])

    def test_cycle_purpose_is_recorded_and_outside_the_list_is_refused(self):
        with self.assertRaises(StateError):
            self.begin(execution=Recorder(self.directory, cycle={**CYCLE, "purpose": "outro"}))
        self.assertEqual(self.files(), {})
        self.begin(execution=Recorder(self.directory, cycle={**CYCLE, "purpose": "experiment"}))
        self.assertEqual(self.load()["cycle"]["purpose"], "experiment")

    def test_new_attempt_points_to_the_cancelled_one(self):
        self.begin()
        self.assertTrue(Execution(self.directory).apply(state.CANCEL))
        self.begin()
        self.assertEqual(self.load()["task"]["attempt"], 2)
        self.assertEqual(self.load()["task"].get("previous"), {"attempt": 1, "state": "cancelled", "reason": None})

    def test_previous_attempt_keeps_the_reason_of_its_cancellation(self):
        self.assertNotIn("previous", self.begin().document["task"])
        Execution(self.directory).apply(state.CANCEL, "configuration")
        self.assertEqual(self.load()["reason"], "configuration")
        with contextlib.suppress(RuntimeError), contextlib.redirect_stdout(io.StringIO()), self.begin():
            raise RuntimeError("x")
        self.assertEqual(self.load()["task"]["previous"], {"attempt": 1, "state": "cancelled",
                                                           "reason": "configuration"})
        self.begin()
        self.assertEqual(self.load()["task"]["previous"], {"attempt": 2, "state": "stopped", "reason": None})

    def test_failure_between_archiving_and_writing_skips_no_number(self):
        self.begin()
        first = self.current.read_bytes()
        for _ in range(2):
            # Closing the failed cycle must not change the state that was just archived.
            with patch("runner.machine.state.os.replace", side_effect=OSError(5, "I/O error")), \
                    self.assertRaises(StateError), Recorder(self.directory) as execution:
                self.begin(execution=execution)
            self.assertEqual((self.current.read_bytes(), (self.directory / "T001-1.json").read_bytes()), (first, first))
        self.begin()
        self.assertEqual(self.load()["task"]["attempt"], 2)
        self.assertEqual(sorted(self.files()), ["T001-1.json", state.CURRENT])

    def test_failure_to_begin_the_second_task_keeps_the_archived_state_valid(self):
        real, failures = os.replace, [OSError(5, "I/O error")]

        def fail_once(source, target):
            if failures:
                raise failures.pop()
            real(source, target)

        with self.assertRaises(StateError), self.begin() as execution:
            first = self.current.read_bytes()
            with patch("runner.machine.state.os.replace", fail_once):
                self.begin("T002", execution)
        self.assertEqual((self.current.read_bytes(), (self.directory / "T001-1.json").read_bytes()), (first, first))
        self.begin("T002")
        self.assertEqual((self.load()["task"]["id"], self.load()["task"]["attempt"]), ("T002", 1))

    def test_archive_with_other_content_is_never_replaced(self):
        self.begin()
        (self.directory / "T001-1.json").write_text("outro")
        before = self.files()
        with self.assertRaisesRegex(StateError, "outro conteúdo"):
            self.begin()
        self.assertEqual(self.files(), before)

    def test_unreadable_state_is_refused_and_preserved(self):
        self.begin()
        valid = self.load()
        outside = self.directory.parent / "fora.json"
        outside.write_text(json.dumps(valid))
        for content, message in (("{", "JSON inválido"), (json.dumps({**valid, "version": "0.2.0"}), "versão"),
                                 (json.dumps({**valid, "extra": 1}), "campo desconhecido"), ("[]", "objeto"),
                                 ('{"version": "0.1.0", "version": "0.1.0"}', "JSON inválido"), (None, "ilegível")):
            with self.subTest(message=message):
                self.current.unlink()
                self.current.symlink_to(outside) if content is None else self.current.write_text(content)
                before = self.files()
                with self.assertRaisesRegex(StateError, message) as raised:
                    self.begin()
                self.assertIn(str(self.current), str(raised.exception))
                self.assertEqual(self.files(), before)
        self.assertTrue(self.current.is_symlink())


if __name__ == "__main__":
    unittest.main()
