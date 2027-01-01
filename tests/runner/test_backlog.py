"""Check the two-axis backlog contract and its compatibility with the phase A parser."""
from pathlib import Path
import runpy
import unittest

from runner.cycle.backlog import ACCEPTED, PENDING, effective, parse_tasks

LEGACY = runpy.run_path(str(Path(__file__).resolve().parents[2] / "scripts/run-codex-tasks.py"))
LEGACY_BACKLOG = """# Backlog
| ID | Estado | Depende de | Entrega | Critério |
| --- | --- | --- | --- | --- |
| T001 | DONE | — | first | [CONTINUA:T050] residual |
| T002 | TODO | T050, T001 | second | evidence |
|T003|BLOCKED|T001 e T002 (parcial)| third | [AGUARDA_HUMANO] conectar fones |
| T004 | BLOCKED | T001 | fourth | [AGUARDA_HUMANO] |
| T005 | DONE parcial | T001 | estado desconhecido | evidence |
| T006 | IN_PROGRESS | T999 | sixth | evidence |
| T050 | TODO | T001 | human tests | [AGUARDA_HUMANO] fones |
| T051 | DEFERRED | T005 | future | DONE + ACEITO citado no texto |
"""
FIELDS = ("id", "state", "dependencies", "human_wait", "continuation")
PENDING_T001 = "| T001 | DONE + ACEITE_PENDENTE | — | first | [AGUARDA_HUMANO] ouvir com fones |\n"


def fields(tasks):
    return [tuple(getattr(task, name) for name in FIELDS) for task in tasks]


def ready(markdown):
    task = LEGACY["eligible_task"](effective(parse_tasks(markdown)))
    return task.id if task else None


class BacklogTests(unittest.TestCase):
    def test_legacy_backlog_keeps_fields_and_dependencies(self):
        legacy = LEGACY["parse_tasks"](LEGACY_BACKLOG)
        self.assertEqual([task.id for task in legacy], ["T001", "T002", "T003", "T004", "T006", "T050", "T051"])
        tasks = parse_tasks(LEGACY_BACKLOG)
        self.assertEqual(fields(tasks), fields(legacy))
        self.assertEqual(fields(effective(tasks)), fields(legacy))

    def test_dependency_kind_decides_what_pending_acceptance_releases(self):
        for dependency, released in (("T001:tecnica", "T002"), ("T001", None), ("T001:aceite", None),
                                     ("T001, T001:tecnica", None)):
            with self.subTest(dependency=dependency):
                self.assertEqual(ready(PENDING_T001 + f"| T002 | TODO | {dependency} | second | evidence |\n"), released)

    def test_recorded_acceptance_releases_every_kind(self):
        accepted = "| T001 | DONE + ACEITO | — | first | [Aceite](evidence/T001.md) |\n"
        for dependency in ("T001:tecnica", "T001", "T001:aceite"):
            with self.subTest(dependency=dependency):
                self.assertEqual(ready(accepted + f"| T002 | TODO | {dependency} | second | evidence |\n"), "T002")

    def test_technical_dependency_requires_technical_completion(self):
        # Permission and security waits keep the technical state open, whatever the acceptance says.
        for state in ("BLOCKED", "BLOCKED + ACEITE_PENDENTE", "DEFERRED", "DEFERRED + ACEITE_PENDENTE"):
            with self.subTest(state=state):
                self.assertIsNone(ready(f"| T001 | {state} | — | first | [AGUARDA_HUMANO] autorizar captura |\n"
                                        "| T002 | TODO | T001:tecnica | second | evidence |\n"))

    def test_phase_a_parser_keeps_dependents_of_the_new_axis_blocked(self):
        for row in (PENDING_T001, "| T001 | DONE + ACEITO | — | first | [Aceite](evidence/T001.md) |\n"):
            for dependency in ("T001", "T001:tecnica", "T001:aceite"):
                with self.subTest(row=row, dependency=dependency):
                    tasks = LEGACY["parse_tasks"](row + f"| T002 | TODO | {dependency} | second | evidence |\n")
                    self.assertIsNone(LEGACY["eligible_task"](tasks))

    def test_axes_are_exposed(self):
        tasks = parse_tasks("| T001 | TODO + ACEITE_PENDENTE | — | first | evidence |\n"
                            "|T002|DONE+ACEITO|—| second | [Aceite](evidence/T002.md#ensaio) |\n"
                            "| T003 | DONE | — | third | evidence |\n")
        self.assertEqual([(task.state, task.acceptance) for task in tasks],
                         [("TODO", PENDING), ("DONE", ACCEPTED), ("DONE", None)])
        self.assertEqual(tasks[1].record, "evidence/T002.md")

    def test_invalid_contract_is_refused_with_the_task(self):
        dependent = "| T002 | TODO | {} | second | evidence |\n"
        for markdown, message in (
            ("| T001 | DONE + ACEITE | — | first | evidence |\n", "T001.*ACEITE_PENDENTE"),
            ("| T001 | DONE + | — | first | evidence |\n", "T001.*ACEITE_PENDENTE"),
            ("| T001 | DONE + ACEITE_PENDENTE | — | first | evidence |\n", "T001.*AGUARDA_HUMANO"),
            ("| T001 | TODO + ACEITO | — | first | [Aceite](evidence/T001.md) |\n", "T001.*DONE"),
            ("| T001 | DONE + ACEITO | — | first | evidence |\n", "T001.*evidência"),
            (PENDING_T001 + dependent.format("T001:técnica"), "T002.*T001:técnica"),
            ("| T001 | DONE | — | first | evidence |\n" + dependent.format("T001:aceite"), "T002.*T001.*aceite"),
            ("| T001 | TODO | — | first | [TRIVIAL] |\n", "T001.*motivo"),
            (PENDING_T001 + "| T001 | DONE | — | again | evidence |\n", "T001.*duplicad"),
        ):
            with self.subTest(markdown=markdown):
                with self.assertRaisesRegex(RuntimeError, message):
                    parse_tasks(markdown)

    def test_separation_marker_is_read_with_its_reason(self):
        task, other = parse_tasks("| T001 | TODO | — | a | [SEPARAR:T002] mesma tela. resto |\n"
                                  "| T002 | TODO | — | b | evidence |\n")
        self.assertEqual((task.separations, other.separations), ((("T002", "mesma tela"),), ()))

    def test_malformed_separation_markers_are_refused(self):
        other = "| T002 | TODO | — | b | evidence |\n"
        for marker, message in (("[SEPARAR] motivo", "inválido"), ("[SEPARAR:2] motivo", "inválido"),
                                ("[SEPARAR:T002]", "motivo"), ("[SEPARAR:T001] motivo", "ela mesma"),
                                ("[SEPARAR:T002] um. [SEPARAR:T002] dois", "repete"),
                                ("[SEPARAR:T009] motivo", "não existe")):
            with self.subTest(marker=marker), self.assertRaisesRegex(RuntimeError, message):
                parse_tasks(f"| T001 | TODO | — | a | {marker} |\n{other}")


if __name__ == "__main__":
    unittest.main()
