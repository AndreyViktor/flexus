from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(Path(__file__).parent)]

from flexus_config.configuration import ConfigError  # noqa: E402
from panel import settings  # noqa: E402
from panel.board import attention, board  # noqa: E402
from panel.data import cycles  # noqa: E402
from panel.performance import gates, performance  # noqa: E402
from providers.claude_code import ClaudeCode  # noqa: E402
from runner import report  # noqa: E402
from test_panel import CYCLE, OPEN, RealRecordsTest, event  # noqa: E402

BACKLOG = """
| T001 | DONE | — | A · primeira [parte](x.md) | feito |
| T002 | DONE + ACEITE_PENDENTE | — | B | [AGUARDA_HUMANO] Conferir o [guia](g.md). [Evidências](e.md) |
| T003 | TODO | T002 | C | espera o aceite |
| T004 | TODO | T001,T002:tecnica | D | livre |
| T005 | TODO | T002:aceite | E | exige aceite |
| T006 | TODO | T001 | F | [AGUARDA_HUMANO] Autorizar o custo. [Especificação](s.md) |
| T007 | TODO | T004,T099 | G | depende |
"""


class BoardTest(unittest.TestCase):
    def test_missing_dependencies_and_next_task(self):
        found = board(BACKLOG)
        self.assertEqual({row["id"]: row["missing"] for row in found["tasks"]},
                         {"T001": [], "T002": [], "T003": ["T002"], "T004": [], "T005": ["T002"], "T006": [],
                          "T007": ["T004", "T099"]})
        self.assertEqual(found["next"], "T004")
        self.assertEqual(found["tasks"][0]["title"], "A · primeira parte")

    def alerts(self, events, alive, at="2026-12-23T02:05:00Z", written=None):
        return [(item["kind"], item["task"]) for item in
                attention(board(""), cycles(events, [], lambda _: alive, written), at)]

    def test_each_alert(self):
        self.assertEqual([(item["kind"], item["task"], item["action"]) for item in
                          attention(board(BACKLOG), [], "2026-12-23T02:05:00Z")],
                         [("acceptance", "T002", "Conferir o guia."), ("human", "T006", "Autorizar o custo.")])
        self.assertEqual(self.alerts(OPEN, False), [("lost", "T001")])
        self.assertEqual(self.alerts(OPEN, True), [])
        self.assertEqual(self.alerts(OPEN, True, "2026-12-23T02:30:00Z"), [("idle", "T001")])
        # Consumption written after the last event is activity.
        self.assertEqual(self.alerts(OPEN, True, "2026-12-23T02:30:00Z", {CYCLE: "2026-12-23T02:29:00Z"}), [])
        self.assertEqual(self.alerts([*OPEN, event("cycle_end", 5, result="stopped", cause="quota")], None),
                         [("stopped", "T001")])
        self.assertEqual(self.alerts([*OPEN, event("cycle_end", 5, result="finished", cause=None)], None), [])


class PerformanceTest(unittest.TestCase):
    def test_gates_ignore_reused_results(self):
        ran = [event("gate", 1, gate="a", status="PASS", duration_seconds=float(n)) for n in range(1, 11)]
        ran[0]["status"] = "FAIL"
        found = gates([*ran, event("gate", 1, gate="a", status="PASS", duration_seconds=99.0, reused_from="x"),
                       event("gate", 1, gate="a", status="PASS", duration_seconds=99.0, same_as="b")])
        self.assertEqual(found, [{"gate": "a", "runs": 10, "failed": 1, "median": 5.5, "p90": 9.0}])

    def test_values_equal_the_report(self):
        inputs = RealRecordsTest().inputs()
        inputs["events"] = [event("task_start", 1, purpose="implementation", task_attempt=1, previous_attempt=None,
                                  reason=None, comparable=True)]
        document = report.build(inputs)
        found = performance(document, inputs["events"])
        self.assertEqual(found["findings"], document["quality"]["findings"])
        self.assertEqual(found["times"][0]["total"], document["time"][0]["total"])
        # Without enough lines, the report has no cost per thousand of them.
        self.assertEqual(found["cost_per_thousand_lines"], {"T001": None})


class SettingsTest(unittest.TestCase):
    TEXT = ("# comentário\nproject: p\nagents:\n  tester: { model: efficient, effort: medium }  # nota\n"
            "  developer: { provider: codex, model: coding }\n")

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = Path(directory.name)
        self.file = self.project / "flexus.yaml"
        self.file.write_text(self.TEXT)

    def test_effective_configuration_comes_from_the_sources(self):
        found = settings.settings(self.project)
        self.assertIsNone(found["error"])
        self.assertEqual(found["agents"]["tester"]["effort"], "medium")
        self.assertEqual(found["agents"]["reviewer"]["model"], "reasoning")
        self.assertEqual(found["models"]["claude-code"], ClaudeCode.models)
        self.file.write_text("agents: 3\n")
        self.assertTrue(settings.settings(self.project)["error"])

    def test_change_is_prepared_and_never_written(self):
        found = settings.propose(self.project, "tester", "coding", "high")
        self.assertIn("-  tester: { model: efficient, effort: medium }  # nota\n"
                      "+  tester: { model: coding, effort: high }  # nota\n", found["diff"])
        self.assertIn("+  developer: { provider: codex, model: coding, effort: low }",
                      settings.propose(self.project, "developer", "coding", "low")["diff"])
        self.assertEqual(settings.propose(self.project, "tester", "efficient", "medium")["commands"], [])
        self.assertEqual(self.file.read_text(), self.TEXT)

    def test_invalid_change_is_refused(self):
        for values in (("tester", "gpt", "low"), ("tester", "coding", "enorme"), ("outro", "coding", "low"),
                       ("reviewer", "coding", "low"), (None, None, None)):
            with self.subTest(values), self.assertRaises((ValueError, ConfigError)):
                settings.propose(self.project, *values)


if __name__ == "__main__":
    unittest.main()
