"""Choice of the tasks that run together and the files that their plans reserve: real Git, simulated sessions."""
import contextlib
import io
import shutil
import unittest
from unittest.mock import patch

from flexus_config import workflows as profiles
from providers.contract import Waiting
from runner import executions, parallel
from runner.cycle import cycle
from runner.cycle.backlog import parse_tasks
from runner.delivery.outcomes import DeliveryError
from runner.machine import integration, state
from delivery_case import BACKLOG, DEVELOPER, FULL, PLANNED, PLANNER, REVIEWER, TESTER, DeliveryCase
from test_state import AGENTS, CYCLE

WORKFLOWS = profiles.defaults()


def tasks(*rows):
    return parse_tasks("".join(f"| {row} |\n" for row in rows))


class SelectionTests(unittest.TestCase):
    CHAIN = ("T001 | TODO | — | a | x", "T002 | DONE | T001 | b | x", "T003 | TODO | T002 | c | x",
             "T004 | TODO | — | d | x")

    def test_tasks_linked_by_dependencies_never_open_together(self):
        chain = tasks(*self.CHAIN)
        for pair in (("T001", "T002"), ("T001", "T003"), ("T003", "T001")):
            self.assertIn("dependência", parallel.obstacle(chain, *pair, WORKFLOWS))
        self.assertIsNone(parallel.obstacle(chain, "T001", "T004", WORKFLOWS))

    def test_pending_acceptance_releases_only_a_technical_dependency(self):
        found = tasks("T001 | DONE + ACEITE_PENDENTE | — | a | [AGUARDA_HUMANO] ver", "T002 | TODO | T001 | b | x",
                      "T003 | TODO | T001:tecnica | c | x")
        self.assertEqual(parallel.candidates(found, None, set()), ["T003"])

    def test_separation_holds_from_either_row(self):
        found = tasks("T001 | TODO | — | a | x", "T002 | TODO | — | b | [SEPARAR:T001] mesma tela. resto")
        for pair in (("T001", "T002"), ("T002", "T001")):
            self.assertIn("mesma tela", parallel.obstacle(found, *pair, WORKFLOWS))
        self.assertIsNone(parallel.following(found, None, {"T001"}, ["T001"], WORKFLOWS))

    def test_groups_say_why_each_task_waits(self):
        found = tasks("T001 | TODO | — | a | x", "T002 | TODO | T001 | b | x", "T003 | TODO | — | c | x",
                      "T004 | TODO | — | d | [SEPARAR:T001] mesma tela.", "T005 | TODO | — | e | [TRIVIAL] texto")
        lines = parallel.describe(found, None, 5, 2, WORKFLOWS)
        self.assertEqual(lines[0], "Grupo 1: T001, T003")
        text = "\n".join(lines)
        self.assertIn("T002 em série: depende de T001", text)
        self.assertIn("T004 em série: separada de T001 · mesma tela", text)
        self.assertIn("T005 em série: T005 tem um perfil sem technical_planner", text)
        self.assertIn("depois dos planos", lines[-1])
        self.assertIn("limite de 1", "\n".join(parallel.describe(found, ["T001", "T003"], 2, 1, WORKFLOWS)))

    def test_paths_overlap_by_equality_or_folder_and_tracking_documents_do_not_count(self):
        self.assertEqual(parallel.overlap(["a/b.py", "c.py"], ["a", "d.py"]), ["a/b.py"])
        self.assertEqual(parallel.overlap(["a"], ["a/b.py"]), ["a"])
        self.assertEqual(parallel.overlap(["a.py"], ["a"]), [])
        self.assertEqual(parallel.overlap([BACKLOG, "docs/DECISIONS.md"], [BACKLOG, "docs/DECISIONS.md"]),
                         ["docs/DECISIONS.md"])


class ParallelDeliveryTests(DeliveryCase):
    """self.root is the worktree of an execution of run --parallel, beside another one reserved by the test."""

    def setUp(self):
        super().setUp()
        self.project = self.root
        self.common = self.project / ".git"
        self.backlog("T001 | TODO | — | somar valores | total soma a lista", "T002 | TODO | — | outra | aceite")
        # A reservation holds the lock of its execution, as a running worker does.
        self.other, self.release_other = self.reserve("T002")
        self.record, _ = self.reserve("T001")
        self.root = self.record.worktree
        self.directory = self.record.directory / state.DIRECTORY
        self.claims = executions.Claims(self.common, self.record.id)
        self.execution = state.Execution(self.directory, {
            **CYCLE, "base": self.git("rev-parse", "HEAD"),
            "authorizations": {"recoveries": 0, "logs": False, "overage": False}}, AGENTS, claims=self.claims)

    def reserve(self, task):
        reservation = executions.reserve(self.common, self.project, task, planning=True)
        record, _ = reservation.__enter__()
        self.addCleanup(shutil.rmtree, record.worktree, True)
        held = [reservation]

        def release():
            if held:
                held.pop().__exit__(None, None, None)

        self.addCleanup(release)
        return record, release

    def run_task(self, **options):
        real = cycle.run
        entering = integration.Integration(self.record, self.common, self.execution, lambda root: None)
        files = parallel.Files(self.common, self.record)

        def after_plan(planned, plan):
            files.wait(planned, self.execution.attend, self.records.files_wait, self.records.files_waiting)
            entering.refresh(plan)

        def run(*args, **kwargs):
            kwargs["delivery"].after_plan = after_plan
            return real(*args, integration=entering, **kwargs)

        with patch.object(cycle, "run", run):
            return super().run_task(**options)

    def of_project(self, path, text):
        (self.project / path).write_text(text, encoding="utf-8")
        for command in (("add", path), ("commit", "-qm", "docs: pessoa")):
            self.root, worktree = self.project, self.root
            self.git(*command)
            self.root = worktree
        self.root, worktree = self.project, self.root
        commit = self.git("rev-parse", "HEAD")
        self.root = worktree
        return commit

    def events(self, name):
        return [event for event in self.records.events if event["event"] == name]

    def test_without_common_files_the_tasks_go_on_together(self):
        executions.keep_files(self.other.directory, ["other.py"])
        result, _ = self.run_task()
        self.assertEqual((result, self.roles()), (0, FULL))
        self.assertEqual(self.events("files_wait"), [])
        self.assertIn("product.py", parallel._read(self.record.directory)[1])

    def test_common_files_wait_for_the_other_execution_and_bring_the_source_branch(self):
        executions.keep_files(self.other.directory, ["product.py"])
        made, began = [], []

        def attend():
            # The wait attends to requests after it records its beginning, while it still goes on.
            if not began and self.events("files_waiting"):
                began.extend(self.events("files_waiting"))
                made.append(self.of_project("note.txt", "nota\n"))
                shutil.rmtree(self.other.directory)

        self.execution.attend = attend
        result, output = self.run_task()
        self.assertEqual((result, self.roles()), (0, FULL))
        self.assertIn("aguardando T002", output)
        waited, = self.events("files_wait")
        self.assertEqual((waited["holders"], waited["files"]), ([self.other.id], ["product.py"]))
        self.assertEqual([(event["holders"], event["files"]) for event in began], [([self.other.id], ["product.py"])])
        # The tester starts from the update, and the change is measured against what it brought.
        update = self.sessions[1]["before"]
        self.assertEqual(self.git("log", "-1", "--format=%s", update), "chore(T001): atualizar a branch com main")
        self.assertIn(f"Diferença da tarefa sobre a origem {made[0]}", self.sessions[1]["prompt"])
        self.assertEqual(self.events("integration")[0]["result"], "entered")

    def test_stopped_holder_stops_the_one_that_waits_and_a_resumption_finishes(self):
        executions.keep_files(self.other.directory, ["product.py"])
        other = state.Execution(self.other.directory / state.DIRECTORY, CYCLE, AGENTS)
        other.begin("T002", self.git("rev-parse", "HEAD"), PLANNER, selection=None, queue=None, limit=1, started=1,
                    corrections=2)
        self.release_other()
        with self.assertRaisesRegex(DeliveryError, f"a execução {self.other.id}"):
            self.run_task()
        self.assertEqual(self.roles(), [PLANNER])
        shutil.rmtree(self.other.directory)
        self.of_project("note.txt", "nota\n")
        document = cycle.recorded_execution(state.Execution(self.directory))
        self.execution = state.Execution(self.directory, state.fixed_cycle(document), AGENTS, claims=self.claims)
        self.sessions.clear()
        result, _ = self.run_task(resume=document)
        self.assertEqual((result, self.roles()), (0, FULL[1:]))

    def test_interruption_before_and_after_the_update_resumes_until_done(self):
        executions.keep_files(self.other.directory, ["other.py"])
        moved = integration._move

        def between_ref_and_branch(root, commit):
            raise KeyboardInterrupt

        def during_the_tester():
            raise KeyboardInterrupt

        def plan_and_person():
            self.plan()
            made.append(self.of_project("note.txt", "nota\n"))

        for point, patched, overrides in (("antes do avanço", between_ref_and_branch, {}),
                                          ("depois do avanço", moved, {TESTER: [during_the_tester]})):
            with self.subTest(point=point):
                made = []
                with patch.object(integration, "_move", patched), self.assertRaises(KeyboardInterrupt):
                    self.run_task(technical_planner=[plan_and_person], **overrides)
                document = cycle.recorded_execution(state.Execution(self.directory))
                self.execution = state.Execution(self.directory, state.fixed_cycle(document), AGENTS,
                                                 claims=self.claims)
                self.sessions.clear()
                result, _ = self.run_task(resume=document)
                self.assertEqual((result, self.roles()), (0, FULL[1:]))
                self.assertIn(f"sobre a origem {made[0]}", self.sessions[0]["prompt"])
                updates = self.git("log", "--format=%s", f"{made[0]}..HEAD").count("atualizar a branch")
                self.assertEqual(updates, 1)
                self.tearDown_execution()
                self.backlog_of_project()

    def backlog_of_project(self):
        """The task entered the source branch, so the next case starts from a source where it is still TODO."""
        self.root, worktree = self.project, self.root
        self.git("reset", "-q", "--hard", self.record.base)
        self.root = worktree

    def test_holder_waiting_for_quota_puts_the_other_one_in_the_same_wait(self):
        executions.keep_files(self.other.directory, ["product.py"])
        wait = {"state": "waiting_quota", "wait": {"cause": "quota", "provider": "claude-code",
                                                   "resumes_at": None, "count": 1}}
        self.release_other()
        with patch.object(executions, "_load", lambda directory: wait), self.assertRaises(Waiting) as raised:
            parallel.Files(self.common, self.record)._require_running(self.other)
        self.assertEqual((raised.exception.cause, raised.exception.count), ("quota", 1))

    def test_undeclared_and_declared_changes_to_files_in_use_are_reported(self):
        executions.keep_files(self.other.directory, ["shared.py"])

        def implement():
            self.write("shared.py", "x = 1\n")
            self.implement(deviations=[{"reason": "precisa", "paths": ["shared.py"]}])

        result, output = self.run_task(developer=[implement])
        self.assertEqual(result, 0)
        self.assertIn(f"em uso por T002 ({self.other.id}): shared.py", output)
        self.assertEqual(self.events("integration")[0]["shared"], ["shared.py"])

    def test_session_of_any_role_cannot_change_a_separation(self):
        executions.keep_files(self.other.directory, [])
        separate = lambda: self.replace(BACKLOG, "| aceite |", "| [SEPARAR:T001] motivo. |")
        for role, action in ((PLANNER, self.plan), (TESTER, self.red), (DEVELOPER, self.implement),
                             (REVIEWER, self.review)):
            with self.subTest(role=role):
                def change(action=action):
                    action()
                    separate()

                with self.assertRaisesRegex(RuntimeError, "SEPARAR"):
                    self.run_task(**{role: [change]})
                self.assertEqual(self.roles()[-1], role)
                self.tearDown_execution()

    def tearDown_execution(self):
        """Start the next case over, in the same worktree."""
        self.git("reset", "-q", "--hard", self.record.base)
        shutil.rmtree(self.directory, ignore_errors=True)
        for ref in self.git("for-each-ref", "--format=%(refname)", "refs/flexus").split():
            self.git("update-ref", "-d", ref)
        executions.keep_files(self.record.directory, None)
        self.sessions.clear()
        self.execution = state.Execution(self.directory, {
            **CYCLE, "base": self.record.base,
            "authorizations": {"recoveries": 0, "logs": False, "overage": False}}, AGENTS, claims=self.claims)


if __name__ == "__main__":
    unittest.main()
