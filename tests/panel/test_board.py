"""Backlog by the rules of the Runner, and the history of one task."""
from __future__ import annotations

import unittest

from panel_case import CYCLE, DEVELOPER, REVIEWER, at, event, gate, recorded_events, row

from panel.board import board
from panel.timeline import DETAILS, history
from runner.cycle.backlog import BASELINE, effective, parse_tasks
from runner.records import telemetry

BACKLOG = """
| T001 | DONE | — | A · primeira [parte](x.md) | feito. [Especificação](specs/a.md#t001). [Evidências](evidence/T001.md) |
| T002 | DONE + ACEITE_PENDENTE | — | B | [AGUARDA_HUMANO] Conferir o [guia](g.md). [Evidências](e.md) |
| T003 | TODO | T002 | C | espera o aceite |
| T004 | TODO | T001,T002:tecnica | D | livre |
| T005 | TODO | T002:aceite | E | exige aceite |
| T006 | TODO | T001 | F | [AGUARDA_HUMANO] Autorizar o custo. [Especificação](s.md) |
| T007 | TODO | T004,T099 | G | depende |
"""


class BoardTest(unittest.TestCase):
    def test_missing_dependencies_and_next_task_follow_the_runner(self):
        found = board(BACKLOG)
        self.assertEqual({task["id"]: task["missing"] for task in found["tasks"]},
                         {"T001": [], "T002": [], "T003": ["T002"], "T004": [], "T005": ["T002"], "T006": [],
                          "T007": ["T004", "T099"]})
        self.assertEqual(found["next"], BASELINE["eligible_task"](effective(parse_tasks(BACKLOG))).id)
        self.assertEqual((found["next"], found["blocking"]), ("T004", []))
        self.assertEqual(found["tasks"][0]["title"], "A · primeira parte")
        self.assertEqual(found["tasks"][0]["links"], {"Especificação": "docs/specs/a.md#t001",
                                                      "Evidências": "docs/evidence/T001.md"})

    def test_summary_keeps_its_sentences_without_the_documents(self):
        row_ = ("| T001 | TODO | — | A | Compara `x` com o [ADR 0026](adr/a.md). [Especificação](s.md). [AGUARDA_HUMANO] "
                "Autorizar o custo. |\n| T002 | TODO | — | B | Uma frase. [Evidências](e.md). Outra frase. |\n")
        self.assertEqual([task["summary"] for task in board(row_)["tasks"]],
                         ["Compara x com o ADR 0026.", "Uma frase. Outra frase."])

    def test_marks_of_the_backlog_become_fields(self):
        task, = board("| T001 | TODO | — | A | [CORRIGE:T044] Declara o histórico. [TRIVIAL] só texto. |\n")["tasks"]
        self.assertEqual((task["summary"], task["corrects"], task["workflow"]), (
            "Declara o histórico. só texto.", ["T044"],
            {"name": "lightweight", "origin": "trivial", "reason": "só texto", "ignored": False}))

    def test_workflow_is_the_one_that_ran_or_the_one_asked_for(self):
        text = ("| T001 | DONE | — | A | [FLUXO:critical] mexe em permissões. Faz. |\n| T002 | DONE | — | B | Faz. |\n"
                "| T003 | TODO | — | C | [FLUXO:critical] mexe em permissões. Faz. |\n| T004 | TODO | — | D | Faz. |\n")
        ran = {"T001": {"name": "standard", "origin": "default", "reason": None}}
        asked = {"name": "critical", "origin": "declared", "reason": "mexe em permissões"}
        usual = {"name": "standard", "origin": "default", "reason": None, "ignored": False}
        for marks in (True, False):
            with self.subTest(marks):
                found = {task["id"]: task for task in board(text, ran=ran, marks=marks)["tasks"]}
                self.assertEqual([found[name]["workflow"] for name in found],
                                 [usual, usual, {**asked, "ignored": not marks}, usual])
                # The mark is for the Runner, and the reason has its own field.
                self.assertNotIn("FLUXO", found["T003"]["summary"])
        done = board(text, ran=ran)["done"]
        self.assertEqual({task["id"]: task["workflow"]["name"] for task in done},
                         {"T001": "standard", "T002": "standard"})

    def test_next_task_waits_for_the_open_one(self):
        found = board(BACKLOG.replace("| T007 | TODO", "| T007 | IN_PROGRESS"))
        self.assertEqual((found["next"], found["blocking"]), ("T004", ["T007"]))
        only = "| T001 | IN_PROGRESS | — | A | a |\n| T002 | TODO | T001 | B | depende dela |\n"
        self.assertEqual((board(only)["next"], board(only)["blocking"]), ("T002", ["T001"]))
        self.assertIsNone(board(only.splitlines()[0] + "\n")["next"])

    def test_finished_tasks_come_with_their_result_latest_first(self):
        rows = [row(task="T001", minute=1, cost=2.0, seconds=60), row(REVIEWER, task="T001", minute=9, cost=1.0),
                row(task="T002", minute=5), row(task="T001", minute=90, purpose="experiment", cost=50.0)]
        found = board(BACKLOG, rows, {"T001": {"first_review_approved": True, "corrections": 0}})
        self.assertEqual([task["id"] for task in found["done"]], ["T001", "T002"])
        first = found["done"][0]
        self.assertEqual((first["cost"], first["seconds"], first["sessions"], first["first_review_approved"],
                          first["ended_at"]), (3.0, 120.0, 2, True, at(10)))


class HistoryTest(unittest.TestCase):
    def test_steps_of_each_cycle_in_order(self):
        events = [event("task_start", 1, purpose="implementation", task_attempt=1), event("session", 1, session=1),
                  # Two gates together, from 2 to 5 and from 3 to 6.
                  gate("a", 2, 5, written=6), gate("b", 3, 6, "FAIL"),
                  event("correction", 7, round=1, findings=2),
                  event("wait_end", 9, cause="quota", started_at=at(8), duration_seconds=60),
                  event("cycle_end", 9, result="finished", cause=None),
                  {**event("task_start", 30, purpose="experiment", task_attempt=1), "cycle": "20261223T000000-2"}]
        rows = [row(minute=1, cost=2.0), row(minute=1, task="T002"), row(minute=1, started_at=None)]
        latest, first = history(events, rows, "T001")
        self.assertEqual((latest["cycle"], latest["purpose"], latest["result"]), ("20261223T000000-2", "experiment", None))
        self.assertEqual((first["purpose"], first["result"], first["cost"], first["at"]),
                         ("implementation", "finished", 3.0, at(1)))
        self.assertEqual([step["kind"] for step in first["steps"]],
                         ["task_start", "session", "gates", "correction", "wait_end", "cycle_end"])
        gates = first["steps"][2]
        self.assertEqual((gates["duration_seconds"], gates["passed"], gates["of"], gates["failed"], gates["last"]),
                         (240.0, 1, 2, ["b"], "b"))
        self.assertEqual((first["steps"][4]["at"], first["steps"][4]["duration_seconds"]), (at(9), 60))
        # Only a cycle that ended has a duration.
        self.assertEqual((first["seconds"], latest["seconds"]), (480.0, None))

    def test_cycle_that_resumes_starts_after_the_wait(self):
        events = [event("task_start", 120), event("wait_end", 120, cause="quota", started_at=at(20), duration_seconds=6000),
                  event("session", 120, session=2)]
        found, = history(events, [row(minute=120, number=2, result="failed", cause="quota")], "T001")
        self.assertEqual((found["at"], [step["kind"] for step in found["steps"]]),
                         (at(120), ["task_start", "wait_end", "session"]))
        self.assertEqual((found["steps"][1]["duration_seconds"], found["steps"][2]["cause"]), (6000, "quota"))

    def test_facts_of_the_same_second_keep_the_order_of_the_file(self):
        events = [event("task_start", 1), event("session", 1, session=1), event("review", 3, round=1),
                  event("correction", 3, round=1), event("session", 3, session=2), event("review", 5, round=2),
                  event("task_end", 5, result="done"), event("cycle_end", 5, result="finished")]
        rows = [row(REVIEWER, minute=1), row(minute=3, number=2)]
        found, = history(events, rows, "T001")
        self.assertEqual([step["kind"] for step in found["steps"]], [item["event"] for item in events])
        # A session older than the events has only its time.
        older, = history([], [row(minute=3, number=None), row(REVIEWER, minute=1, number=None)], "T001")
        self.assertEqual([step["role"] for step in older["steps"]], [REVIEWER, DEVELOPER])

    def test_gate_without_start_uses_its_duration(self):
        found, = history([{**gate("a", 2, 5), "started_at": None, "finished_at": None}], [], "T001")
        self.assertEqual((found["steps"][0]["at"], found["steps"][0]["duration_seconds"]), (at(2), 180.0))

    def test_escalation_and_the_second_review_are_steps(self):
        used, original = ({"harness": "claude-code", "model": "claude-opus-5-5", "effort": effort}
                          for effort in ("high", "low"))
        events = [event("task_start", 0, workflow={"name": "critical"}), event("session", 1, role=DEVELOPER, session=1),
                  event("escalation", 1, role=DEVELOPER, session=1, original=original, used=used, reason="delivery",
                        count=2), event("review", 9, role="second_reviewer", round=1, verdict="approved")]
        found, = history(events, [], "T001")
        steps = {step["kind"]: step for step in found["steps"]}
        self.assertEqual(found["workflow"], "critical")
        self.assertEqual((steps["escalation"]["original"]["effort"], steps["escalation"]["used"]["effort"],
                          steps["escalation"]["count"]), ("low", "high", 2))
        self.assertEqual(steps["review"]["role"], "second_reviewer")

    def test_every_recorded_event_has_a_step(self):
        events = recorded_events()
        for task in {item["task"] for item in events if item["task"]}:
            self.assertTrue(history(events, [], task))
        # The progress of a round has no step of its own, and the start of a cycle is of no task.
        self.assertEqual({item["event"] for item in events} - set(DETAILS),
                         {"session", "gate", "cycle_start", *telemetry.ROUND})


if __name__ == "__main__":
    unittest.main()
