"""The Statistics screen of the panel, loaded by app.js in Node over a document of fiction."""
from __future__ import annotations

import unittest

from app_case import overview, run, status

PROJECT_MENU = [
    ("Status", "#status"), ("Ciclos", "#ciclos"), ("Tarefas", "#tarefas"), ("Assistente", "#assistente"),
    ("Estatísticas", "#estatisticas"), ("Andamento", "#andamento"), ("Workflows", "#workflows"),
    ("Configuração", "#configuracao"),
]


def menu(page: dict, name: str) -> list[tuple[str, str]]:
    return [(link["text"], link["href"]) for link in page["menus"][name]]


class ProjectMenuTest(unittest.TestCase):
    def test_the_project_menu_has_eight_sections_in_the_same_order_with_or_without_experiment(self):
        # T121 C1: o menu do projeto mostra as 8 seções, nessa ordem, com ou sem experimento.
        for experiment in (None, {"done": 1, "of": 4}):
            with self.subTest(experiment=experiment):
                page = run({"/api/overview": overview(), "/api/projects/projeto/status": status(experiment)})
                self.assertEqual(menu(page, "of-project"), PROJECT_MENU)


if __name__ == "__main__":
    unittest.main()
