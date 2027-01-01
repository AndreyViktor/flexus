"""Which PASS the gates repeated before the session of a resumption reuse, with real Git, records and CycleGates."""
import contextlib
import io
import unittest
from types import SimpleNamespace

from runner.gates import gates
import test_turn_reuse

OWN = ("docs/TASKS.md", "docs/PROGRESS.md", "docs/ROADMAP.md", "docs/FINDINGS.md", "docs/specs/s.md",
       "docs/design/d.md", "docs/history/progress/T001.md", "docs/evidence/T001.md",
       "docs/handoffs/T001/1-technical_planner.json")


class ResumeReuseTests(unittest.TestCase):
    """The cycle and the records of TurnReuseTests, in a task that a resumption adopted."""
    # Taken through the module, so the loader does not run its tests again here.
    setUp, git = test_turn_reuse.TurnReuseTests.setUp, test_turn_reuse.TurnReuseTests.git
    gate, runs = test_turn_reuse.TurnReuseTests.gate, test_turn_reuse.TurnReuseTests.runs
    definition, cycle = test_turn_reuse.TurnReuseTests.definition, test_turn_reuse.TurnReuseTests.cycle
    record, forget = test_turn_reuse.TurnReuseTests.record, test_turn_reuse.TurnReuseTests.forget
    reused = staticmethod(test_turn_reuse.TurnReuseTests.reused)

    def commit(self, *paths):
        for path in paths:
            target = self.root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("a", encoding="utf-8") as stream:
                stream.write("mudou\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "docs(T001): mudança")
        return self.git("rev-parse", "HEAD")

    def passed(self, *changes):
        """A gate with a PASS of another cycle on a commit of the task, followed by a commit with these changes."""
        self.git("reset", "-q", "--hard", self.base)
        self.forget()
        unit = self.gate("unit", self.logs / "absent")
        self.approved = self.commit("product.py")
        self.record("earlier", unit, gates.PASS, self.approved, self.definition(unit), "2027-01-01T00:00:01Z")
        self.commit(*changes or OWN)
        return unit

    def resumed(self, unit, consumer=False, experiment=False, session=False):
        """Run the round of a resumption and return what its gate reused."""
        cycle = self.cycle("resumed", [unit])
        cycle.target.consumer, cycle.experiment = consumer, experiment
        cycle.execution = SimpleNamespace(document={"task": {"id": "T001", "base": self.base, "attempt": 1}})
        if session:
            cycle.records.session("developer", 3, 1, 1)
        with contextlib.redirect_stdout(io.StringIO()):
            cycle.check_with_gates(self.root)
        return [found for found, _ in self.reused(cycle)]

    def assertRuns(self, unit, **case):
        self.assertEqual((self.resumed(unit, **case), self.runs(unit)), ([None], 1))

    def test_pass_of_another_task_counts_after_planning_documents_and_own_records(self):
        # T136 C4
        unit = self.passed()
        self.assertEqual((self.resumed(unit), self.runs(unit)), ([self.approved], 0))

    def test_any_other_change_runs_the_gate(self):
        # T136 C5
        for path in ("code.py", "tests/test_code.py", "quality-gates/dogfood.json", "docs/GATES.md",
                     "docs/evidence/T002.md", "docs/handoffs/T002/1-technical_planner.json"):
            with self.subTest(path):
                self.assertRuns(self.passed("docs/TASKS.md", path))

    def test_consumer_experiment_and_delivery_of_a_role_run_the_gate(self):
        # T136 C4 and C5
        for case in ("consumer", "experiment", "session"):
            with self.subTest(case):
                self.assertRuns(self.passed(), **{case: True})

    def test_other_definition_or_environment_runs_the_gate(self):
        # T136 C5
        for name, change in (("definition", {"runtime": "b" * 40}), ("environment", {"environment": "outro"})):
            with self.subTest(name):
                unit = self.passed()
                self.forget()
                self.record("earlier", unit, gates.PASS, self.approved, self.definition(unit, **change),
                            "2027-01-01T00:00:01Z")
                self.assertRuns(unit)

    def other_branch(self):
        return self.git("commit-tree", f"{self.base}^{{tree}}", "-p", self.base, "-m", "outra branch")

    def test_later_failure_of_any_branch_runs_the_gate(self):
        # T136 C5
        for status in (gates.FAIL, gates.BLOCKED):
            for elsewhere in (False, True):
                with self.subTest(status=status, elsewhere=elsewhere):
                    unit = self.passed()
                    commit = self.other_branch() if elsewhere else self.approved
                    self.record("later", unit, status, commit, self.definition(unit), "2027-01-01T00:00:02Z")
                    self.assertRuns(unit)

    def test_later_pass_of_another_branch_does_not_hide_the_one_of_this_history(self):
        # T136 C4
        unit = self.passed()
        self.record("later", unit, gates.PASS, self.other_branch(), self.definition(unit), "2027-01-01T00:00:02Z")
        self.assertEqual((self.resumed(unit), self.runs(unit)), ([self.approved], 0))


if __name__ == "__main__":
    unittest.main()
