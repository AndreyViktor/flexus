"""The gates of a round as a list by situation, with the chosen one drawn beside it, in Node."""
from __future__ import annotations

import unittest

from page_case import draw

STARTED = "2026-12-23T02:00:00Z"
GATES = [
    {"gate": "unit", "state": "passed", "seconds": 60.0, "started_at": STARTED,
     "usual": {"median": 60.0, "of": 3}, "tests": None},
    {"gate": "panel", "state": "running", "seconds": None, "started_at": STARTED,
     "usual": {"median": 120.0, "of": 3}, "tests": None},
]
CATALOG = {"panel": {"description": "Confere a página do painel.", "command": "python -m unittest discover -s tests/panel"}}


class GateListTest(unittest.TestCase):
    def test_the_chosen_gate_shows_its_description_beside_the_list(self):
        # T112 C2 e C4: com um gate rodando e outro aprovado, o detalhe do que roda traz a frase dele.
        [found] = draw("rounds.js", ["gateList", "k", GATES, CATALOG])
        self.assertIn("Confere a página do painel.", found["text"])

    def test_each_situation_has_its_count_and_the_passed_gates_stay_folded(self):
        # T112 C1: um grupo por situação, com a contagem; Passaram fica fechado enquanto houver gate em outra.
        [found] = draw("rounds.js", ["gateList", "k", GATES, CATALOG])
        self.assertIn("Rodando agora (1)", found["text"])
        self.assertIn("Passaram (1)", found["text"])
        self.assertNotIn("unit", found["text"])


if __name__ == "__main__":
    unittest.main()
