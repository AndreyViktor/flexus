"""A resumption accepts the delivery that the last session had already committed, without opening it again."""
import unittest

from delivery_case import DEVELOPER, FULL, PLANNER, RED_TEST, REVIEWER, TESTER, case
from test_resume import ResumeCase

ACCEPTED = "entrega em commit de {} aceita sem sessão nova"
REFUSED = "Entrega em commit recusada"


class CommittedDeliveryTests(ResumeCase):
    def setUp(self):
        super().setUp()
        self.start = self.git("rev-parse", "HEAD")

    def refuses(self, role, expected, *actions, notes=1):
        """The role opens one session, which learns why the commit was refused, and no recovery is spent."""
        self.rewind(self.start)
        session = FULL.index(role) + len(actions)
        self.interrupted((session, "after"), **{role: list(actions)})
        left = self.load()["task"]["recoveries_left"]
        result, output = self.resume(**{role: [self.repair]})
        self.assertEqual((result, self.roles()), (0, FULL[FULL.index(role):]))
        self.assertNotIn(ACCEPTED.format(role), output)
        told = self.fields(REFUSED, 0)
        self.assertEqual(len(told), notes)
        for line in told:
            self.assertRegex(line, expected)
        self.assertEqual(self.load()["task"]["recoveries_left"], left)

    def repair(self):
        """Whatever the role is, deliver what it has to."""
        role = self.sessions[-1]["role"]
        if role == DEVELOPER:
            self.write("product.py", self.read("product.py").replace("return 1", "return 0"))
        {PLANNER: self.plan, TESTER: self.red, DEVELOPER: self.implement}[role]()

    def test_a_valid_delivery_goes_straight_to_the_evidence_and_to_the_next_role(self):
        for session, role, evidence in ((1, PLANNER, (0, 1)), (2, TESTER, (1, 0)), (3, DEVELOPER, (0, 1))):
            with self.subTest(role=role):
                self.rewind(self.start)
                self.interrupted((session, "after"))
                handoff, left = self.first[-1]["handoff"], self.load()["task"]["recoveries_left"]
                self.assertIn(f"Entrega em commit válida: {handoff} segue sem sessão nova de {role}", self.preview())
                result, output = self.resume()
                self.assertEqual((result, self.roles()), (0, FULL[session:]))
                self.assertIn(f"{ACCEPTED.format(role)} · {handoff}", output)
                before = output.split("Nova sessão", 1)[0]
                self.assertEqual((before.count("RED · gate unit"), before.count("Gate unit · task")), evidence)
                task = self.load()["task"]
                self.assertEqual((task["roles"][session - 1]["handoff"], task["recoveries_left"]), (handoff, left))
                self.assertEqual(self.fields(REFUSED, 0), [])

    def test_an_invalid_delivery_opens_a_session(self):
        self.refuses(PLANNER, "criteria", lambda: self.plan(criteria=[]))
        self.refuses(DEVELOPER, "summary", lambda: self.implement(summary=None))
        self.refuses(DEVELOPER, "evidência", lambda: self.implement(evidence=["docs/evidence/ausente.md"]))

    def test_a_delivery_refused_by_the_evidence_opens_a_session(self):
        def broken():
            self.implement()
            self.replace("product.py", "sum(values)", "1")

        self.refuses(DEVELOPER, "Gate unit falhou", broken)
        self.assertEqual(len(self.fields("Testes que falharam", 0)), 1)

        def green():
            self.red()
            self.write(RED_TEST, case("Total", "self.assertEqual(product.total([1, 2]), 0)"))

        self.refuses(TESTER, "RED", green)

    def test_a_session_without_handoff_opens_another(self):
        # Also when an earlier session of the role had committed one that the Runner refused.
        def nothing():
            self.write("docs/PROGRESS.md", "sem handoff\n")

        self.refuses(DEVELOPER, "", nothing, notes=0)
        self.refuses(DEVELOPER, "", lambda: self.implement(summary=None), nothing, notes=0)

    def test_partial_work_and_a_review_open_a_session(self):
        self.interrupted((3, "after"))
        commit = self.git("rev-parse", "HEAD")
        self.forge(lambda task, _: task.update(
            snapshot={"ref": "refs/flexus/attempts/T001-1", "commit": commit, "role": DEVELOPER}))
        self.assertNotIn("Entrega em commit válida", self.preview())
        result, _ = self.resume()
        self.assertEqual((result, self.roles()), (0, [DEVELOPER, REVIEWER]))
        self.rewind(self.start)
        self.interrupted((4, "after"))
        self.assertNotIn("Entrega em commit válida", self.preview())
        result, _ = self.resume()
        self.assertEqual((result, self.roles()), (0, [REVIEWER]))

    def test_the_preview_of_a_dirty_tree_announces_the_session(self):
        # Before the resumption keeps the partial work aside.
        self.interrupted((3, "after"))
        self.write("parcial.txt", "trabalho parcial\n")
        self.assertNotIn("Entrega em commit válida", self.preview())

    def test_a_second_resumption_takes_the_same_way_after_the_gates_were_interrupted(self):
        self.interrupted((3, "after"))

        def interrupt(*_, **__):
            raise KeyboardInterrupt

        gate, self.records.gate = self.records.gate, interrupt
        with self.assertRaises(KeyboardInterrupt):
            self.resume()
        self.records.gate = gate
        self.assertEqual(self.sessions, [])
        result, output = self.resume()
        self.assertEqual((result, self.roles()), (0, [REVIEWER]))
        self.assertIn(ACCEPTED.format(DEVELOPER), output)

    def test_a_change_outside_the_role_still_stops(self):
        def outside():
            self.red()
            self.write("product.py", "alterado = True\n")

        self.interrupted((2, "after"), tester=[outside])
        with self.assertRaisesRegex(RuntimeError, "product.py"):
            self.resume()
        self.assertEqual(self.sessions, [])


if __name__ == "__main__":
    unittest.main()
