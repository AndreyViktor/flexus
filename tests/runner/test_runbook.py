"""A validação do roteiro aponta, com o número do passo e o motivo, o que impede a autorização."""
import importlib
import json
import unittest

from runner.cycle.backlog import parse_tasks
from runner.machine import runbook
from test_runtime_files import RepositoryCase

BACKLOG = ("| T001 | TODO | — | a | e |\n| T002 | TODO | T001 | b | e |\n| T003 | DONE | — | c | e |\n"
           "| T004 | DONE +ACEITE_PENDENTE | — | d [AGUARDA_HUMANO] aceitar | e |\n| T005 | TODO | T004 | e | e |\n")


def plan_module():
    try:
        return importlib.import_module("runner.machine.runbook_plan")
    except ImportError as error:
        raise AssertionError(f"runbook_plan ainda não existe: {error}") from None


class PromoteFirstTests(unittest.TestCase):
    def test_promotion_before_any_cycle_is_refused_with_step_and_reason(self):
        plan = plan_module()
        problems = plan.problems(plan.parse_steps(["promote"]), {})
        self.assertEqual(len(problems), 1)
        number, reason = problems[0]
        self.assertEqual(number, 1)
        self.assertIn("ciclo", reason)


class ProblemTests(unittest.TestCase):
    def problems(self, *tokens, **options):
        plan = plan_module()
        return plan.problems(plan.parse_steps(list(tokens)), parse_tasks(BACKLOG), **options)

    def test_each_refusal_names_the_step_and_the_reason(self):
        for tokens, number, reason in (
                (("cycle:",), 1, "sem tarefa"), (("cycle:T001,T001",), 1, "duplicadas"),
                (("cycle:T001", "cycle:T001"), 2, "passo 1"), (("cycle:T003",), 1, "DONE"),
                (("cycle:T999",), 1, "desconhecida"), (("cycle:T002",), 1, "dependências"),
                (("cycle:T002", "cycle:T001"), 1, "dependências"), (("cycle:T005",), 1, "dependências"),
                (("wait", "promote"), 2, "ciclo"), (("cycle:T001", "promote", "promote"), 3, "ciclo")):
            with self.subTest(tokens=tokens):
                found = self.problems(*tokens)
                self.assertEqual(found[0][0], number, found)
                self.assertIn(reason, found[0][1])

    def test_an_earlier_cycle_of_the_runbook_satisfies_a_dependency(self):
        self.assertEqual(self.problems("cycle:T001", "promote", "cycle:T002", "wait", "promote"), [])

    def test_a_consumer_cannot_promote(self):
        self.assertEqual([number for number, _ in self.problems("cycle:T001", "promote", consumer=True)], [2])

    def test_steps_already_started_are_not_judged_again(self):
        self.assertEqual(self.problems("cycle:T003", "cycle:T001", started=1), [])

    def test_text_outside_the_three_forms_is_refused_with_its_step(self):
        for token in ("deploy", "promote:T001", "cycle:abc"):
            with self.subTest(token=token), self.assertRaisesRegex(RuntimeError, "Passo 2"):
                plan_module().parse_steps(["wait", token])


class AuthorizationTests(RepositoryCase):
    def setUp(self):
        super().setUp()
        self.book = runbook.Runbook(self.root / ".git")

    def draft(self, *tokens):
        self.book.set_draft("codex", plan_module().parse_steps(list(tokens)))

    def authorize(self):
        return self.book.authorize(lambda steps, started: [])

    def tasks(self):
        return [step["tasks"] for step in self.book.authorized()["steps"]]

    def test_reading_writes_nothing_and_only_an_authorization_changes_what_runs(self):
        self.assertEqual(self.book.load(), {"draft": None, "authorized": None})
        self.assertFalse(self.book.directory.exists())
        self.draft("cycle:T001")
        self.authorize()
        self.draft("cycle:T002")
        self.assertEqual(self.tasks(), [["T001"]])
        self.authorize()
        self.assertEqual(self.tasks(), [["T002"]])

    def test_a_refused_authorization_records_nothing(self):
        self.draft("cycle:T001")
        with self.assertRaisesRegex(runbook.RunbookError, "Passo 1"):
            self.book.authorize(lambda steps, started: ["Passo 1: não."])
        self.assertIsNone(self.book.authorized())

    def test_a_started_step_stays_and_another_list_needs_close(self):
        self.draft("cycle:T001", "cycle:T002")
        self.authorize()
        with self.book.change() as document:
            document["authorized"]["steps"][0]["state"] = "running"
        self.draft("cycle:T002")
        with self.assertRaisesRegex(runbook.RunbookError, "close"):
            self.authorize()
        self.draft("cycle:T001", "cycle:T003")
        self.authorize()
        self.assertEqual(self.tasks(), [["T001"], ["T003"]])
        self.assertEqual(self.book.authorized()["steps"][0]["state"], "running")
        self.book.close()
        self.draft("cycle:T002")
        self.authorize()
        self.assertEqual(self.tasks(), [["T002"]])

    def test_the_record_accepts_no_unknown_field_nor_free_text(self):
        self.draft("cycle:T001")
        self.authorize()
        valid = self.book.path.read_text()
        for change in (lambda d: d.update(prompt="x"), lambda d: d["authorized"].update(reason="o agente disse"),
                       lambda d: d["authorized"]["steps"][0].update(note="x"), lambda d: d.update(version="9")):
            document = json.loads(valid)
            change(document)
            self.book.path.write_text(json.dumps(document))
            with self.subTest(document=document), self.assertRaisesRegex(runbook.RunbookError, "preservado"):
                self.book.load()
            self.assertEqual(json.loads(self.book.path.read_text()), document)

    def test_a_link_in_place_of_the_record_is_refused(self):
        self.book.directory.mkdir()
        self.book.path.symlink_to(self.root / "fora.json")
        with self.assertRaisesRegex(runbook.RunbookError, "preservado"):
            self.book.load()


if __name__ == "__main__":
    unittest.main()
