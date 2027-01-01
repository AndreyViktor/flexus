"""Executions in worktrees, shown one card each in the status of the panel."""
from __future__ import annotations

from contextlib import ExitStack
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from panel_case import BASE, at, repository, runner_cycle

from panel.__main__ import Panel
from panel.source import Source
from providers.contract import Waiting
from runner import executions
from runner.delivery.outcomes import DeliveryError
from runner.machine import state
from runner.records import moments, telemetry

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "worktrees"))
from worktree_case import WorktreeCase  # noqa: E402

BACKLOG = "| T001 | IN_PROGRESS | — | Primeira | Faz algo. |\n| T002 | IN_PROGRESS | — | Segunda | Faz outra. |\n"


class ExecutionsTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = repository(directory.name)
        (self.project / "docs").mkdir()
        (self.project / "docs/TASKS.md").write_text(BACKLOG)
        self.common = self.project / ".git"

    def test_two_worktree_executions_each_get_a_card(self):
        with executions.reserve(self.common, self.project, "T001", planning=True), \
                executions.reserve(self.common, self.project, "T002", planning=True):
            source = Source(self.project)
            source.refresh()
            with mock.patch.object(moments, "now", lambda: at(10)):
                status = source.status()
        self.assertEqual(len(status.get("executions") or []), 2)


def alive(second):
    """Name of a cycle whose Runner is this process."""
    return f"20990101T0000{second:02d}-{os.getpid()}"


class CardsTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = directory.name
        self.held = ExitStack()
        self.addCleanup(self.held.close)
        self.project = self.backlog(repository(self.directory))
        self.runtime = repository(self.directory, "runtime")
        (self.runtime / "scripts").mkdir()
        (self.runtime / "scripts/flexus-worktree.py").write_text("")

    def backlog(self, project):
        (project / "docs").mkdir()
        (project / "docs/TASKS.md").write_text(BACKLOG)
        return project

    def reserve(self, task, project=None):
        project = project or self.project
        record, _ = self.held.enter_context(executions.reserve(project / ".git", project, task, planning=True))
        self.addCleanup(shutil.rmtree, record.worktree, True)
        return record

    def running(self, task, second, project=None, then=None):
        project = project or self.project
        record = self.reserve(task, project)
        runner_cycle(project, name=alive(second), task=task, record=record, queue=(), closed=False, then=then)
        return record

    def stopped(self, task, second, error, **values):
        """An execution whose cycle ended with this error."""
        record = self.reserve(task)
        runner_cycle(self.project, error, name=alive(second), task=task, record=record, queue=(), **values)
        return record

    def status(self, now=at(10), promoted=None):
        source = Source(self.project, promoted)
        source.refresh()
        with mock.patch.object(moments, "now", lambda: now):
            return source.status()

    def machine(self, *others):
        panel = Panel([self.project, *others])
        with mock.patch.object(moments, "now", lambda: at(10)):
            return panel.get("/api/projects/projeto/status")

    def test_each_execution_has_its_cycle_and_commands_that_name_it(self):
        first, second = self.running("T001", 1), self.running("T002", 2)
        found = self.status(promoted=self.runtime)
        self.assertEqual({cycle["task"]: cycle["execution"] for cycle in found["cycles"]},
                         {"T001": first.id, "T002": second.id})
        for item in found["executions"]:
            for command in item["commands"].values():
                self.assertIn(f"--execution {item['id']}", command)

    def test_one_execution_of_the_principal_checkout_stays_as_before(self):
        runner_cycle(self.project, name=alive(1), queue=(), closed=False)
        found = self.machine()
        self.assertEqual((found["machine"]["total"], found["machine"]["others"]), (1, []))
        self.assertEqual([item["id"] for item in found["executions"]], ["principal"])
        commands = self.status(promoted=self.runtime)
        self.assertNotIn("--execution", str([commands["commands"], commands["executions"]]))

    def checking(self, task, second):
        """A reserved execution whose Runner still checks the initial commit."""
        record = self.reserve(task)
        records = telemetry.Telemetry(self.project / ".git" / telemetry.DIRECTORY)
        records.name = alive(second)
        with mock.patch.object(moments, "now", lambda: at(0)):
            records.start("implementation", record.id, state.current_process(), None, task, 1)
            records.gates_open("task", BASE, False, ["runner"])
        self.addCleanup(records._events.close)
        return record

    def test_the_initial_check_of_a_worktree_is_not_a_stop(self):
        # The origin branch keeps the task to do while its worktree works on it.
        (self.project / "docs/TASKS.md").write_text(BACKLOG.replace("IN_PROGRESS", "TODO"))
        opened = []
        for second, task in enumerate(("T001", "T002"), 1):
            opened.append(self.checking(task, second).id)
            with self.subTest(len(opened)):
                found = self.status()
                self.assertEqual(found["attention"], [])
                self.assertEqual(sorted((check["execution"], check["state"]) for check in found["checks"]),
                                 [(name, "running") for name in opened])

    def test_each_wait_holds_its_box(self):
        for kind, wait, box in (("gates", lambda records: records.gates_waiting("task", "0" * 40), "gates"),
                                ("integration", lambda records: records.integration_waiting("turn"), "integration"),
                                ("files", lambda records: records.files_waiting(["T002-1"], ["x.py"]), "tester")):
            with self.subTest(kind):
                self.doCleanups()
                self.setUp()
                self.running("T001", 1, then=wait)
                cycle, = self.status()["cycles"]
                self.assertEqual((cycle["wait"]["kind"], cycle["phase"]["kind"]), (kind, "waiting"))
                self.assertIsNotNone(cycle["wait"]["since"])
                held = [step["id"] for step in cycle["diagram"]["steps"] if step["state"] == "held"]
                self.assertEqual(held, [box])

    def test_wait_for_quota_tells_since_when_and_holds_the_step(self):
        self.stopped("T001", 1, Waiting("sem cota", "quota", "claude-code", at(50), 1))
        cycle, = self.status()["cycles"]
        self.assertEqual((cycle["wait"]["kind"], cycle["wait"]["until"]), ("quota", at(50)))
        self.assertIn("held", [step["state"] for step in cycle["diagram"]["steps"]])

    def test_the_one_that_needs_a_person_comes_first_in_either_order(self):
        quota = Waiting("sem cota", "quota", "claude-code", at(50), 1)
        failure = DeliveryError("recusada")
        for first, second in (((quota, "T001"), (failure, "T002")), ((failure, "T001"), (quota, "T002"))):
            with self.subTest(first=first[1], cause=type(first[0]).__name__):
                self.doCleanups()
                self.setUp()
                self.stopped(first[1], 1, first[0])
                self.stopped(second[1], 2, second[0])
                found = [(item["kind"], item["alone"]) for item in self.status()["attention"]]
                self.assertEqual(found, [("stopped", False), ("waiting", True)])

    def test_a_wait_only_goes_on_alone_with_an_authorized_and_timely_resumption(self):
        quota = Waiting("sem cota", "quota", "claude-code", at(50), 1)
        for case, automatic, now, alone in (("authorized", (5, 2), at(10), True), ("limit", (5, 5), at(10), False),
                                            ("none", None, at(10), False), ("late", (5, 2), at(120), False)):
            with self.subTest(case):
                self.doCleanups()
                self.setUp()
                self.stopped("T001", 1, quota, automatic=automatic)
                item, = [item for item in self.status(now=now)["attention"] if item["task"] == "T001"]
                self.assertEqual(item["alone"], alone)

    def test_the_next_task_is_not_one_that_an_execution_holds(self):
        (self.project / "docs/TASKS.md").write_text(BACKLOG.replace("IN_PROGRESS", "TODO"))
        self.reserve("T001")
        self.assertEqual(self.status()["next"]["id"], "T002")

    def test_machine_says_who_uses_and_who_waits_for_each_turn(self):
        other = self.backlog(repository(self.directory, "outro"))

        def gates(records):
            records.gates_open("task", "0" * 40, False, ["runner"])

        def queued(records):
            records.gates_waiting("task", "0" * 40)

        self.running("T001", 1, then=gates)
        self.running("T002", 2, then=queued)
        self.running("T001", 3, other, then=queued)
        found = self.machine(other)["machine"]
        who = lambda items: sorted((item["name"], item["task"]) for item in items)
        self.assertEqual(found["total"], 3)
        self.assertEqual(who(found["gates"]["using"]), [("projeto", "T001")])
        self.assertEqual(who(found["gates"]["waiting"]), [("outro", "T001"), ("projeto", "T002")])
        self.assertEqual([item["project"] for item in found["others"]], ["outro"])

    def test_machine_says_who_holds_the_integration_of_each_repository(self):
        self.running("T001", 1, then=lambda records: records.integration_open())
        self.running("T002", 2, then=lambda records: records.integration_waiting("turn"))
        turn, = self.machine()["machine"]["integration"]
        self.assertEqual(([item["task"] for item in turn["using"]], [item["task"] for item in turn["waiting"]]),
                         (["T001"], ["T002"]))


if __name__ == "__main__":
    unittest.main()


class PauseTest(WorktreeCase):
    """The real command of an installed runtime, with two executions of one project."""

    def test_the_pause_reaches_only_the_chosen_execution(self):
        self.init()
        root = self.consumer()
        (root / "docs/TASKS.md").write_text(BACKLOG)
        self.git(root, "commit", "-qam", "tarefas independentes")
        held = ExitStack()
        self.addCleanup(held.close)
        records = []
        for second, task in enumerate(("T001", "T002"), 1):
            record, _ = held.enter_context(executions.reserve(root / ".git", root, task))
            self.addCleanup(shutil.rmtree, record.worktree, True)
            runner_cycle(root, name=alive(second), task=task, record=record, queue=(), closed=False)
            records.append(record)

        def files(record):
            return {path.name: path.read_bytes() for path in (record.directory / state.DIRECTORY).iterdir()}

        before = [files(record) for record in records]
        panel = Panel([root], self.runtime, actions=True)
        name, = panel.sources
        with mock.patch.dict(os.environ, self.env):
            panel.post("/api/action", {"project": name, "action": "pause", "task": "T002",
                                       "execution": records[1].id})
        self.assertEqual(files(records[0]), before[0])
        self.assertNotEqual(files(records[1]), before[1])
