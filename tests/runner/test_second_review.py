"""Second review of the critical profile: its session and agent, the conclusion by both approvals, one correction for both
reviews, the feature gates before the reviews, the additional verification of the report and the resumption after the
first approval. Real Git and gates, simulated sessions, as in the other flow tests.

The new names are imported inside each test, so a missing name fails only the tests that need it.
"""
import unittest
from unittest.mock import patch

from flexus_config.configuration import ConfigError, resolve_config
from providers import HARNESSES, Agent, resolve_agents
from delivery_case import BACKLOG, DEVELOPER, FULL, REVIEWER, SECOND, finding
from test_findings import FINDINGS, line, table
from test_report import inputs, record
from test_resume import ResumeCase

CRITICAL_ROW = "T001 | TODO | — | somar valores | [FLUXO:critical] risco em cálculo. total soma a lista"
FIRST = "docs/handoffs/T001/4-reviewer.json"
SECOND_FILE = "docs/handoffs/T001/5-second_reviewer.json"
FEATURE_FAILS = {"id": "feature-gate", "python": ["-c", "raise SystemExit(1)"], "stages": ["feature"]}


class SecondReviewTests(ResumeCase):
    def setUp(self):
        super().setUp()
        self.feature_check = True

    def critical(self):
        self.backlog(CRITICAL_ROW)

    def same_agent_as_reviewer(self):
        return Agent(HARNESSES["claude-code"], "model-reviewer")

    def correct_both(self):
        """One correction that answers the findings of both reviews, qualified by their handoffs."""
        self.replace("product.py", "sum(values)", "sum(values or ())")
        self.hand(DEVELOPER, resolutions=[{"finding": f"{FIRST}#R1", "action": "trata vazio"},
                                          {"finding": f"{SECOND_FILE}#R2", "action": "trata vazio"}])

    def test_critical_task_runs_the_second_reviewer_after_the_first_approval(self):
        # C1: the second reviewer is the last session of the round and concludes it with its own agent.
        self.critical()
        result, _ = self.run_task(reviewer=[self.approve_open], second_reviewer=[self.review])
        self.assertEqual((result, self.roles()), (0, FULL + [SECOND]))
        self.assertEqual(self.sessions[-1]["model"], "model-second_reviewer")
        self.assertIn("| T001 | DONE |", self.read(BACKLOG))

    def test_second_review_prompt_does_not_carry_the_first_review(self):
        # C1: the prompt of the second reviewer has neither the handoff nor the acceptance line of the first review.
        self.critical()
        self.run_task(reviewer=[self.approve_open], second_reviewer=[self.review])
        self.assertEqual(self.roles(), FULL + [SECOND])
        prompt = self.sessions[4]["prompt"]
        self.assertNotIn(FIRST, prompt)
        self.assertNotIn("Etapa aceita: reviewer", prompt)

    def test_same_agent_for_both_reviews_is_refused_before_the_first_session(self):
        # C1: second reviewer and reviewer with the same provider and model stop the task before its first session.
        self.critical()
        with self.assertRaisesRegex(ConfigError, r"workflows\.critical"):
            self.run_task(agents={SECOND: self.same_agent_as_reviewer()})
        self.assertEqual(self.sessions, [])

    def test_declared_reviewer_model_equal_to_the_second_pattern_is_refused_before_any_session(self):
        # The second review without a model runs the pattern of the harness, which the declared reviewer already uses.
        (self.root / "flexus.yaml").write_text("agents:\n  reviewer: {model: reasoning}\n")
        with self.assertRaisesRegex(ConfigError, r"workflows\.critical"):
            resolved = resolve_agents(resolve_config(self.root), "claude-code", "critical")
            self.critical()
            self.run_task(agents={role: resolved[role] for role in (REVIEWER, SECOND)})
        self.assertEqual(self.sessions, [])

    def test_standard_task_with_the_same_agent_for_both_reviews_is_not_refused(self):
        # C1 guard: the refusal depends on the profile; the standard row of the fixture runs as before.
        self.feature_check = False
        result, _ = self.run_task(agents={SECOND: self.same_agent_as_reviewer()})
        self.assertEqual((result, self.roles()), (0, FULL))

    def test_findings_of_both_reviews_return_in_one_correction(self):
        # C2: changes requested by each review in the same round open one developer correction, then one new round.
        self.critical()
        result, _ = self.run_task(
            reviewer=[lambda: self.request_changes("R1"), self.approve_open],
            second_reviewer=[lambda: self.request_changes("R2"), self.review],
            developer=[self.implement, self.correct_both])
        self.assertEqual((result, self.roles()), (0, FULL + [SECOND, DEVELOPER, REVIEWER, SECOND]))
        self.assertIn(f"{FIRST}#R1", self.sessions[5]["prompt"])
        self.assertIn(f"{SECOND_FILE}#R2", self.sessions[5]["prompt"])
        self.assertIn("| T001 | DONE |", self.read(BACKLOG))

    def correct(self, *qualified):
        """A correction that answers the given qualified findings and returns the task to IN_PROGRESS."""
        def action():
            self.state("IN_PROGRESS")
            self.replace("product.py", "sum(values)", "sum(values or ())")
            self.hand(DEVELOPER, resolutions=[{"finding": name, "action": "trata vazio"} for name in qualified])
        return action

    def test_second_review_alone_asking_changes_returns_only_its_findings(self):
        # C2: approved/changes requested reopens the developer with the second review's findings only.
        self.critical()
        result, _ = self.run_task(reviewer=[self.approve_open, self.approve_open],
                                  second_reviewer=[lambda: self.request_changes("R2"), self.review],
                                  developer=[self.implement, self.correct(f"{SECOND_FILE}#R2")])
        self.assertEqual((result, self.roles()), (0, FULL + [SECOND, DEVELOPER, REVIEWER, SECOND]))
        self.assertIn(f"{SECOND_FILE}#R2", self.sessions[5]["prompt"])
        self.assertNotIn(f"{FIRST}#", self.sessions[5]["prompt"])
        self.assertIn("| T001 | DONE |", self.read(BACKLOG))

    def test_second_approval_after_the_first_refusal_does_not_conclude(self):
        # C2: changes requested/approved: the second approval marks DONE but the round goes back to the developer.
        self.critical()
        result, _ = self.run_task(reviewer=[lambda: self.request_changes("R1"), self.approve_open],
                                  developer=[self.implement, self.correct(f"{FIRST}#R1")])
        self.assertEqual((result, self.roles()), (0, FULL + [SECOND, DEVELOPER, REVIEWER, SECOND]))
        self.assertIn(f"{FIRST}#R1", self.sessions[5]["prompt"])
        self.assertNotIn(f"{SECOND_FILE}#", self.sessions[5]["prompt"])
        self.assertIn("volte a tarefa para IN_PROGRESS", self.sessions[5]["prompt"])
        self.assertIn("| T001 | DONE |", self.read(BACKLOG))

    def test_second_review_prompt_is_the_same_whatever_the_first_verdict(self):
        # C1 (R2): the state line of the second review does not reveal the first verdict.
        self.critical()
        self.run_task(reviewer=[lambda: self.request_changes("R1"), self.approve_open],
                      developer=[self.implement, self.correct(f"{FIRST}#R1")])
        line = "Estado do backlog ao aprovar"
        self.assertEqual(self.fields(line, 4), self.fields(line, 7))
        self.assertEqual(self.fields(line, 4), ["DONE"])

    def test_critical_profile_with_one_correction_stops_after_the_second_refused_round(self):
        # C2: one correction per round, whichever review refused; the second refused round stops with NoProgress.
        from flexus_config.workflows import defaults
        adjusted = defaults()
        adjusted["critical"]["corrections"] = 1
        self.critical()
        with patch("flexus_config.workflows.defaults", return_value=adjusted):
            self.assertStops("após 1 correções", FULL + [SECOND, DEVELOPER, REVIEWER, SECOND],
                             reviewer=[lambda: self.request_changes("R1"), self.approve_open],
                             second_reviewer=[self.review, lambda: self.request_changes("R2")],
                             developer=[self.implement, self.correct(f"{FIRST}#R1")])

    def test_feature_gate_failure_stops_the_critical_task_before_the_reviews(self):
        # C3: a gate required only in the feature stage stops the developer's session, before any review.
        self.extra_gates = [FEATURE_FAILS]
        self.recoveries = 0
        self.critical()
        self.assertStops("feature-gate", FULL[:3])

    def test_standard_task_does_not_run_the_feature_stage(self):
        # C3 guard: the feature gate of a critical profile does not change a standard task (the fixture's row).
        self.extra_gates = [FEATURE_FAILS]
        self.feature_check = False
        result, _ = self.run_task()
        self.assertEqual((result, self.roles()), (0, FULL))

    def test_critical_task_without_the_feature_check_is_refused_before_the_first_session(self):
        # C3: a Delivery without the feature check refuses the critical profile with ConfigError.
        self.feature_check = False
        self.critical()
        with self.assertRaisesRegex(ConfigError, r"workflows\.critical"):
            self.run_task()
        self.assertEqual(self.sessions, [])

    def test_interruption_after_the_first_approval_resumes_only_the_second_review(self):
        # C5: the first approval is kept; the resumption opens the second reviewer alone, without the first review.
        self.critical()
        self.interrupted((5, "before"), reviewer=[self.approve_open])
        self.assertEqual(self.first[-1]["role"], REVIEWER)
        self.assertIn("Próxima sessão: second_reviewer", self.preview())
        result, _ = self.resume(second_reviewer=[self.review])
        self.assertEqual((result, self.roles()), (0, [SECOND]))
        self.assertNotIn(FIRST, self.sessions[0]["prompt"])
        self.assertIn("| T001 | DONE |", self.read(BACKLOG))


class SecondReviewFindingsTests(ResumeCase):
    """C6: a high of either review blocks, and the medium and low ones of both reach docs/FINDINGS.md."""

    def setUp(self):
        super().setUp()
        self.feature_check = True
        self.backlog(CRITICAL_ROW)

    def reviewing(self, session, *found, keep_open=False, drop=(), **fields):
        """A review that writes its lines when it approves, and leaves the task open when asked."""
        def action():
            high = any(item["severity"] == "high" for item in found)
            if high:
                self.review(verdict="changes_requested", findings=list(found), **fields)
                return
            before = self.read(FINDINGS) if (self.root / FINDINGS).exists() else table()
            kept = "".join(f"{row}\n" for row in before.splitlines() if row not in drop)
            written = "".join(f"{line(session, item['id'])}\n" for item in found)
            if found or drop:
                self.write(FINDINGS, kept + written)
            self.review(findings=list(found), **fields)
            if keep_open:
                self.state("IN_PROGRESS")
        return action

    def correct_one(self, qualified):
        def action():
            self.state("IN_PROGRESS")
            self.replace("product.py", "sum(values)", "sum(values or ())")
            self.hand(DEVELOPER, resolutions=[{"finding": qualified, "action": "trata vazio"}])
        return action

    def rows(self):
        text = self.read(FINDINGS) if (self.root / FINDINGS).exists() else ""
        return [row for row in text.splitlines() if row.startswith("| T001/")]

    def test_two_approvals_record_the_same_id_as_two_lines(self):
        medium = finding("R1", "medium")
        result, _ = self.run_task(reviewer=[self.reviewing(4, medium, keep_open=True)],
                                  second_reviewer=[self.reviewing(5, medium)])
        self.assertEqual((result, self.roles()), (0, FULL + [SECOND]))
        self.assertEqual(self.rows(), [line(4, "R1"), line(5, "R1")])

    def refused_round(self, first, second):
        """A first round with the given finding of each review and a second one that approves both."""
        blockers = [path for path, item in ((FIRST, first), (SECOND_FILE, second)) if item["severity"] == "high"]

        def correct():
            if SECOND_FILE not in blockers:  # The second review approved, so it left the task DONE.
                self.state("IN_PROGRESS")
            self.replace("product.py", "sum(values)", "sum(values or ())")
            self.hand(DEVELOPER, resolutions=[{"finding": f"{path}#R2", "action": "trata"} for path in blockers])

        result, _ = self.run_task(
            developer=[self.implement, correct],
            reviewer=[self.reviewing(4, first, keep_open=True), self.open_resolved(FIRST in blockers)],
            second_reviewer=[self.reviewing(5, second), self.open_resolved(SECOND_FILE in blockers, done=True)])
        self.assertEqual((result, self.roles()), (0, FULL + [SECOND, DEVELOPER, REVIEWER, SECOND]))
        self.assertEqual(self.fields("Correção dirigida", 5), [", ".join(blockers)])
        self.assertEqual(self.fields("Achados da revisão anterior", 5),
                         [f"{', '.join(f'{path}#R2' for path in blockers)} · {', '.join(blockers)}"])
        self.assertEqual(self.rows(), [])

    def test_high_of_the_first_review_returns_alone_to_the_developer(self):
        self.refused_round(finding("R2"), finding("R1", "medium"))

    def test_high_of_the_second_review_returns_alone_to_the_developer(self):
        self.refused_round(finding("R1", "medium"), finding("R2"))

    def test_high_of_both_reviews_returns_in_one_correction(self):
        self.refused_round(finding("R2"), finding("R2"))

    def open_resolved(self, had_high, done=False):
        """The second round: a review that had a high resolves it; one that had a medium resolves it and drops its line."""
        def action():
            session = 8 if done else 7
            if not had_high and (self.root / FINDINGS).exists():
                own = line(5 if done else 4, "R1")
                self.write(FINDINGS, "".join(f"{row}\n" for row in self.read(FINDINGS).splitlines() if row != own))
            self.review()
            if not done:
                self.state("IN_PROGRESS")
        return action

    def test_a_new_round_keeps_one_line_of_the_persisting_finding_and_none_of_the_resolved(self):
        persisting, resolved = finding("R1", "medium"), finding("R3", "medium")
        result, _ = self.run_task(
            developer=[self.implement, self.correct_one(f"{SECOND_FILE}#R2")],
            reviewer=[self.reviewing(4, persisting, resolved, keep_open=True),
                      self.reviewing(7, persisting, keep_open=True,
                                     drop=(line(4, "R1"), line(4, "R3")))],
            second_reviewer=[self.reviewing(5, finding("R2")), self.reviewing(8)])
        self.assertEqual(result, 0)
        self.assertEqual(self.rows(), [line(7, "R1")])


class AdditionalVerificationTests(unittest.TestCase):
    """C4: the report counts the second review apart, and says so when there is none."""

    @staticmethod
    def markdown(*records):
        from runner import report
        return report.markdown(report.build(inputs(list(records))))

    def test_section_says_when_no_additional_verification_was_recorded(self):
        text = self.markdown(record("T900", REVIEWER, 1))
        self.assertIn("## Verificação adicional", text)
        self.assertIn("Nenhuma verificação adicional registrada.", text)

    def test_second_review_is_listed_apart_from_the_first(self):
        text = self.markdown(record("T900", REVIEWER, 1), record("T900", SECOND, 2, model="m2"))
        self.assertIn("## Verificação adicional", text)
        section = text.split("## Verificação adicional", 1)[1]
        self.assertIn("T900", section)
        self.assertNotIn("Nenhuma verificação adicional registrada.", section)


if __name__ == "__main__":
    unittest.main()
