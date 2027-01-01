"""The Statistics screen of the panel, loaded by app.js in Node over a document of fiction."""
from __future__ import annotations

import unittest

from app_case import overview, run, status
from panel_case import CYCLE
from test_source import Case

from panel import machine
from panel.source import Source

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


API = "/api/projects/projeto"
TABS = [("Modelos", "#estatisticas/modelos"), ("Tarefas", "#estatisticas/tarefas"),
        ("Custos", "#estatisticas/custos"), ("Desempenho", "#estatisticas/desempenho"),
        ("Qualidade", "#estatisticas/qualidade")]
READINGS = {"modelos": "comparison", "tarefas": "comparison/tasks", "custos": "costs",
            "desempenho": "performance", "qualidade": "quality"}


class StatisticsTest(Case):
    """Each tab draws what Source gives for a project with one delivery and one execution of the experiment."""

    def setUp(self):
        super().setUp()
        self.cycle(CYCLE, "implementation")
        self.cycle("20261224T000000-1", "experiment")
        self.answers = self.read()

    def read(self):
        """The answers of the API for every tab and condition, as Source gives them."""
        source = Source(self.project)
        source.refresh()
        found = {}
        for condition, query in (("all", ""), ("with", "?package=with"), ("without", "?package=without")):
            for view in READINGS.values():
                found[f"{view}{query}"] = source.statistics(view, condition)
            found[f"comparison/tasks/T080/T093{query}"] = source.statistics("comparison/tasks", condition,
                                                                           ["T080", "T093"])
        state = source.status()
        found["status"] = {**state, "machine": machine.machine([("projeto", "projeto", state)], "projeto")}
        return {"/api/overview": overview(), **{f"{API}/{name}": value for name, value in found.items()}}

    def open(self, address="#estatisticas", **options):
        page = run(self.answers, address=address, **options)
        self.assertEqual([step["error"] for step in page["steps"]], [""] * len(page["steps"]))
        return page

    def test_each_tab_has_the_menu_and_reads_only_its_data(self):
        # T121 C2: um só nível de abas, com a aberta marcada e os mesmos links depois de trocar.
        visits = tuple(f"#estatisticas/{name}" for name in READINGS)
        steps = self.open("#status", visits=visits)["steps"]
        self.assertTrue(steps[0]["tabsHidden"])
        for name, step in zip(READINGS, steps[1:]):
            with self.subTest(tab=name):
                self.assertEqual([(link["text"], link["href"]) for link in step["tabs"]], TABS)
                self.assertEqual((step["tabsHidden"], step["current"], step["title"]),
                                 (False, [f"#estatisticas/{name}"], "Estatísticas"))
                self.assertIn(f"{API}/{READINGS[name]}", step["requests"])
                self.assertNotIn("O que comparar", step["navs"])
        self.assertEqual([step["kept"] for step in steps[2:]], [True] * 4)

    def test_opens_in_the_last_tab_used_in_this_browser(self):
        # T121 C3.
        stored = self.open("#estatisticas/custos")["storage"]
        self.assertEqual(self.open(storage=stored)["hash"], "#estatisticas/custos")
        for options in ({}, {"storage": {"flexus-aba": "sumiu"}}, {"storage_fails": True}):
            with self.subTest(options=options):
                page = self.open(**options)
                self.assertEqual((page["hash"], page["current"]),
                                 ("#estatisticas/modelos", ["#estatisticas/modelos"]))

    def test_old_addresses_open_the_matching_tab(self):
        # T121 C4: o par, a medida, a etapa aberta e a escolha continuam.
        pair = "T080/T093/custo/T080/developer"
        for old, new, reading in (
                ("#comparar", "modelos", "comparison"),
                ("#comparar/modelos/developer", "modelos/developer", "comparison"),
                ("#comparar/tarefas", "tarefas", "comparison/tasks"),
                (f"#comparar/tarefas/{pair}", f"tarefas/{pair}", "comparison/tasks/T080/T093"),
                ("#custos", "custos", "costs"), ("#custos/tudo", "custos/tudo", "costs"),
                ("#desempenho", "desempenho", "performance"), ("#qualidade", "qualidade", "quality")):
            with self.subTest(old=old):
                page = self.open(old)
                self.assertEqual((page["hash"], page["current"]),
                                 (f"#estatisticas/{new}", [f"#estatisticas/{new.split('/')[0]}"]))
                self.assertIn(f"{API}/{reading}", page["requests"])

    def test_experiment_screen_and_its_shortcut_are_gone(self):
        # T121 C5.
        self.assertEqual(self.open("#experimento")["hash"], "#estatisticas/modelos")
        self.answers[f"{API}/status"]["experiment"] = {"done": 1, "of": 4}
        page = self.open("#status")
        self.assertIn("tarefa", page["text"])
        self.assertNotIn("experimento em", page["text"])
        self.assertNotIn("#experimento", page["links"])
        self.assertNotIn("#experimento", self.open("#custos/experimento")["links"])

    def compared(self, without, with_, change):
        """Gives the two groups of the answers of costs and performance, each as (median, quantity)."""
        side = lambda median, of: {name: {"median": median, "of": of} for name in ("cost", "seconds")}
        found = {"with": side(*with_), "without": side(*without), "minimum": 5,
                 "change": {"cost": change, "seconds": change}}
        for view in ("costs", "performance"):
            self.answers[f"{API}/{view}"]["package"]["compared"] = found

    def test_the_filter_is_in_every_tab_and_stays_between_them(self):
        # T123 C3.
        for name, reading in READINGS.items():
            with self.subTest(tab=name):
                steps = self.open(f"#estatisticas/{name}",
                                  visits=("pacote:with", "pacote:without", "pacote:all"))["steps"]
                for step, query in zip(steps[1:], ("?package=with", "?package=without", "")):
                    self.assertIn(f"{API}/{reading}{query}", step["requests"])
        tabs = tuple(f"#estatisticas/{name}" for name in READINGS)
        steps = self.open("#estatisticas/modelos", visits=("pacote:with", *tabs))["steps"]
        for reading, step in zip(READINGS.values(), steps[2:]):
            with self.subTest(reading=reading):
                self.assertIn(f"{API}/{reading}?package=with", step["requests"])

    def test_costs_and_performance_compare_the_two_groups(self):
        # T123 C4, C5 and C7.
        note = "As tarefas dos dois grupos são diferentes, e o modelo e a versão também mudaram no período."
        for without, with_, change, small in (((2.0, 5), (1.0, 5), -0.5, False), ((2.0, 5), (1.0, 4), None, True),
                                             ((2.0, 5), (None, 0), None, True)):
            self.compared(without, with_, change)
            for name in READINGS:
                with self.subTest(tab=name, with_=with_):
                    text = " ".join(self.open(f"#estatisticas/{name}")["text"].split())
                    if name not in ("custos", "desempenho"):
                        self.assertNotIn(note, text)
                        continue
                    for expected in (note, "Com pacote", "Sem pacote", "mediana de 5 concluídas",
                                     f"mediana de {with_[1]} concluída"):
                        self.assertIn(expected, text)
                    self.assertEqual(("amostra pequena, menos de 5" in text, "50% a menos" in text),
                                     (small, not small))

    def test_unknown_tasks_are_counted_and_named(self):
        # T123 C2 and C6.
        self.cycle("20261225T000000-1", "implementation", task="T002", builder=None)
        self.cycle("20261226T000000-1", "implementation", task="T003", builder=True)
        self.cycle("20261227T000000-1", "implementation", task="T003", builder=False)
        self.answers = self.read()
        text = " ".join(self.open("#estatisticas/qualidade")["text"].split())
        self.assertIn("1 tarefa não informada, só em Todas: T002.", text)
        self.assertIn("1 tarefa que mudou de condição no meio, só em Todas: T003.", text)

    def test_a_filter_shows_the_deliveries_in_place_of_the_experiment(self):
        page = self.open("#estatisticas/custos/experimento", visits=("pacote:without",))
        self.assertIn("Sessões contadas", page["steps"][0]["navs"])
        self.assertNotIn("Sessões contadas", page["navs"])
        self.assertIn("Custo de cada entrega com e sem o pacote", page["text"])


if __name__ == "__main__":
    unittest.main()
