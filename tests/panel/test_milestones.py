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
# Both shapes of table and every shape of list, with a task in two milestones and one in none.
PHASES = """# Roadmap

| Fase | Tarefas | Saída |
| :--- | :---: | --- |
| A | T001 | Base. |
| B · dogfooding | T002–T003 | Runtime. |
| B | T008, T012 e T009 | Contrato. |

Texto | solto, sem tabela.

| Fase | Marco | Tarefas | Saída |
| --- | --- | --- | --- |
| G | 1 · [Resiliência](specs/g.md) | T013 a T015, T020 e T022 | Estado. |
| H | 2 · Vazia | T090 | Nada no backlog. |
| I | 3 · Adiada | T030 | Depois. |
| J | 4 · Repetida | T001 e T013 | De novo. |
| linha | fora do formato |

| Outra | Tabela |
| --- | --- |
| T031 | não é fase |
"""


def line(name, state="DONE", text="feito."):
    return f"| {name} | {state} | — | {name} · título | {text} |\n"


class MilestoneProgressTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = repository(directory.name)
        (self.project / "docs").mkdir()
        (self.project / ".git/flexus-runs").mkdir()
        self.written(BACKLOG, ROADMAP)

    def written(self, backlog, roadmap=None):
        (self.project / "docs/TASKS.md").write_text(backlog)
        file = self.project / "docs/ROADMAP.md"
        file.unlink(missing_ok=True)
        if roadmap is not None:
            file.write_text(roadmap)
        return Source(self.project).progress()

    def test_deferred_task_leaves_the_total_of_a_partial_milestone(self):
        # Two of three counted tasks are done; the deferred one is out of the total, so 2/3 is 66, not 50 or 67.
        [milestone] = Source(self.project).progress()["milestones"]
        self.assertEqual(milestone["percent"], 66)
        self.assertEqual((milestone["counted"], milestone["deferred"]), (3, ["T004"]))

    def test_phases_and_project_count_each_task_of_the_backlog_once(self):
        done = ("T001", "T002", "T013", "T014", "T031")
        todo = ("T003", "T008", "T009", "T012", "T015", "T020", "T022")
        found = self.written("".join([*(line(name) for name in done), *(line(name, "TODO") for name in todo),
                                      line("T030", "DEFERRED")]), PHASES)
        self.assertEqual(
            {item["key"]: ([task["id"] for task in item["list"]], item["percent"]) for item in found["milestones"]},
            {"a": (["T001"], 100), "b-dogfooding": (["T002", "T003"], 50), "b": (["T008", "T009", "T012"], 0),
             "g": (["T013", "T014", "T015", "T020", "T022"], 40), "h": ([], None), "i": (["T030"], None),
             "j": (["T001", "T013"], 100)})
        self.assertEqual([item["name"] for item in found["milestones"]][:2], ["Fase A", "Fase B · dogfooding"])
        self.assertEqual(found["milestones"][3]["name"], "G · Resiliência")
        self.assertEqual([task["id"] for task in found["outside"]["list"]], ["T031"])
        self.assertEqual((found["total"]["tasks"], found["total"]["counted"], found["total"]["percent"]), (13, 12, 41))
        self.assertEqual(found["concluded"], 2)

    def test_almost_everything_done_is_not_a_hundred(self):
        found = self.written("".join([*(line(f"T{number:03d}") for number in range(1, 200)), line("T200", "TODO")]))
        self.assertEqual(found["total"]["percent"], 99)

    def test_acceptance_and_waiting_for_a_person_stay_apart_from_the_percentage(self):
        wait = "[AGUARDA_HUMANO] Autorizar."
        found = self.written(
            line("T001", "DONE + ACEITE_PENDENTE", wait) + line("T002", "TODO", wait) + line("T003", "BLOCKED", wait)
            + line("T004", "TODO + ACEITE_PENDENTE") + line("T005", "BLOCKED") + line("T006", "IN_PROGRESS", wait),
            ROADMAP.replace("T001 a T004", "T001 a T006"))
        for figures in (found["total"], found["milestones"][0]):
            self.assertEqual((figures["percent"], figures["acceptance"], figures["person"]),
                             (16, ["T001"], ["T002", "T003"]))
            self.assertEqual(figures["groups"], {"done": 1, "active": 1, "person": 2, "blocked": 1, "todo": 1})
        # A finished milestone that still waits for an acceptance stays in sight.
        self.assertFalse(self.written(line("T001", "DONE + ACEITE_PENDENTE", wait), ROADMAP)["milestones"][0]["hidden"])

    def test_the_description_is_the_first_sentence(self):
        found = self.written(line("T001", text="Muda o arquivo v1.2 e o resto. Depois outra coisa."), ROADMAP)
        self.assertEqual(found["milestones"][0]["list"][0]["summary"], "Muda o arquivo v1.2 e o resto.")

    def test_a_project_without_phases_has_only_the_total(self):
        for roadmap in (None, "# Planos\n\n| Outra | Tabela |\n| --- | --- |\n| T001 | x |\n"):
            with self.subTest(roadmap=roadmap):
                found = self.written(BACKLOG, roadmap)
                self.assertEqual((found["milestones"], found["outside"], found["total"]["percent"]), ([], None, 66))

    def test_the_next_task_says_its_milestone_and_dependencies(self):
        # T112 C6: a próxima tarefa leva a frase, o milestone e as dependências que o ícone mostra.
        self.written(line("T001") + "| T003 | TODO | T001 | C · terceira | a fazer. |\n", ROADMAP)
        source = Source(self.project)
        source.refresh()
        self.assertEqual(source.status()["next"]["about"],
                         {"summary": "a fazer.", "milestones": ["G · Resiliência"], "dependencies": ["T001"]})


if __name__ == "__main__":
    unittest.main()
