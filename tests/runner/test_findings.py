"""Findings that do not block the delivery go to docs/FINDINGS.md: the line written by the approval of the reviewer, with the
real Git and gates of the role flow and simulated sessions.

The new names are imported inside each test, so a missing name fails only the tests that need it.
"""
import unittest

from delivery_case import DEVELOPER, FULL, REVIEWER, DeliveryCase, finding
from runner.machine.state import Execution
from runner.records.telemetry import Telemetry
from test_resume import ResumeCase

FINDINGS = "docs/FINDINGS.md"
HEADER = "| ID | Tarefa | Severidade | Categoria | Arquivo | Problema | Correção sugerida | Estado |"
TITLE = f"# Achados\n\n{HEADER}\n| --- | --- | --- | --- | --- | --- | --- | --- |\n"
LINE = "| T001/4#R1 | T001 | medium | implementation_defect | product.py | caso vazio | tratar | aberto |"
OLD = "| T000/4#R1 | T000 | low | scope | a.py | antigo | mover | virou T010 |"
DROPPED = "| T000/4#R2 | T000 | low | scope | a.py | outro | mover | descartado: não procede |"


def line(session, name, severity="medium"):
    return (f"| T001/{session}#{name} | T001 | {severity} | implementation_defect | product.py | caso vazio | tratar "
            "| aberto |")


def table(*lines):
    return TITLE + "".join(f"{item}\n" for item in lines)


class CheckTests(unittest.TestCase):
    """The comparison of docs/FINDINGS.md with a review, over texts only."""

    def check(self, before, after, *found, verdict="approved", own=()):
        from collections import Counter
        from runner import findings
        review = {"verdict": verdict, "findings": list(found)}
        new = findings.expected(review, "T001", 4)
        findings.check(before, after, review, new, sum((findings.added(None, table(item)) for item in own),
                                                       Counter()), "parecer")

    def refused(self, error, *args, **kwargs):
        from runner import outcomes
        with self.assertRaises(getattr(outcomes, error)):
            self.check(*args, **kwargs)

    def test_each_medium_and_low_finding_has_its_line(self):
        # C3: none, one, several; a note has no line, and nothing creates the file.
        self.check(None, None)
        self.check(None, None, finding("N1", "note"))
        self.check(table(), table(), finding("N1", "note"))
        found = (finding("R1", "medium"), finding("N1", "note"), finding("R2", "low"))
        both = (LINE, line(4, "R2", "low"))
        self.check(None, table(*both), *found)
        self.check(table(OLD), table(OLD, *both), *found)
        self.check(table(OLD), table(OLD, *both).replace("| tratar |", "|tratar|"), *found)
        self.refused("DeliveryError", None, table(), finding("N1", "note"))

    def test_vertical_bar_and_backslash_are_compared_as_text(self):
        item = finding("R1", "medium", problem=r"a | b \ c", correction=r"usar x\|y", file="a|b.py")
        written = (r"| T001/4#R1 | T001 | medium | implementation_defect | a\|b.py | a \| b \ c | usar x\\|y "
                   "| aberto |")
        self.check(None, table(written), item)
        self.refused("DeliveryError", None, table(written.replace(r"a \| b", "a | b")), item)

    def test_missing_extra_and_different_lines_are_refused(self):
        item = finding("R1", "medium")
        cells = ("T001/4#R1", "T001", "medium", "implementation_defect", "product.py", "caso vazio", "tratar", "aberto")
        for after in (None, table(), table(LINE, line(4, "R2"))):
            with self.subTest(after=after):
                self.refused("DeliveryError", None, after, item)
        for index in range(len(cells)):
            changed = [*cells[:index], "outro", *cells[index + 1:]]
            row = f"| {' | '.join(changed)} |"
            with self.subTest(cell=index):
                # A first cell that is no ID reads as free text before the table, which only a new file accepts.
                self.refused("DeliveryError" if index else "ScopeViolation", table(), table(row), item)
        self.refused("DeliveryError", table(), table(LINE), item, verdict="changes_requested")

    def test_only_a_person_changes_an_existing_line(self):
        # C5
        before = table(OLD, DROPPED)
        self.check(before, table(OLD, DROPPED, LINE), finding("R1", "medium"))
        for after in (table(OLD.replace("virou T010", "aberto"), DROPPED), table(DROPPED), table(DROPPED, OLD),
                      table(LINE, OLD, DROPPED), before.replace("# Achados", "# Outros"), None):
            with self.subTest(after=after):
                self.refused("ScopeViolation", before, after)

    def test_an_approval_replaces_the_lines_of_the_same_role(self):
        other = line(5, "R1", "low")
        before = table(LINE, other)
        self.check(before, table(other, line(4, "R1")), finding("R1", "medium"), own=(LINE,))
        self.check(before, table(other), own=(LINE,))
        self.check(before, before, verdict="changes_requested", own=(LINE,))
        self.refused("ScopeViolation", before, table(LINE), own=(LINE,))
        # A finding that the new approval no longer has takes its line out, even when the session writes nothing.
        self.refused("DeliveryError", table(LINE), table(LINE), own=(LINE,))


class FindingsTests(DeliveryCase):
    def approve(self, *lines, found, text=None, **fields):
        """A review that writes the file and approves with the given findings."""
        def action():
            before = self.read(FINDINGS) if (self.root / FINDINGS).exists() else TITLE
            if lines or text is not None:
                self.write(FINDINGS, text if text is not None else before + "".join(f"{item}\n" for item in lines))
            self.review(findings=found, **fields)
        return action

    def test_approved_medium_finding_is_recorded_in_findings(self):
        # C3: an approval with a medium finding in the 0.4.0 handoff concludes the task and writes its line to FINDINGS.
        result, _ = self.run_task(reviewer=[self.approve(LINE, found=[finding("R1", "medium")])])
        self.assertEqual((result, self.roles()), (0, FULL))
        self.assertIn(LINE, self.read(FINDINGS))

    def test_cycle_stops_on_a_wrong_line_and_on_a_changed_one(self):
        # C3, C5
        self.write(FINDINGS, table(OLD))
        self.commit("docs: achados")
        found = [finding("R1", "medium")]
        for review, message in (
                (self.approve(found=found), "linhas acrescentadas"),
                (self.approve(found=found, text=table(OLD.replace("virou T010", "aberto"), LINE)), "só uma pessoa"),
                (lambda: (self.write(FINDINGS, table(OLD, LINE)), self.request_changes("R1")), "linhas acrescentadas")):
            with self.subTest(message=message):
                self.assertStops(message, FULL, reviewer=[review])
        result, _ = self.run_task(reviewer=[self.approve(LINE, found=found)])
        self.assertEqual(result, 0)
        self.assertIn(OLD, self.read(FINDINGS))

    def test_human_wait_of_a_review_leaves_the_file_as_it_was(self):
        # C5: no handoff is read, so the file is checked before the state.
        self.write(FINDINGS, table(OLD))
        self.commit("docs: achados")

        def waiting(text=None):
            def action():
                if text:
                    self.write(FINDINGS, text)
                self.state("BLOCKED")
                self.replace("docs/TASKS.md", "total soma a lista", "total soma a lista [AGUARDA_HUMANO] decidir")
            return action

        for text in (table(OLD.replace("virou T010", "descartado: x")), table(OLD, LINE)):
            with self.subTest(text=text):
                self.assertStops("espera humana", FULL, reviewer=[waiting(text)])
        self.sessions.clear()
        result, _ = self.run_task(reviewer=[waiting()])
        self.assertEqual((result, self.roles()), (2, FULL))

    def correction(self):
        def action():
            self.replace("product.py", "sum(values)", "sum(values or ())")
            self.hand(DEVELOPER, resolutions=[{"finding": "R1", "action": "trata vazio"}])
        return {DEVELOPER: [self.implement, action]}

    def first_round(self):
        return lambda: self.review(verdict="changes_requested",
                                   findings=[finding("R1"), finding("R2", "medium")])

    def answered(self, status, *lines):
        previous = [{"finding": "R1", "status": "resolved", "reason": "ok"},
                    {"finding": "R2", "status": status, "reason": "conferido"}]
        found = [finding("R2", "medium")] if status == "persists" else []
        return self.approve(*lines, found=found, previous_findings=previous)

    def test_correction_takes_only_the_high_finding_and_the_rest_returns_to_the_review(self):
        # C4
        first = "docs/handoffs/T001/4-reviewer.json"
        start = self.git("rev-parse", "HEAD")
        for status, lines in (("persists", (line(6, "R2"),)), ("resolved", ()), ("withdrawn", ())):
            with self.subTest(status=status):
                self.sessions.clear()
                self.records, self.execution = Telemetry(), Execution()
                result, _ = self.run_task(**self.correction(),
                                          reviewer=[self.first_round(), self.answered(status, *lines)])
                self.assertEqual((result, self.roles()), (0, FULL + [DEVELOPER, REVIEWER]))
                self.assertEqual(self.fields("Achados da revisão anterior", 4), [f"R1 · {first}"])
                self.assertEqual(self.fields("Achados da revisão anterior", 5), [f"R1, R2 · {first}"])
                self.assertEqual([event["findings"] for event in self.records.events
                                  if event["event"] == "correction"], [1])
                self.assertEqual((self.root / FINDINGS).exists() and line(6, "R2") in self.read(FINDINGS), bool(lines))
                self.git("reset", "-q", "--hard", start)

    def test_persisting_finding_is_answered_and_keeps_its_severity(self):
        # C4
        def lowered():
            self.review(verdict="changes_requested", findings=[finding("R1", "medium"), finding("R3")])

        omitted = self.approve(found=[], previous_findings=[{"finding": "R1", "status": "resolved", "reason": "ok"}])
        for review, message in ((omitted, "previous_findings"), (lowered, "severidade reduzida: R1")):
            with self.subTest(message=message):
                self.assertStops(message, FULL + [DEVELOPER, REVIEWER], **self.correction(),
                                 reviewer=[self.first_round(), review])


class ResumedReviewTests(ResumeCase):
    def test_resumed_review_corrects_the_lines_of_the_refused_session(self):
        # C3: the refused lines are already in HEAD, and the next session of the same review takes them out.
        def review(text):
            def action():
                self.write(FINDINGS, text)
                self.review(findings=[finding("R1", "medium")])
            return action

        with self.assertRaisesRegex(RuntimeError, "linhas acrescentadas"):
            self.execute(reviewer=[review(table(line(4, "R9")))])
        self.sessions.clear()
        result, _ = self.resume(reviewer=[review(table(line(5, "R1")))])
        self.assertEqual((result, self.roles()), (0, [REVIEWER]))
        self.assertNotIn("#R9", self.read(FINDINGS))


if __name__ == "__main__":
    unittest.main()
