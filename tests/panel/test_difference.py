"""The tasks of the comparison: one point for each finished task, read through the panel."""
from __future__ import annotations

import unittest

import test_comparison
from test_source import Case

from panel.__main__ import Panel


class TasksTest(Case):
    def test_endpoint_gives_one_entry_for_each_finished_task(self):
        self.backlog.write_text(test_comparison.DONE)
        cycles = test_comparison.ComparisonTest.developer
        cycles(self, "20261221T000000-1", "T001", "claude-opus-5-5", "high")
        cycles(self, "20261221T010000-1", "T002", "claude-sonnet-5-5", "low")
        found = Panel([self.project]).get("/api/projects/projeto/comparison/tasks")
        self.assertIsNotNone(found)
        self.assertEqual(sorted(item["id"] for item in found["tasks"]), ["T001", "T002"])


if __name__ == "__main__":
    unittest.main()
