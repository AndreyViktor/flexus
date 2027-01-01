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

    def test_a_reused_gate_says_which_commit_it_comes_from(self):
        # T125 C4: alone in the list, the reused gate is the chosen one.
        reused = {"gate": "lint", "state": "reused", "reused_from": "abcdef0123456789" * 2}
        [found] = draw("rounds.js", ["gateList", "k", [reused], CATALOG])
        self.assertIn("reaproveitado de abcdef012345", " ".join(found["text"].split()))


if __name__ == "__main__":
    unittest.main()
