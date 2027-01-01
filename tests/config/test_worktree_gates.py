"""Every test of tests/worktrees runs in exactly one gate of the dogfooding catalog."""
from collections import Counter
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from runner.gates import gates


CHECKOUT = Path(__file__).resolve().parents[2]
SUITE = "tests/worktrees"
# The command line of unittest itself reads the arguments of the gate, and the runner lists the tests instead of running.
LIST = """import sys
import unittest


class Lister:
    def run(self, suite):
        for item in suite:
            self.run(item) if isinstance(item, unittest.TestSuite) else print(item.id())
        return unittest.TestResult()


unittest.main(module=None, argv=["unittest", *sys.argv[1:]], testRunner=Lister(), exit=False)
"""


def listed(root, *arguments):
    result = subprocess.run([sys.executable, "-B", "-c", LIST, *arguments], cwd=root, capture_output=True, text=True)
    if result.returncode:
        raise AssertionError(result.stderr)
    return result.stdout.split()


def suite_gates():
    catalog = gates.read_catalog((CHECKOUT / "quality-gates/dogfood.json").read_text(encoding="utf-8"), "dogfood",
                                 gates.PROJECT)
    return [gate for gate in catalog.gates if SUITE in gate.command]


def division(root):
    """The tests of the suite that no gate runs, and those that the gates run more than once."""
    runs = Counter(test for gate in suite_gates()
                   for test in listed(root, *gate.command[gate.command.index("unittest") + 1:]))
    return sorted(set(listed(root, "discover", "-s", SUITE)) - set(runs)), sorted(runs - Counter(set(runs)))


class WorktreeGatesTests(unittest.TestCase):
    def test_every_test_of_the_suite_runs_in_exactly_one_required_gate(self):
        self.assertEqual(division(CHECKOUT), ([], []))
        self.assertEqual([gate.id for gate in suite_gates() if "task" not in gate.stages or not gate.required], [])

    def test_a_class_or_a_file_outside_the_gates_is_reported(self):
        with tempfile.TemporaryDirectory() as directory:
            suite = Path(directory, SUITE)
            suite.mkdir(parents=True)
            case = "class {}(unittest.TestCase):\n    def test_x(self):\n        pass\n"
            for name, classes in (("test_runtime_tick", ("TickTests", "ProjectsTests", "ScheduleTests", "NewTests")),
                                  ("test_runtime_new", ("TickTests",))):
                (suite / f"{name}.py").write_text("import unittest\n" + "".join(map(case.format, classes)),
                                                  encoding="utf-8")
            self.assertEqual(division(directory), (["test_runtime_new.TickTests.test_x",
                                                    "test_runtime_tick.NewTests.test_x"], []))


if __name__ == "__main__":
    unittest.main()
