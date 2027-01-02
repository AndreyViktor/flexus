"""O executor do roteiro decide por Git e pelo estado do ciclo se um passo terminou, espera ou para."""
import importlib
import json
import unittest
from unittest.mock import patch

from runner.machine import runbook
from runner.machine.locks import Busy, exclusive
from test_runtime_files import RepositoryCase, git

BACKLOG = "| T001 | {} | — | a | e |\n| T002 | {} | T001 | b | e |\n"


def executor_module():
    try:
        return importlib.import_module("runner.machine.runbook_run")
    except ImportError as error:
        raise AssertionError(f"runbook_run ainda não existe: {error}") from None


class PromoteWithoutCycleTests(RepositoryCase):
    def test_promotion_without_a_cycle_before_is_not_called(self):
        executor = executor_module()
        state = self.root / ".git" / "flexus-runbook"
        state.mkdir()
        step = {"kind": "promote", "tasks": [], "state": "pending", "before": None, "commit": None}
        authorized = {"at": "2027-01-02T00:00:00Z", "harness": "codex", "state": "open", "waiting": None,
                      "stopped": None, "reason": None, "stop_after": False, "runner": None, "steps": [step]}
        (state / "current.json").write_text(json.dumps({"draft": None, "authorized": authorized}), encoding="utf-8")
        promoted, notices = [], []
        runner = executor.Executor(self.root, promote=lambda *args: promoted.append(args),
                                   launch=lambda *args: None, replace=lambda *args: None, notify=notices.append)
        runner.run()
        self.assertEqual(promoted, [])
        self.assertTrue(notices)


class Crash(BaseException):
    """The process dies here."""


class ExecutorCase(RepositoryCase):
    """A project whose cycles are simulated by the recorded execution and the refs that the Runner writes."""

    def setUp(self):
        super().setUp()
        self.states = {"T001": "TODO", "T002": "TODO"}
        self.save_backlog()
        self.book = runbook.Runbook(self.root / ".git")
        self.launched, self.promoted, self.notices, self.documents = [], [], [], []
        # What the next launches do. Without an entry, a launch delivers its tasks.
        self.outcomes = []
        self.attempt = 0
        patcher = patch("runner.machine.state.Execution.load", lambda _: self.documents[-1] if self.documents else None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def save_backlog(self):
        self.write("docs/TASKS.md", BACKLOG.format(*self.states.values()))
        git(self.root, "add", ".")
        git(self.root, "commit", "-qm", "docs: backlog", "--allow-empty")

    def authorize(self, *tokens):
        plan = importlib.import_module("runner.machine.runbook_plan")
        self.book.set_draft("codex", plan.parse_steps(list(tokens)))
        self.book.authorize(lambda steps, started: [])

    def deliver(self, task, *, approved=True):
        # The Runner writes the initial commit of each attempt when it opens the task.
        git(self.root, "update-ref", f"refs/flexus/task-base/{task}", "HEAD")
        self.states[task] = "DONE"
        self.save_backlog()
        if approved:
            git(self.root, "update-ref", f"refs/flexus/completed/{task}", "HEAD")

    def record(self, task, selection, state="finished", cause=None, **extra):
        self.attempt += 1
        document = {"state": state, "cause": cause, "updated_at": "2027-01-02T00:00:00Z",
                    "task": {"id": task, "attempt": self.attempt, "stage": "developer"},
                    "cycle": {"selection": list(selection)}}
        document["cycle"].update(extra.pop("cycle", {}))
        self.documents.append({**document, **extra})

    def launch(self, arguments):
        self.launched.append(arguments)
        tasks = arguments[arguments.index("--tasks") + 1:] if "--tasks" in arguments else []
        if self.outcomes:
            return self.outcomes.pop(0)(tasks)
        for task in tasks:
            self.deliver(task)
        self.record(tasks[-1], tasks)
        return 0

    def executor(self, **given):
        options = {"promote": self.promoted.append, "launch": self.launch, "replace": lambda: None,
                   "notify": self.notices.append, **given}
        return executor_module().Executor(self.root, **options)

    def drive(self, **given):
        """Run as the real process does: each replacement starts a new executor."""
        replaced = []
        code = self.executor(replace=lambda: replaced.append(True), **given).run()
        return self.drive(**given) if replaced else code

    def states_of_steps(self):
        return [step["state"] for step in self.book.authorized()["steps"]]

    def outcome(self):
        authorized = self.book.authorized()
        return authorized["state"], authorized["reason"]


class AdvanceTests(ExecutorCase):
    def test_each_step_starts_after_the_previous_one_ends_well(self):
        self.authorize("cycle:T001", "cycle:T002", "promote")
        self.assertEqual(self.drive(), 0)
        self.assertEqual([arguments[arguments.index("--tasks") + 1:] for arguments in self.launched],
                         [["T001"], ["T002"]])
        self.assertEqual(self.promoted, [git(self.root, "rev-parse", "HEAD")])
        self.assertEqual((self.outcome(), self.notices), (("finished", None), ["end"]))

    def test_no_launch_carries_options_of_use_beyond_the_plan(self):
        self.authorize("cycle:T001")
        self.drive()
        self.assertFalse({"--allow-overage", "--logs", "--now", "--confirm-partial", "--accept-config"}
                         & {word for arguments in self.launched for word in arguments})

    def test_a_death_at_each_write_repeats_no_step(self):
        self.authorize("cycle:T001", "promote")
        change = runbook.Runbook.change
        writes = 0
        while True:
            writes += 1
            with self.subTest(write=writes):
                self.states = {"T001": "TODO", "T002": "TODO"}
                self.save_backlog()
                git(self.root, "update-ref", "-d", "refs/flexus/completed/T001")
                self.book.path.unlink(missing_ok=True)
                self.authorize("cycle:T001", "promote")
                self.launched.clear(), self.promoted.clear(), self.documents.clear()
                count = 0

                @__import__("contextlib").contextmanager
                def failing(book):
                    nonlocal count
                    count += 1
                    # A dead process writes nothing more, its release included.
                    if count >= writes:
                        raise Crash
                    with change(book) as document:
                        yield document

                active = lambda: self.promoted[-1] if self.promoted else None
                died = False
                with patch.object(runbook.Runbook, "change", failing):
                    try:
                        self.drive(active=active)
                    except Crash:
                        died = True
                self.drive(active=active)
                self.assertEqual((len(self.launched), len(self.promoted), self.outcome()[0]), (1, 1, "finished"))
            if not died:
                break
        self.assertGreater(writes, 5)

    def test_wait_step_asks_for_a_person_and_resume_concludes_it(self):
        self.authorize("cycle:T001", "wait", "cycle:T002")
        self.assertEqual(self.drive(), 2)
        self.assertEqual((self.outcome(), self.notices), (("waiting", "wait"), ["human"]))
        self.assertEqual(len(self.launched), 1)
        self.book.resume()
        self.assertEqual(self.drive(), 0)
        self.assertEqual(self.states_of_steps(), ["done"] * 3)

    def test_stop_lets_the_step_end_and_opens_no_other(self):
        self.authorize("cycle:T001", "cycle:T002")

        def stopped(tasks):
            self.book.stop()
            self.deliver("T001")
            self.record("T001", tasks)
            return 0

        self.outcomes = [stopped]
        self.drive()
        self.assertEqual((self.states_of_steps(), self.outcome()), (["done", "pending"], ("stopped", "stop_requested")))

    def test_close_lets_the_step_end_without_a_notice(self):
        self.authorize("cycle:T001", "cycle:T002")

        def closed(tasks):
            self.book.close()
            self.deliver("T001")
            self.record("T001", tasks)
            return 0

        self.outcomes = [closed]
        self.drive()
        self.assertEqual((len(self.launched), self.outcome()[0], self.notices), (1, "closed", []))

    def test_a_busy_project_leaves_the_step_for_later(self):
        self.authorize("cycle:T001")

        def busy(_):
            raise Busy("ocupado")

        self.outcomes = [busy]
        self.assertEqual(self.drive(), 0)
        self.assertEqual((self.states_of_steps(), self.outcome()[0], self.notices), (["pending"], "open", []))

    def test_a_worker_that_outlived_its_executor_keeps_the_step(self):
        self.authorize("cycle:T001")
        with self.book.change() as document:
            document["authorized"]["steps"][0]["state"] = "running"
        with exclusive(self.root / ".git", self.root):
            self.assertEqual(self.drive(), 0)
        self.assertEqual((self.launched, self.states_of_steps()), ([], ["running"]))


class BetweenStepsTests(ExecutorCase):
    def outside_commit(self):
        self.write("fora.txt")
        self.commit("de fora")

    def test_a_commit_before_a_dead_executor_marks_the_step_is_not_promoted(self):
        self.authorize("cycle:T001,T002", "promote")

        def died(_):
            for task in ("T001", "T002"):
                self.deliver(task)
            self.record("T002", ["T001", "T002"])
            raise Crash

        self.outcomes = [died]
        with self.assertRaises(Crash):
            self.drive()
        ended = git(self.root, "rev-parse", "HEAD")
        self.outside_commit()
        self.drive()
        self.assertEqual((self.outcome(), self.promoted), (("stopped", "moved"), []))
        self.assertEqual(self.book.authorized()["steps"][0]["commit"], ended)

    def test_a_commit_after_a_manual_resume_is_not_promoted(self):
        self.authorize("cycle:T001", "promote")

        def paused(tasks):
            self.record("T001", tasks, "paused")
            return 130

        self.outcomes = [paused]
        self.drive()
        # A person runs run --resume, and the cycle ends out of the runbook.
        self.deliver("T001")
        self.record("T001", ["T001"])
        self.outside_commit()
        self.book.resume()
        self.executor(replace=lambda: None).run(person=True)
        self.drive()
        self.assertEqual((self.outcome(), self.promoted), (("stopped", "moved"), []))

    def test_stop_between_steps_is_immediate_and_launches_nothing(self):
        self.authorize("cycle:T001", "cycle:T002")
        # This executor ends the first step and its replacement has not started yet.
        self.executor().run()
        self.assertEqual(self.book.stop(), "Roteiro parado.")
        self.assertEqual(self.drive(), 0)
        self.assertEqual((self.outcome(), self.states_of_steps()),
                         (("stopped", "stop_requested"), ["done", "pending"]))
        self.assertEqual(len(self.launched), 1)


class StopTests(ExecutorCase):
    def ends(self, state, code=1, cause=None, **extra):
        def outcome(tasks):
            self.record("T001", tasks, state, cause, **extra)
            return code

        return outcome

    def check(self, outcome, reason):
        self.authorize("cycle:T001", "cycle:T002")
        self.outcomes = [outcome]
        self.drive()
        self.assertEqual((self.outcome(), self.states_of_steps()), (("stopped", reason), ["running", "pending"]))
        self.assertEqual((self.book.authorized()["stopped"], self.notices), (1, ["stop"]))

    def test_each_failed_end_stops_the_runbook_at_the_step(self):
        def blocked(tasks):
            self.states["T001"] = "BLOCKED"
            self.save_backlog()
            self.record("T001", tasks)
            return 2

        def unapproved(tasks):
            self.deliver("T001", approved=False)
            self.record("T001", tasks)
            return 0

        def refused(_):
            raise RuntimeError("recusado")

        for outcome, reason in ((self.ends("stopped"), "failed"), (self.ends("interrupted", 130), "interrupted"),
                                (self.ends("paused", 130), "paused"), (self.ends("cancelled", 130), "cancelled"),
                                (self.ends("running", -9), "dead"), (lambda _: 1, "refused"), (refused, "refused"),
                                (blocked, "blocked"), (unapproved, "not_approved"),
                                (self.ends("stopped", cycle={"overage": True}), "overage")):
            with self.subTest(reason=reason):
                self.states = {"T001": "TODO", "T002": "TODO"}
                self.save_backlog()
                git(self.root, "update-ref", "-d", "refs/flexus/completed/T001")
                self.book.path.unlink(missing_ok=True)
                self.notices.clear()
                self.check(outcome, reason)

    def test_an_approval_of_an_earlier_attempt_does_not_count(self):
        self.deliver("T001")
        self.states["T001"] = "TODO"
        self.save_backlog()

        def unverified(tasks):
            self.deliver("T001", approved=False)
            self.record("T001", tasks, "stopped")
            return 1

        self.check(unverified, "failed")
        self.assertEqual((len(self.launched), self.promoted), (1, []))

    def waiting(self, **cycle):
        return self.ends("waiting_quota", 3, "quota",
                         wait={"cause": "quota", "resumes_at": "2099-01-01T00:00:00Z", "count": 1}, cycle=cycle)

    def test_a_quota_wait_keeps_the_step_running(self):
        self.authorize("cycle:T001")
        self.outcomes = [self.waiting(auto_resume={"limit": 1, "used": 0})]
        self.assertEqual(self.drive(), 3)
        self.assertEqual((self.states_of_steps(), self.outcome()[0], self.notices), (["running"], "open", []))
        self.assertEqual(self.book.authorized()["waiting"], "2099-01-01T00:02:00Z")

    def test_a_provider_wait_due_now_is_resumed_by_tick(self):
        self.authorize("cycle:T001")
        wait = self.ends("waiting_provider", 3, "provider",
                         wait={"cause": "provider", "resumes_at": "2027-01-01T00:00:00Z", "count": 1},
                         cycle={"auto_resume": {"limit": 1, "used": 0}})
        self.authorize("cycle:T001")
        with self.book.change() as document:
            document["authorized"]["steps"][0].update(state="running", before=None)
        wait(["T001"])

        def ticked(_):
            self.deliver("T001")
            return 0

        self.outcomes = [ticked]
        self.assertEqual(self.drive(), 0)
        self.assertEqual((self.launched, self.outcome()[0]), ([["tick", "--execution", "principal"]], "finished"))

    def test_a_wait_that_nothing_resumes_stops(self):
        for cycle, reason in (({}, "not_authorized"), ({"auto_resume": {"limit": 0, "used": 0}}, "limit")):
            with self.subTest(reason=reason):
                self.book.path.unlink(missing_ok=True)
                self.notices.clear()
                due = self.ends("waiting_quota", 3, "quota", cycle=cycle,
                                wait={"cause": "quota", "resumes_at": "2027-01-01T00:00:00Z", "count": 1})
                self.check(due if reason == "limit" else self.waiting(), reason)

    def test_resume_continues_the_stopped_cycle_or_opens_another_after_a_cancel(self):
        for state, expected in (("stopped", "--resume"), ("cancelled", "--tasks")):
            with self.subTest(state=state):
                self.states = {"T001": "TODO", "T002": "TODO"}
                self.save_backlog()
                git(self.root, "update-ref", "-d", "refs/flexus/completed/T001")
                self.book.path.unlink(missing_ok=True)
                self.authorize("cycle:T001")
                self.outcomes = [self.ends(state)]
                self.drive()
                self.book.resume()

                def delivered(_):
                    self.deliver("T001")
                    self.record("T001", ["T001"])
                    return 0

                self.launched.clear()
                self.outcomes = [delivered]
                self.assertEqual(self.executor().run(person=True), 0)
                self.assertIn(expected, self.launched[0])
                self.assertEqual(self.outcome()[0], "finished")

    def test_promotion_is_refused_without_the_state_of_the_last_cycle(self):
        for change, reason in (("commit", "moved"), ("dirty", "dirty"), ("ref", "not_approved")):
            with self.subTest(reason=reason):
                self.states = {"T001": "TODO", "T002": "TODO"}
                self.save_backlog()
                self.book.path.unlink(missing_ok=True)
                self.authorize("cycle:T001", "promote")
                self.executor().run()
                if change == "commit":
                    self.write("fora.txt")
                    self.commit("de fora")
                elif change == "dirty":
                    self.write("sujo.txt")
                else:
                    git(self.root, "update-ref", "-d", "refs/flexus/completed/T001")
                self.executor().run()
                self.assertEqual((self.outcome(), self.promoted), (("stopped", reason), []))
                (self.root / "sujo.txt").unlink(missing_ok=True)

    def test_a_failed_promotion_stops_the_runbook(self):
        def refused(_):
            raise RuntimeError("gate reprovado")

        self.authorize("cycle:T001", "promote")
        self.drive(promote=refused)
        self.assertEqual((self.outcome(), self.states_of_steps()), (("stopped", "promotion"), ["done", "running"]))


if __name__ == "__main__":
    unittest.main()
