"""Integration in series of an execution in a worktree: real Git and gates, simulated sessions of the roles."""
from dataclasses import replace
import fcntl
import os
import shutil
import subprocess
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from runner import executions
from runner.cycle import cycle
from runner.cycle.refs import compared_base, integration_prefix
from runner.delivery.outcomes import DeliveryError, NoProgress
from runner.gates import code_limits, gates
from runner.machine import integration, state
from runner.machine.locks import exclusive
from delivery_case import BACKLOG, DEVELOPER, FULL, REVIEWER, DeliveryCase, case
from test_state import AGENTS, CYCLE

CORRECTED = FULL + [DEVELOPER, REVIEWER]
OTHER_TEST = "tests/test_other.py"
CONFLICTING = "NAME = 'flexus'\n\n\ndef total(values):\n    return len(values)\n"


def interrupt(*_):
    raise KeyboardInterrupt


class IntegrationTests(DeliveryCase):
    """self.root is the worktree of the execution, and self.project the principal checkout."""

    def setUp(self):
        super().setUp()
        self.project = self.root
        self.common = self.project / ".git"
        reservation = executions.reserve(self.common, self.project, "T001")
        self.record, _ = reservation.__enter__()
        self.addCleanup(shutil.rmtree, self.record.worktree, True)
        self.addCleanup(reservation.__exit__, None, None, None)
        self.root = self.record.worktree
        self.directory = self.record.directory / state.DIRECTORY
        self.claims = executions.Claims(self.common, self.record.id)
        self.execution = state.Execution(self.directory, {
            **CYCLE, "base": self.git("rev-parse", "HEAD"),
            "authorizations": {"recoveries": 0, "logs": False, "overage": False}}, AGENTS, claims=self.claims)
        # Commits where the gates of an integration passed, and what runs before those gates.
        self.passed = []
        self.before_gates = lambda: None

    def run_task(self, **options):
        real = cycle.run

        def run(*args, **kwargs):
            check = kwargs["check_clean_git"]

            def gates(root):
                self.before_gates()
                check(root)
                self.passed.append(self.git("rev-parse", "HEAD"))

            entering = integration.Integration(self.record, self.common, self.execution, gates, self.records)
            return real(*args, integration=entering, **kwargs)

        with patch.object(cycle, "run", run):
            return super().run_task(**options)

    def resume(self, **overrides):
        document = cycle.recorded_execution(state.Execution(self.directory))
        fixed = state.fixed_cycle(document)
        self.execution = state.Execution(self.directory, fixed, AGENTS, claims=self.claims)
        integration.complete(self.root, document, self.claims.refs)
        self.sessions.clear()
        return self.run_task(resume=document, **overrides)

    def document(self):
        return state.Execution(self.directory).load()

    def of_project(self, *args):
        return subprocess.run(["git", *args], cwd=self.project, capture_output=True, text=True,
                              check=True).stdout.strip()

    def tip(self):
        return self.of_project("rev-parse", "refs/heads/main")

    def person(self, message="docs: pessoa", **files):
        """A commit of a person in the source branch, made while the execution runs."""
        for path, text in files.items():
            path = {"backlog": BACKLOG, "product": "product.py", "test": OTHER_TEST, "note": "note.txt"}[path]
            (self.project / path).parent.mkdir(parents=True, exist_ok=True)
            (self.project / path).write_text(text, encoding="utf-8")
            self.of_project("add", path)
        self.of_project("commit", "-qm", message)
        return self.tip()

    def then(self, action):
        """The first developer implements the task while a person acts on the source branch."""
        def implement():
            self.implement()
            action()

        return implement

    def resolve(self):
        self.state("IN_PROGRESS")
        self.write("product.py", "NAME = 'flexus'\n\n\ndef total(values):\n    return sum(values)\n")
        self.hand(DEVELOPER)

    def assertIntegrated(self, commit):
        self.assertEqual(self.tip(), self.git("rev-parse", "HEAD"))
        self.assertIn("| T001 | DONE |", self.of_project("show", f"main:{BACKLOG}"))
        self.of_project("merge-base", "--is-ancestor", commit, "main")
        self.assertEqual(self.of_project("status", "--porcelain"), "")
        self.assertEqual(self.document()["task"]["stage"], "done")

    def test_approved_task_enters_the_source_branch_with_the_commits_of_a_person(self):
        row = "| T002 | TODO | — | outra | aceite |\n"
        start = self.tip()
        made = []
        result, output = self.run_task(developer=[self.then(lambda: made.append(self.person(
            backlog=(self.project / BACKLOG).read_text() + row, note="nota\n")))])
        self.assertEqual((result, self.roles()), (0, FULL))
        self.assertIn("integrado em main", output)
        self.assertIntegrated(made[0])
        self.assertIn(row.strip(), self.of_project("show", f"main:{BACKLOG}"))
        self.assertNotEqual(start, made[0])
        # The commit that entered is the last one whose gates passed.
        self.assertEqual(self.passed[-1], self.tip())
        self.assertEqual(self.of_project("log", "-1", "--format=%s", "main"), "chore(T001): atualizar a branch com main")

    def test_limits_compare_with_the_source_that_an_update_brought(self):
        branches = "".join(f"    if value == {number}:\n        return {number}\n" for number in range(12))
        start = self.tip()
        made = []
        result, _ = self.run_task(developer=[self.then(lambda: made.append(
            self.person(test=f"def complex_case(value):\n{branches}    return 0\n")))])
        self.assertEqual(result, 0)
        reference = compared_base(self.root, "T001", start, self.claims.refs)
        self.assertEqual(reference, made[0])
        context = gates.Context(self.root, start, frozenset())
        self.assertIn("complex_case: complexidade 13", code_limits.check(context))
        self.assertIsNone(code_limits.check(replace(context, initial=reference)))

    def test_commit_made_during_the_gates_of_the_integration_is_updated_and_checked_again(self):
        made = []

        def during():
            # Only the gates of the update, and only once.
            if len(self.git("rev-list", "--parents", "-n", "1", "HEAD").split()) > 2 and len(made) == 1:
                made.append(self.person(note="durante os gates\n"))

        self.before_gates = during
        result, _ = self.run_task(developer=[self.then(lambda: made.append(self.person(note="antes\n")))])
        self.assertEqual(result, 0)
        self.assertEqual(len(made), 2)
        self.assertIntegrated(made[1])
        self.assertEqual(self.passed[-1], self.tip())

    def test_conflict_returns_to_the_developer_and_a_new_review(self):
        made = []
        self.recoveries = 1
        self.execution.cycle["authorizations"]["recoveries"] = 1

        def marked():
            self.state("IN_PROGRESS")
            self.hand(DEVELOPER)

        result, output = self.run_task(developer=[
            self.then(lambda: made.append(self.person(product=CONFLICTING))), marked, self.resolve])
        self.assertEqual((result, self.roles()), (0, FULL + [DEVELOPER, DEVELOPER, REVIEWER]))
        self.assertIn("restam marcadores de conflito em product.py", output)
        self.assertIn("Conflitos a resolver nesse commit", self.sessions[4]["prompt"])
        self.assertIn(f"Integração recusada: docs/handoffs/T001/4-reviewer.json · origem {made[0]}",
                      self.sessions[-1]["prompt"])
        self.assertIntegrated(made[0])
        self.assertEqual(self.document()["task"]["corrections_left"], 1)

    def test_changes_that_only_fail_together_return_to_the_developer(self):
        together = case("Other", "self.assertEqual(product.total([1]), getattr(product, 'EXPECTED', 0))")
        made = []

        def adapt():
            self.state("IN_PROGRESS")
            self.write("product.py", self.read("product.py") + "\nEXPECTED = 1\n")
            self.hand(DEVELOPER)

        result, _ = self.run_task(developer=[self.then(lambda: made.append(self.person(test=together))), adapt])
        self.assertEqual((result, self.roles()), (0, CORRECTED))
        self.assertIn("Testes que falharam", self.sessions[4]["prompt"])
        self.assertIntegrated(made[0])

    def test_rejection_without_a_correction_left_stops_with_the_source_intact(self):
        made = []

        def adjust():
            self.write("product.py", self.read("product.py") + "# ajuste\n")
            self.hand(DEVELOPER, resolutions=[{"finding": "R1", "action": "ajuste"}])

        def adjust_and_conflict():
            adjust()
            made.append(self.person(product=CONFLICTING))

        with self.assertRaisesRegex(NoProgress, "sem correção disponível"):
            self.run_task(developer=[self.implement, adjust, adjust_and_conflict],
                          reviewer=[lambda: self.request_changes("R1")] * 2)
        self.assertEqual(self.tip(), made[0])
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertNotIn("<<<<<<<", self.read("product.py"))

    def test_interruption_at_any_point_keeps_the_source_checked_and_resumes_without_review(self):
        real_move, real_advance = integration._move, integration.Integration._advance

        def moved(root, commit):
            real_move(root, commit)
            raise KeyboardInterrupt

        def advanced(*args):
            real_advance(*args)
            raise KeyboardInterrupt

        def gates_of_update():
            if len(self.git("rev-list", "--parents", "-n", "1", "HEAD").split()) > 2:
                raise KeyboardInterrupt

        points = {
            "before the turn": patch.object(integration.Integration, "_turn", interrupt),
            "after the ref": patch.object(integration, "_move", interrupt),
            "after the branch moved": patch.object(integration, "_move", moved),
            "during the gates": None,
            "before the advance": patch.object(integration.Integration, "_advance", interrupt),
            "after the advance": patch.object(integration.Integration, "_advance", advanced),
            "before DONE": patch.object(state.Execution, "conclude", interrupt),
        }
        for name, point in points.items():
            with self.subTest(name):
                self.doCleanups()
                self.setUp()
                made = []
                if point is None:
                    self.before_gates = gates_of_update
                    point = patch.object(integration, "_move", real_move)
                with point, self.assertRaises(KeyboardInterrupt):
                    self.run_task(developer=[self.then(lambda: made.append(self.person(note="pessoa\n")))])
                self.assertIn(self.tip(), [made[0], *self.passed])
                self.before_gates = lambda: None
                result, _ = self.resume()
                self.assertEqual((result, self.roles()), (0, []))
                self.assertIntegrated(made[0])

    def test_interrupted_rejection_is_completed_by_the_resumption(self):
        for name, target, attribute in (("before the state", state.Execution, "reject"),
                                        ("before the branch moved", integration, "_move")):
            with self.subTest(name):
                self.doCleanups()
                self.setUp()
                made = []
                with patch.object(target, attribute, interrupt), self.assertRaises(KeyboardInterrupt):
                    self.run_task(developer=[self.then(lambda: made.append(self.person(product=CONFLICTING)))])
                self.assertEqual(self.tip(), made[0])
                result, _ = self.resume(developer=[self.resolve])
                self.assertEqual((result, self.roles()), (0, [DEVELOPER, REVIEWER]))
                self.assertIntegrated(made[0])

    def test_record_cannot_reject_an_integration_on_its_own(self):
        with self.assertRaises(KeyboardInterrupt):
            self.run_task(developer=[self.then(lambda: self.person(product=CONFLICTING)), interrupt])
        for ref in self.of_project("for-each-ref", "--format=%(refname)",
                                   integration_prefix("T001", self.claims.refs)).split():
            self.of_project("update-ref", "-d", ref)
        with self.assertRaisesRegex(RuntimeError, "o Runner não confirma a integração recusada"):
            self.resume()

    def test_local_changes_of_the_principal_checkout_are_never_lost(self):
        (self.project / "local.txt").write_text("de uma pessoa\n")
        made = []

        def change():
            made.append(self.person(note="pessoa\n"))
            (self.project / "product.py").write_text("# trabalho local\n")

        with self.assertRaisesRegex(DeliveryError, "(?s)integração pendente.*product.py"):
            self.run_task(developer=[self.then(change)])
        self.assertEqual(((self.project / "product.py").read_text(), self.tip()), ("# trabalho local\n", made[0]))
        self.of_project("checkout", "--", "product.py")
        result, _ = self.resume()
        self.assertEqual((result, self.roles()), (0, []))
        self.assertEqual((self.project / "local.txt").read_text(), "de uma pessoa\n")
        self.assertEqual(self.tip(), self.git("rev-parse", "HEAD"))

    def test_source_branch_out_of_any_checkout_advances(self):
        self.of_project("switch", "-qc", "outra")
        result, _ = self.run_task()
        self.assertEqual(result, 0)
        self.assertEqual(self.tip(), self.git("rev-parse", "HEAD"))
        self.assertNotEqual(self.of_project("rev-parse", "HEAD"), self.tip())

    def test_pending_work_of_the_principal_checkout_refuses_the_integration(self):
        principal = self.common / state.DIRECTORY

        def open_principal():
            execution = state.Execution(principal, {**CYCLE, "authorizations": {
                "recoveries": 0, "logs": False, "overage": False}}, AGENTS)
            execution.begin("T002", self.tip(), "developer", selection=None, queue=None, limit=1, started=1,
                            corrections=2)

        def in_progress():
            self.person(backlog=(self.project / BACKLOG).read_text() + "| T002 | IN_PROGRESS | — | outra | aceite |\n")

        for name, action, message in (("open execution", open_principal, "a execução principal, de T002"),
                                      ("task in progress", in_progress, "T002 está IN_PROGRESS")):
            with self.subTest(name):
                self.doCleanups()
                self.setUp()
                principal = self.common / state.DIRECTORY
                with self.assertRaisesRegex(DeliveryError, message):
                    self.run_task(developer=[self.then(action)])
                self.assertNotIn("| T001 | DONE |", self.of_project("show", f"main:{BACKLOG}"))

    def test_row_of_the_task_changed_by_a_person_stops_for_a_person(self):
        def change():
            self.person(backlog=(self.project / BACKLOG).read_text().replace("somar valores", "outro título"))

        with self.assertRaisesRegex(DeliveryError, "a linha de T001 em docs/TASKS.md"):
            self.run_task(developer=[self.then(change)])

    def test_second_integration_waits_for_the_turn_before_it_updates(self):
        descriptor = os.open(self.common / executions.DIRECTORY, os.O_RDONLY)
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        seen = []

        def release(_):
            seen.append((self.tip(), list(self.passed), len(self.git("rev-list", "--merges", "HEAD").split())))
            os.close(descriptor)

        made = []
        with patch.object(integration, "time", SimpleNamespace(sleep=release)):
            result, output = self.run_task(developer=[self.then(lambda: made.append(self.person(note="n\n")))])
        self.assertEqual(result, 0)
        self.assertIn("Integração aguardando a vez de outra execução", output)
        self.assertEqual(seen, [(made[0], [], 0)])
        self.assertIntegrated(made[0])
        # The wait is recorded once, when it begins, and then the turn that ends it.
        waits = [(event["event"], event.get("reason")) for event in self.records.events
                 if event["event"].startswith("integration")]
        self.assertEqual(waits, [("integration_waiting", "turn"), ("integration_open", None), ("integration", None)])

    def test_wait_for_the_cycle_of_the_principal_checkout_is_recorded(self):
        held = []

        def occupy():
            lock = exclusive(self.common, self.project)
            lock.__enter__()
            held.append(lock)

        def release(_):
            held.pop().__exit__(None, None, None)

        with patch.object(integration, "time", SimpleNamespace(sleep=release)):
            result, _ = self.run_task(developer=[self.then(occupy)])
        self.assertEqual(result, 0)
        self.assertEqual([event.get("reason") for event in self.records.events
                          if event["event"] == "integration_waiting"], ["principal"])


if __name__ == "__main__":
    unittest.main()
