"""The runner suite runs as independent group gates in the task stage, not as one whole-directory gate."""
from pathlib import Path
import unittest

from runner import gates


CHECKOUT = Path(__file__).resolve().parents[2]
CATALOG = CHECKOUT / "quality-gates/dogfood.json"
SCRIPT = "tests/run_group.py"


class RunGroupCatalogTests(unittest.TestCase):
    def test_runner_suite_runs_as_group_gates_in_task_stage(self):
        catalog = gates.read_catalog(CATALOG.read_text(encoding="utf-8"), "dogfood", gates.PROJECT)
        groups = [gate for gate in catalog.gates if SCRIPT in gate.command]
        self.assertGreater(len(groups), 1)
        self.assertEqual([gate.id for gate in groups if "task" not in gate.stages or not gate.required], [])
        self.assertEqual([gate.id for gate in catalog.gates if "tests/runner" in gate.command], [])


if __name__ == "__main__":
    unittest.main()
