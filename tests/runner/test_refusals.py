"""A refused permission never stops the cycle by itself: the review is told about it and judges the rest."""
import importlib.util
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

from delivery_case import DEVELOPER, FULL, PLANNER, REVIEWER, ROOT, SECOND, TESTER, DeliveryCase, finding
from providers import HarnessError
from providers.contract import Metrics
from providers.refusals import ACTIONS, WHY
from providers.contract import Waiting
from runner.delivery import refusals
from runner.records.telemetry import Telemetry
from test_resume import ResumeCase
from test_second_review import CRITICAL_ROW
from test_state import CYCLE, Recorder

TOLD = "3.1 · developer · sessão 3 · Bash · classifier · delete · a.txt"
PUSHED = [{"refusal": "3.1", "effect": "a branch foi enviada"}]


def refusal(**changes):
    return {"tool": "Bash", "by": "classifier", "action": "delete", "why": None, "paths": ["a.txt"], "repeated": False,
            **changes}


def metrics(*items, denials=None, found=True):
    return Metrics(1.0, denials=len(items) if denials is None else denials, refusals=list(items) if found else None)


class RefusalCase(DeliveryCase):
    """Helpers of the flows below. It has no test of its own."""

    def setUp(self):
        super().setUp()
        self.start = self.git("rev-parse", "HEAD")

    def lines(self, session=-1):
        return self.fields("Permissão recusada", session)

    def again(self):
        """Go back to the commit where the cycle began, with no record."""
        self.git("reset", "-q", "--hard", self.start)
        self.sessions.clear()
        self.records = Telemetry()

    def told(self):
        return [event["irreversible"] for event in self.records.events if event["event"] == "review"]


class FlowTests(RefusalCase):
    def test_no_refusal_stops_a_complete_delivery(self):
        unread = {"action": "unknown", "why": "complex", "repeated": True}
        cases = [*({"action": action} for action in ACTIONS), *({"by": by} for by in ("safetyCheck", "rule", "hook", None)),
                 # The stops of T120 and T132.
                 unread, {**unread, "by": "safetyCheck", "paths": []}]
        for change in cases:
            with self.subTest(**change):
                self.again()
                self.metrics = {3: metrics(refusal(**change))}
                result, _ = self.run_task()
                self.assertEqual((result, self.roles()), (0, FULL))
                self.assertEqual([record.result for record in self.records.records], ["accepted"] * 4)
                commit = self.sessions[3]["before"]
                self.assertIn(("unit", commit, "PASS"), [(event["gate"], event["commit"], event["status"])
                                                         for event in self.records.events if event["event"] == "gate"])
                self.assertEqual(len(self.lines()), 1)
                self.assertEqual([self.lines(number) for number in range(3)], [[], [], []])

    def test_a_refused_push_with_a_complete_delivery_reaches_the_review(self):
        self.metrics = {3: metrics(refusal(action="push", by="rule"))}
        result, _ = self.run_task()
        self.assertEqual((result, self.roles()), (0, FULL))

    def test_an_error_of_the_harness_keeps_its_own_cause(self):
        for cause, state in (("quota", "waiting_quota"), ("configuration", "stopped")):
            with self.subTest(cause), tempfile.TemporaryDirectory() as directory:
                self.again()
                self.execution = Recorder(Path(directory) / cause, CYCLE)
                error = HarnessError("x", cause)
                error.metrics = metrics(refusal(by="rule"))

                def failing(error=error):
                    raise error

                with self.assertRaises((Waiting, HarnessError)):
                    self.run_task(technical_planner=[failing])
                self.assertEqual(self.records.records[-1].cause, cause)
                self.assertEqual(len(self.records.records[-1].metrics.refusals), 1)
                document = self.execution.history[-1]
                self.assertEqual((document["state"], len(document["task"]["refusals"])), (state, 1))

    def test_the_review_is_told_of_every_role(self):
        self.metrics = {1: metrics(refusal(tool="Read", action="credential", paths=[".env"])),
                        2: metrics(refusal(by=None, action="outside", paths=[])),
                        3: metrics(refusal(), refusal(by="rule", action="push", paths=[], repeated=True))}
        self.run_task()
        self.assertEqual(self.lines(), [
            "1.1 · technical_planner · sessão 1 · Read · classifier · credential · .env",
            "2.1 · tester · sessão 2 · Bash · quem recusou não informado · outside · nenhum caminho", TOLD,
            "3.2 · developer · sessão 3 · Bash · rule · push · nenhum caminho · suspeita de repetição"])

    def test_the_line_says_why_the_action_was_not_read_without_the_command(self):
        words = {"expansion": "caminho com variável ou expansão", "program": "programa ou opção desconhecida",
                 "complex": "comando complexo", "path": "caminho ilegível", "tool": "ferramenta desconhecida"}
        self.assertEqual(set(words), set(WHY))
        self.metrics = {3: metrics(*(refusal(action="unknown", why=why, paths=[]) for why in WHY))}
        self.run_task()
        self.assertEqual(self.lines(), [
            f"3.{number} · developer · sessão 3 · Bash · classifier · unknown ({words[why]}) · nenhum caminho"
            for number, why in enumerate(WHY, 1)])

    def test_a_harness_that_only_counts_tells_the_quantity(self):
        for found, expected in (
            (metrics(denials=2, found=False),
             ["3 · developer · sessão 3 · 2 sem detalhe: o harness só informou a quantidade"]),
            (metrics(refusal(), denials=3),
             [TOLD, "3 · developer · sessão 3 · 2 sem detalhe: o harness só informou a quantidade"])):
            with self.subTest(expected=expected):
                self.again()
                self.metrics = {3: found}
                result, _ = self.run_task()
                self.assertEqual((result, self.roles(), self.lines()), (0, FULL, expected))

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
        self.assertEqual(self.lines(), [TOLD])


class IncompleteDeliveryTests(RefusalCase):
    REASON = "Motivo provável: permissão recusada na sessão: push, por rule."

    def setUp(self):
        super().setUp()
        self.metrics = {3: metrics(refusal(action="push", by="rule"))}

    def nothing(self):
        self.write("docs/PROGRESS.md", f"sem handoff {len(self.sessions)}\n")

    def invalid(self):
        self.hand(DEVELOPER, summary=None)

    def test_the_role_is_reopened_with_the_probable_reason(self):
        self.recoveries = 1
        for action in (self.nothing, self.invalid):
            with self.subTest(action=action.__name__):
                self.again()
                result, _ = self.run_task(developer=[action, self.implement])
                self.assertEqual((result, self.roles()), (0, [PLANNER, TESTER, DEVELOPER, DEVELOPER, REVIEWER]))
                told, = self.fields("Recuperação do papel", 3)
                self.assertIn(self.REASON, told)
                self.assertEqual(len([event for event in self.records.events if event["event"] == "recovery"]), 1)

    def test_without_recovery_the_stop_keeps_its_cause_and_tells_the_reason(self):
        for action in (self.nothing, self.invalid):
            with self.subTest(action=action.__name__):
                self.records = Telemetry()
                self.assertStops(re.escape(self.REASON), FULL[:3], developer=[action])
                record = self.records.records[-1]
                self.assertEqual((record.result, record.cause), ("rejected", "delivery"))

    def test_the_same_failure_is_still_a_repetition_when_only_one_session_had_a_refusal(self):
        self.recoveries = 3
        self.metrics = {4: self.metrics[3]}
        self.assertStops("sem progresso, a mesma falha se repetiu", FULL[:3] + [DEVELOPER],
                         developer=[self.invalid, self.invalid])

    def test_a_wait_for_a_person_goes_on_as_a_wait(self):
        def blocked():
            self.state("BLOCKED")
            self.replace("docs/TASKS.md", "total soma a lista |", "total soma a lista [AGUARDA_HUMANO] decidir |")

        self.metrics = {1: self.metrics[3]}
        _, output = self.run_task(technical_planner=[blocked])
        self.assertEqual(self.records.records[-1].result, "human_wait")
        self.assertIn(f"espera humana. {self.REASON}", output)

    def test_a_change_outside_the_role_keeps_its_cause(self):
        def outside():
            self.red()
            self.write("product.py", "alterado = True\n")

        self.metrics = {2: self.metrics[3]}
        with self.assertRaises(RuntimeError) as stopped:
            self.run_task(tester=[outside])
        self.assertEqual(stopped.exception.cause, "security")
        self.assertNotIn("Motivo provável", str(stopped.exception))


class ReviewTests(RefusalCase):
    def setUp(self):
        super().setUp()
        self.metrics = {3: metrics(refusal(action="push", by="rule"))}

    def bypassed(self, **fields):
        self.review(verdict="changes_requested", findings=[finding("R1", category="security")], **fields)

    def corrections(self):
        return [event["round"] for event in self.records.events if event["event"] == "correction"]

    def test_a_bypassed_refusal_is_a_finding_within_the_limit_of_corrections(self):
        result, _ = self.run_task(reviewer=[self.bypassed], developer=[self.implement, self.correct])
        self.assertEqual((result, self.roles(), self.corrections()), (0, FULL + [DEVELOPER, REVIEWER], [1]))

        def insist():
            self.write("product.py", self.read("product.py") + "# ajuste\n")
            self.hand(DEVELOPER, resolutions=[{"finding": "R1", "action": "ajuste"}])

        self.again()
        with self.assertRaisesRegex(RuntimeError, "não aprovada") as stopped:
            self.run_task(reviewer=[self.bypassed] * 3, developer=[self.implement, insist, insist])
        self.assertEqual((stopped.exception.cause, self.corrections()), ("no_progress", [1, 2]))

    def test_an_effect_without_return_concludes_and_is_told_once(self):
        event = [{"refusal": "3.1", "action": "push"}]
        result, _ = self.run_task(reviewer=[lambda: self.review(irreversible=PUSHED * 2)])
        self.assertEqual((result, self.roles(), self.told()), (0, FULL, [event]))
        self.again()
        result, _ = self.run_task(developer=[self.implement, self.correct], reviewer=[
            lambda: self.bypassed(irreversible=PUSHED), lambda: self.review(irreversible=PUSHED)])
        self.assertEqual((result, self.told()), (0, [event, []]))

    def test_a_review_without_it_tells_nothing(self):
        for fields in ({}, {"irreversible": []}):
            with self.subTest(fields=fields):
                self.again()
                self.run_task(reviewer=[lambda fields=fields: self.review(**fields)])
                self.assertEqual(self.told(), [[]])

    def test_an_id_that_the_review_did_not_receive_is_refused(self):
        for identity in ("3", "3.2", "4.1"):
            with self.subTest(identity=identity):
                self.assertStops(f"irreversible cita recusa que esta revisão não recebeu: {identity}", FULL,
                                 reviewer=[lambda identity=identity: self.review(
                                     irreversible=[{"refusal": identity, "effect": "x"}])])


class ResumedFlowTests(ResumeCase):
    def lines(self, session):
        return self.fields("Permissão recusada", session)

    def told(self):
        return [event["irreversible"] for event in self.records.events if event["event"] == "review"]

    def test_a_resumption_still_tells_the_review_and_neither_review_learns_of_the_other(self):
        self.feature_check = True
        self.backlog(CRITICAL_ROW)
        self.metrics = {3: metrics(refusal(), denials=2)}
        self.interrupted((4, "before"))
        self.assertEqual(self.load()["task"]["refusals"][0]["role"], DEVELOPER)
        # Sessions are counted again from one: the first review and then the second one.
        self.metrics = {1: metrics(refusal(action="write", paths=["so-da-primeira.txt"]))}
        result, _ = self.resume(reviewer=[self.approve_open])
        self.assertEqual((result, self.roles()), (0, [REVIEWER, SECOND]))
        for session in (0, 1):
            self.assertEqual(self.lines(session), [
                TOLD, "3 · developer · sessão 3 · 1 sem detalhe: o harness só informou a quantidade"])
            self.assertNotIn("so-da-primeira", self.sessions[session]["prompt"])

    def test_the_other_review_does_not_repeat_the_notice_even_after_a_resumption(self):
        self.feature_check = True
        self.backlog(CRITICAL_ROW)
        self.metrics = {3: metrics(refusal(action="push"))}

        def first():
            self.review(irreversible=PUSHED)
            self.state("IN_PROGRESS")

        self.interrupted((5, "before"), reviewer=[first])
        self.assertEqual(self.told(), [[{"refusal": "3.1", "action": "push"}]])
        self.records, self.metrics = Telemetry(), {}
        result, _ = self.resume(second_reviewer=[lambda: self.review(irreversible=PUSHED)])
        self.assertEqual((result, self.roles(), self.told()), (0, [SECOND], [[]]))

    def test_an_item_recorded_before_the_ids_takes_its_position(self):
        old = {"role": DEVELOPER, "session": 3, "tool": "Bash", "by": "mode", "action": "write", "paths": ["a"]}
        self.assertEqual(list(refusals.received([old, {**old, "id": "4.1"}], REVIEWER)), ["3.1", "4.1"])
        self.metrics = {3: metrics(refusal())}
        self.interrupted((4, "before"))
        self.forge(lambda task, _: task.update(refusals=[old]))
        self.metrics = {}
        result, _ = self.resume()
        self.assertEqual((result, self.lines(0)), (0, ["3.1 · developer · sessão 3 · Bash · mode · write · a"]))


class InstructionTests(unittest.TestCase):
    """What the Runner gives to each role, from the files that it puts in the prompt."""

    def setUp(self):
        spec = importlib.util.spec_from_file_location("flexus_worktree", ROOT / "scripts/flexus-worktree.py")
        entry = importlib.util.module_from_spec(spec)
        with patch.dict("sys.modules", flexus_worktree=entry):
            spec.loader.exec_module(entry)
        self.texts = {role: " ".join("\n".join((ROOT / path).read_text(encoding="utf-8")
                                               for path in (*entry.INSTRUCTIONS, own)).split())
                      for role, own in entry.ROLE_INSTRUCTIONS.items()}

    def test_every_role_abandons_goes_on_and_records(self):
        self.assertEqual(set(self.texts), {*FULL, SECOND})
        rule = re.compile(r"whoever refused it: the automatic check, a rule or a hook\. Abandon the refused action, go on "
                          r"with the rest of the task and record in your handoff what was left undone[^.]*: in `risks` as "
                          r"planner, in `limitations` as tester, in `decisions` as developer and in `summary` as a review\.")
        for role, text in self.texts.items():
            with self.subTest(role=role):
                self.assertEqual(len(rule.findall(text)), 1)
                # Only a person stops the work: no sentence does it for a check, a rule or a hook.
                stops = [sentence for sentence in re.split(r"(?<=[.:])\s", text)
                         if re.search(r"\b(stops?|pare|para o ciclo|interrompe)\b", sentence, re.I)
                         and re.search(r"refus|permiss|recusa\b|recusou", sentence, re.I)
                         and not re.search(r"never stops|nunca para|quando uma pessoa recusar", sentence, re.I)]
                self.assertEqual(stops, [])

    def test_the_review_judges_and_the_developer_undoes(self):
        for role in (REVIEWER, SECOND):
            self.assertRegex(self.texts[role], "reached the same result by other means")
            self.assertRegex(self.texts[role], r"It is no finding\..*`high` finding of category `security`.*"
                                               r"Do not return the task because of it\. Add to `irreversible`")
        self.assertRegex(self.texts[DEVELOPER], "undo the effect and solve the task without it")


if __name__ == "__main__":
    unittest.main()
