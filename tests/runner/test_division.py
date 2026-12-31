"""Plan 0.5.0 says what each new file is for and who uses it."""
import json
import unittest

from flexus_config.configuration import ConfigError
from runner.delivery import read_handoff

from delivery_case import PLAN_LISTS, PLANNER, RED_TEST


class DivisionTests(unittest.TestCase):
    """The fields of a new file in the plan 0.5.0."""

    def plan(self, **new_file):
        """A plan 0.5.0 whose only new file is the given item."""
        handoff = {"version": "0.5.0", "task": "T001", "role": PLANNER,
                   "criteria": [{"id": "C2", "criterion": "total soma a lista", "verification": RED_TEST}],
                   "steps": ["testar"],
                   "files": [{"path": "product.py", "symbols": ["total"], "reason": "soma"},
                             {"path": "novo.py", "symbols": [], "new": True, **new_file}],
                   **dict.fromkeys(PLAN_LISTS, [])}
        return read_handoff(json.dumps(handoff), PLANNER, "T001", "1-technical_planner.json")

    def test_plan_050_new_file_needs_used_by(self):
        with self.assertRaises(ConfigError) as caught:
            self.plan(responsibility="guarda a soma da lista")
        self.assertIn("used_by", str(caught.exception))
