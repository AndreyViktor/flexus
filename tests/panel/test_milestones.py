"""Progress of each milestone of the roadmap: the share of done tasks, without the deferred ones."""
from __future__ import annotations

import tempfile
import unittest

from panel_case import repository

from panel.source import Source

BACKLOG = (
    "| T001 | DONE | — | A · primeira | feito. |\n"
    "| T002 | DONE | — | B · segunda | feito. |\n"
    "| T003 | TODO | — | C · terceira | a fazer. |\n"
    "| T004 | DEFERRED | — | D · quarta | adiada. |\n"
)
ROADMAP = (
    "| Fase | Marco | Tarefas | Saída |\n"
    "| --- | --- | --- | --- |\n"
    "| G | 1 · Resiliência | T001 a T004 | Estado persistente. |\n"
)


class MilestoneProgressTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = repository(directory.name)
        (self.project / "docs").mkdir()
        (self.project / "docs/TASKS.md").write_text(BACKLOG)
        (self.project / "docs/ROADMAP.md").write_text(ROADMAP)
        (self.project / ".git/flexus-runs").mkdir()

    def test_deferred_task_leaves_the_total_of_a_partial_milestone(self):
        # Two of three counted tasks are done; the deferred one is out of the total, so 2/3 is 66, not 50 or 67.
        [milestone] = Source(self.project).progress()["milestones"]
        self.assertEqual(milestone["percent"], 66)


if __name__ == "__main__":
    unittest.main()
