"""Executions in worktrees, shown one card each in the status of the panel."""
from __future__ import annotations

import tempfile
import unittest
from unittest import mock

from panel_case import at, repository

from panel.source import Source
from runner import executions, state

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
            with mock.patch.object(state, "now", lambda: at(10)):
                status = source.status()
        self.assertEqual(len(status.get("executions") or []), 2)


if __name__ == "__main__":
    unittest.main()
