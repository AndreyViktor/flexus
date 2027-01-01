"""What the panel reads of each gate of the catalog: its sentence when it has one, and its command in one line."""
from __future__ import annotations

import json
import tempfile
import unittest

from panel_case import repository

from panel.source import Source

CATALOG = {"version": "0.1.0", "gates": [
    {"id": "unit", "command": ["node", "--test"], "description": "Roda os testes de unidade."},
    {"id": "lint", "command": ["ruff", "check", "."]},
]}


class GateCatalogTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = repository(directory.name)
        (self.project / "docs").mkdir()
        (self.project / "docs/TASKS.md").write_text("| T001 | IN_PROGRESS | — | um | evidência |\n", encoding="utf-8")
        (self.project / "quality-gates").mkdir()
        (self.project / "quality-gates/dogfood.json").write_text(json.dumps(CATALOG), encoding="utf-8")

    def test_a_gate_with_a_sentence_carries_it_and_a_gate_without_one_carries_only_its_command(self):
        # T112 C2 e C4: a frase vem do catálogo; sem ela, o gate traz só o comando, em uma linha.
        source = Source(self.project)
        source.refresh()
        gates = source.status()["gates"]
        self.assertEqual((gates["unit"]["description"], gates["unit"]["command"]),
                         ("Roda os testes de unidade.", "node --test"))
        self.assertEqual((gates["lint"]["command"], gates["lint"].get("description")), ("ruff check .", None))


if __name__ == "__main__":
    unittest.main()
