"""A refusal resolved inside the session lets the cycle continue, and the review is told about it."""
import unittest

from delivery_case import DEVELOPER, FULL, PLANNER, REVIEWER, SECOND, TESTER, DeliveryCase
from providers.contract import Metrics
from runner.delivery import refusals
from test_resume import ResumeCase
from test_second_review import CRITICAL_ROW


def refusal(**changes):
    return {"tool": "Bash", "by": "classifier", "action": "delete", "paths": ["a.txt"], "repeated": False, **changes}


def metrics(*items, denials=None, found=True):
    return Metrics(1.0, denials=len(items) if denials is None else denials, refusals=list(items) if found else None)


class DecisionTests(unittest.TestCase):
    def test_only_a_local_automatic_refusal_without_repetition_continues(self):
        self.assertIsNone(refusals.unresolved(Metrics(1.0)))
        self.assertIsNone(refusals.unresolved(metrics(refusal(), refusal(action="write", by="sandboxOverride"))))
        stops = [metrics(denials=1, found=False), metrics(refusal(), denials=2),
                 *(metrics(refusal(), refusal(**change)) for change in (
                     {"by": "rule"}, {"by": "hook"}, {"by": None}, {"action": "push"}, {"action": "credential"},
                     {"action": "cost"}, {"action": "network"}, {"action": "outside"}, {"action": "unknown"},
                     {"repeated": True}))]
        for case in stops:
            with self.subTest(case=case):
                self.assertIsNotNone(refusals.unresolved(case))


class FlowTests(DeliveryCase):
    def lines(self, session=-1):
        return self.fields("Recusa resolvida", session)

    def test_the_review_is_told_and_the_task_is_delivered(self):
        self.metrics = {3: metrics(refusal())}
        result, _ = self.run_task()
        self.assertEqual((result, self.roles()), (0, FULL))
        self.assertEqual(self.lines(), ["developer · sessão 3 · Bash · classifier · delete · a.txt"])
        self.assertEqual([self.lines(number) for number in range(3)], [[], [], []])

    def test_an_incomplete_delivery_after_a_refusal_waits_for_a_person(self):
        def nothing():
            self.write("docs/PROGRESS.md", "sem handoff\n")

        def invalid():
            self.hand(DEVELOPER, summary=None)

        def blocked():
            self.replace("docs/TASKS.md", "IN_PROGRESS", "BLOCKED")
            self.replace("docs/TASKS.md", "total soma a lista |", "total soma a lista [AGUARDA_HUMANO] decidir |")
            self.hand(DEVELOPER)

        self.recoveries = 2
        for action in (nothing, invalid, blocked):
            with self.subTest(action=action.__name__):
                self.metrics = {3: metrics(refusal())}
                self.assertStops("permissão recusada", [PLANNER, TESTER, DEVELOPER], developer=[action])

    def test_a_refusal_of_a_person_stops_even_with_a_complete_delivery(self):
        self.recoveries = 2
        self.metrics = {3: metrics(refusal(by="rule"))}
        self.assertStops("A recusa não é automática: rule", [PLANNER, TESTER, DEVELOPER])

    def test_a_refused_push_with_a_complete_delivery_reaches_the_review(self):
        self.metrics = {3: metrics(refusal(action="push", by="rule"))}
        result, _ = self.run_task()
        self.assertEqual((result, self.roles()), (0, FULL))

    def test_a_failed_gate_follows_the_recovery_and_the_review_is_still_told(self):
        self.recoveries = 1
        self.metrics = {3: metrics(refusal())}
        def broken():
            self.implement()
            self.replace("product.py", "sum(values)", "0")

        def fixed():
            self.replace("product.py", "return 0", "return sum(values)")
            self.hand(DEVELOPER)

        result, _ = self.run_task(developer=[broken, fixed])
        self.assertEqual((result, self.roles()), (0, [PLANNER, TESTER, DEVELOPER, DEVELOPER, REVIEWER]))
        self.assertEqual(len(self.lines()), 1)


class ResumedFlowTests(ResumeCase):
    def test_a_resumption_still_tells_the_review_and_neither_review_learns_of_the_other(self):
        self.feature_check = True
        self.backlog(CRITICAL_ROW)
        self.metrics = {3: metrics(refusal())}
        self.interrupted((4, "before"))
        self.assertEqual(self.load()["task"]["refusals"][0]["role"], DEVELOPER)
        # Sessions are counted again from one: the first review and then the second one.
        self.metrics = {1: metrics(refusal(action="write", paths=["so-da-primeira.txt"]))}
        result, _ = self.resume(reviewer=[self.approve_open])
        self.assertEqual((result, self.roles()), (0, [REVIEWER, SECOND]))
        for session in (0, 1):
            self.assertEqual(self.fields("Recusa resolvida", session),
                             ["developer · sessão 3 · Bash · classifier · delete · a.txt"])
            self.assertNotIn("so-da-primeira", self.sessions[session]["prompt"])


if __name__ == "__main__":
    unittest.main()
