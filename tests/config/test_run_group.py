"""The runner suite runs as independent group gates in the task stage, not as one whole-directory gate."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from runner import gates


CHECKOUT = Path(__file__).resolve().parents[2]
CATALOG = CHECKOUT / "quality-gates/dogfood.json"
SCRIPT = "tests/run_group.py"


def listed_files():
    return sorted(path.name for path in (CHECKOUT / "tests/runner").glob("test*.py"))


class RunGroupCatalogTests(unittest.TestCase):
    def test_runner_suite_runs_as_group_gates_in_task_stage(self):
        catalog = gates.read_catalog(CATALOG.read_text(encoding="utf-8"), "dogfood", gates.PROJECT)
        groups = [gate for gate in catalog.gates if SCRIPT in gate.command]
        self.assertGreater(len(groups), 1)
        self.assertEqual([gate.id for gate in groups if "task" not in gate.stages or not gate.required], [])
        self.assertEqual([gate.id for gate in catalog.gates if "tests/runner" in gate.command], [])


class RunGroupDivisionTests(unittest.TestCase):
    """Runs a copy of the script over empty test files, so the real suite is not touched."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.suite = self.root / "tests/runner"
        self.suite.mkdir(parents=True)
        shutil.copy(CHECKOUT / SCRIPT, self.root / SCRIPT)
        for name in listed_files():
            (self.suite / name).touch()

    def run_group(self, group="resume"):
        return subprocess.run([sys.executable, SCRIPT, group], cwd=self.root, capture_output=True, text=True)

    def refused(self, name, problem):
        # O marcador prova que nenhum teste rodou.
        (self.suite / "test_resume.py").write_text("raise SystemExit('rodou')\n", encoding="utf-8")
        result = self.run_group()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(f"{problem}: {name}", result.stderr)
        self.assertNotIn("rodou", result.stderr)

    def test_catalog_runs_every_group_and_each_one_accepts_the_division(self):
        catalog = gates.read_catalog(CATALOG.read_text(encoding="utf-8"), "dogfood", gates.PROJECT)
        for gate in (gate for gate in catalog.gates if SCRIPT in gate.command):
            result = self.run_group(gate.command[-1])
            self.assertEqual(result.returncode, 0, result.stderr)
        usage = self.run_group("outro").stderr
        self.assertEqual(sorted(usage.split("<")[1].split(">")[0].split("|")),
                         sorted(gate.command[-1] for gate in catalog.gates if SCRIPT in gate.command))

    def test_new_file_outside_the_groups_fails_without_running(self):
        (self.suite / "test_novo.py").touch()
        self.refused("test_novo.py", "fora dos grupos")

    def test_listed_file_that_does_not_exist_fails_without_running(self):
        (self.suite / "test_waits.py").unlink()
        self.refused("test_waits.py", "inexistente")

    def test_repeated_file_fails_without_running(self):
        script = self.root / SCRIPT
        script.write_text(script.read_text(encoding="utf-8").replace('"resume": "resume"', '"resume": "resume waits"'),
                          encoding="utf-8")
        self.refused("test_waits.py", "repetido")

    def test_unknown_group_fails(self):
        self.assertEqual(self.run_group("outro").returncode, 2)

    def test_failing_and_unimportable_tests_fail_the_group_with_their_names(self):
        (self.suite / "test_resume.py").write_text(
            "import unittest\n\n\nclass Broken(unittest.TestCase):\n    def test_broken(self):\n"
            "        self.fail()\n", encoding="utf-8")
        result = self.run_group()
        self.assertEqual(result.returncode, 1)
        self.assertIn("test_broken (test_resume.Broken", "\n".join(gates.failed_tests(result.stderr)))
        (self.suite / "test_resume.py").write_text("import inexistente\n", encoding="utf-8")
        self.assertEqual(self.run_group().returncode, 1)


if __name__ == "__main__":
    unittest.main()
