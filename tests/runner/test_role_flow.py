"""Rehearse the order of the role sessions, the RED, the corrections and the conclusion."""
import unittest

from runner.delivery.delivery import MAX_CORRECTIONS

from delivery_case import (BACKLOG, RED_TEST, OLD_TEST, CAUSE, PLANNER, TESTER, DEVELOPER, REVIEWER, FULL, ROLES, case,
                           finding, DeliveryCase)


class RoleFlowTests(DeliveryCase):
    """Order of the sessions, RED, GREEN, directed correction, exception and conclusion."""

    def test_plan_red_green_and_review_run_in_separate_sessions(self):
        result, output = self.run_task()
        self.assertEqual((result, self.roles()), (0, FULL))
        self.assertEqual([session["model"] for session in self.sessions], [f"model-{role}" for role in ROLES])
        self.assertIn("RED confirmado", output)
        self.assertIn("T001: DONE", output)
        developer, reviewer = self.sessions[2:]
        self.assertIn(CAUSE, developer["prompt"])
        self.assertIn("docs/handoffs/T001/2-tester.json", developer["prompt"])
        self.assertIn("docs/handoffs/T001/3-developer.json", reviewer["prompt"])
        self.assertIn(self.sessions[0]["before"], reviewer["prompt"])
        self.assertEqual(self.git("ls-files", "docs/handoffs").splitlines(), [
            f"docs/handoffs/T001/{number}-{role}.json" for number, role in enumerate(FULL, 1)])

    def test_red_must_fail_for_the_declared_cause(self):
        def passing():
            self.red()
            self.write(RED_TEST, case("Total", "self.assertEqual(product.total([]), 0)"))

        def broken():
            self.red()
            self.write(RED_TEST, "import missing_module\n")

        for tester, message in (
            (passing, "passou"),
            (broken, "causa esperada.*AssertionError"),
            (lambda: self.red(red={"gate": "unit", "test": "test_other", "cause": CAUSE}), "causa esperada.*test_other"),
            *((lambda gate=gate: self.red(red={"gate": gate, "test": "test_total", "cause": CAUSE}), f"{gate} não atende")
              for gate in ("unknown", "hint", "diff-check")),
        ):
            with self.subTest(message=message):
                self.assertStops(message, FULL[:2], tester=[tester])

    def test_missing_green_or_regression_stops_before_review(self):
        def unfinished():
            self.implement()
            self.write("product.py", self.read("product.py").replace("sum(values)", "0"))

        def regression():
            self.implement()
            self.replace("product.py", "'flexus'", "'outro'")

        for developer in (unfinished, regression):
            with self.subTest(developer=developer.__name__):
                self.assertStops("Gate unit falhou", FULL[:3], developer=[developer])

    def test_directed_correction_answers_findings_and_is_reviewed_again(self):
        def correct():
            self.replace("product.py", "sum(values)", "sum(values or ())")
            self.hand(DEVELOPER, resolutions=[{"finding": "R1", "action": "trata vazio"}])

        result, output = self.run_task(reviewer=[lambda: self.request_changes("R1")],
                                       developer=[self.implement, correct])
        self.assertEqual((result, self.roles()), (0, FULL + [DEVELOPER, REVIEWER]))
        self.assertIn("Correção dirigida: docs/handoffs/T001/4-reviewer.json", self.sessions[4]["prompt"])
        self.assertEqual(output.count("PASS           unit"), 3)

    def test_correction_must_answer_every_finding_and_keep_gates(self):
        def ignore():
            self.replace("product.py", "sum(values)", "sum(values or ())")
            self.hand(DEVELOPER, resolutions=[{"finding": "R1", "action": "trata vazio"}])

        def regress():
            self.replace("product.py", "sum(values)", "1")
            self.hand(DEVELOPER, resolutions=[{"finding": "R1", "action": "trata vazio"}])

        self.assertStops("R2", FULL + [DEVELOPER], reviewer=[lambda: self.request_changes("R1", "R2")],
                         developer=[self.implement, ignore])
        self.assertStops("Gate unit falhou", FULL + [DEVELOPER], reviewer=[lambda: self.request_changes("R1")],
                         developer=[self.implement, regress])

    def test_unapproved_review_stops_after_the_correction_limit(self):
        def correct():
            self.write("product.py", self.read("product.py") + "# ajuste\n")
            self.hand(DEVELOPER, resolutions=[{"finding": "R1", "action": "ajuste"}])

        self.assertStops("não aprovada", FULL + [DEVELOPER, REVIEWER] * MAX_CORRECTIONS,
                         reviewer=[lambda: self.request_changes("R1")] * (MAX_CORRECTIONS + 1),
                         developer=[self.implement] + [correct] * MAX_CORRECTIONS)

    def test_justified_exception_skips_red_and_needs_a_verdict(self):
        planner = [lambda: self.plan(exception="mudança sem comportamento testável")]
        roles = [PLANNER, DEVELOPER, REVIEWER]
        self.assertStops("exceção", roles, **{PLANNER: list(planner)})
        self.assertStops("3-reviewer.json", roles, **{PLANNER: list(planner), REVIEWER: [
            lambda: self.review(exception={"approved": False, "reason": "há comportamento"})]})
        self.assertStops("1-technical_planner.json", [PLANNER], **{PLANNER: [lambda: self.plan(exception="")]})
        self.sessions.clear()
        result, _ = self.run_task(**{PLANNER: planner, REVIEWER: [
            lambda: self.review(exception={"approved": True, "reason": "procede"})]})
        self.assertEqual((result, self.roles()), (0, roles))
        self.assertIn("mudança sem comportamento testável", self.sessions[-1]["prompt"])

    def test_trivial_task_keeps_gates_and_review_only(self):
        self.backlog("T001 | TODO | — | corrigir texto | [TRIVIAL] só texto. total soma a lista")
        accepted = {"approved": True, "reason": "procede"}
        self.assertStops("exceção", [DEVELOPER, REVIEWER])
        self.sessions.clear()
        result, output = self.run_task(reviewer=[lambda: self.review(exception=accepted)])
        self.assertEqual((result, self.roles()), (0, [DEVELOPER, REVIEWER]))
        self.assertIn("PASS           unit", output)

    def test_session_cannot_mark_a_task_as_trivial(self):
        self.backlog("T001 | TODO | — | somar | total soma a lista", "T002 | TODO | T001 | outra | aceite")

        def simplify():
            self.implement()
            self.replace(BACKLOG, "outra | aceite", "outra | [TRIVIAL] simples")

        self.assertStops("T002.*TRIVIAL", FULL, developer=[simplify])

    def test_only_an_approving_reviewer_concludes_the_task(self):
        def early():
            self.implement()
            self.state("DONE")

        def contradictory():
            self.request_changes("R1")
            self.state("DONE")

        def unmarked():
            self.review()
            self.state("IN_PROGRESS")

        def failed():
            self.hand(DEVELOPER)
            self.state("BLOCKED")

        self.assertStops("'DONE'", FULL[:3], developer=[early])
        self.assertStops("'BLOCKED'", FULL[:3], developer=[failed])
        for reviewer, message in ((contradictory, "'DONE'"), (unmarked, "'IN_PROGRESS'")):
            self.assertStops(message, FULL, reviewer=[reviewer])

    def test_invalid_handoffs_stop_the_flow(self):
        def missing():
            self.state("IN_PROGRESS")

        def malformed():
            self.plan()
            self.write(self.sessions[-1]["handoff"], '{"version": "0.1.0", "version": "0.1.0"}')

        for planner in (missing, malformed, lambda: self.plan(task="T002"), lambda: self.plan(role=TESTER),
                        lambda: self.plan(criteria=[]), lambda: self.plan(extra=1), lambda: self.plan(version="9")):
            self.assertStops("1-technical_planner.json", [PLANNER], **{PLANNER: [planner]})
        for evidence in (["docs/evidence/ausente.md"], ["../fora.md"], []):
            self.assertStops("3-developer.json", FULL[:3], developer=[lambda: self.implement(evidence=evidence)])
        for reviewer in (lambda: self.review(verdict="changes_requested"),
                         lambda: self.review(findings=[finding("R1")])):
            self.assertStops("4-reviewer.json", FULL, reviewer=[reviewer])

    def test_handoff_of_an_earlier_attempt_is_not_reused(self):
        stale = "docs/handoffs/T001/1-technical_planner.json"
        self.sessions.append({"handoff": stale})
        self.hand(PLANNER)
        self.commit("docs: tentativa anterior")
        self.assertStops(f"não gravou {stale}", [PLANNER], **{PLANNER: [lambda: self.state("IN_PROGRESS")]})

    def test_human_wait_ends_the_flow_without_later_sessions(self):
        def wait(*_):
            self.state("BLOCKED")
            self.replace(BACKLOG, "total soma a lista", "[AGUARDA_HUMANO] autorizar captura")

        def wait_with_weaker_test():
            wait()
            self.write(OLD_TEST, case("Name", "pass"))

        self.assertStops("revisão.*" + OLD_TEST, FULL[:3], developer=[
            lambda: (wait_with_weaker_test(), (self.root / RED_TEST).unlink())])
        self.sessions.clear()
        result, output = self.run_task(**{PLANNER: [wait]})
        self.assertEqual((result, self.roles()), (2, [PLANNER]))
        self.assertIn("aguardam ação humana: T001", output)


if __name__ == "__main__":
    unittest.main()
