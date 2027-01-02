"""One agent: consumption, files, context and what it delivered."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from page_case import draw
from panel_case import DEVELOPER, PLANNER, REVIEWER, ROOT, SECOND, TESTER, inputs, record

from panel import performance, records, session
from providers.refusals import ACTIONS
from runner import report

MODEL = "claude-opus-5-5"


def detail(raw, project=ROOT / "ausente", **known):
    found = inputs([raw])
    row, = records.sessions(report.build(found), found["records"], found["prices"])
    return session.detail(raw, row, {"session": known, "checks": {}}, project)


def cells(drawn):
    return [node["text"] for node in drawn["nodes"] if node["tag"] == "td"]


class DetailTest(unittest.TestCase):
    RAW = record(responses=[[MODEL, 2, 500, 20000, 100], [MODEL, 3, 300, 30000, None], [MODEL, 5, 200, 50000, 1900]],
                 tool_output={"search": {"calls": 9, "chars": 50}, "read": {"calls": 2, "chars": 4000}},
                 reads={"b.py": ["x"], "a.py": ["x", "y", "y"]},
                 read_lines={"b.py": [None], "a.py": [[[1, 5]], [[1, 5]], [[5, 9]]]})

    def test_context_of_each_answer(self):
        found = detail(self.RAW)
        self.assertEqual(found["context"], [20502, 30303, 50205])
        self.assertEqual((found["role"], found["cost"], found["tokens"]["output"]), (DEVELOPER, 1.5, 2000))

    def test_tools_and_files_with_most_use_first(self):
        found = detail(self.RAW)
        self.assertEqual(found["tools"], [{"tool": "read", "calls": 2, "chars": 4000},
                                          {"tool": "search", "calls": 9, "chars": 50}])
        # The third read of a.py brought nothing new.
        self.assertEqual(found["files"], [{"path": "a.py", "reads": 3, "repeated": 1, "unmeasured": 0},
                                          {"path": "b.py", "reads": 1, "repeated": None, "unmeasured": 1}])

    def test_refusals_of_every_ended_session(self):
        item = {"tool": "Bash", "by": "classifier", "action": "delete", "paths": ["a.txt"], "repeated": False}
        for result in ("accepted", "denied", "failed"):
            shown, = detail(record(refusals=[item], denials=1, result=result))["refusals"]
            self.assertEqual(shown, {**item, "id": "1.1", "why": None, "count": None, "sensitive": False})
        # An earlier record has no detail, and an open session has not said it yet.
        self.assertEqual([(row["id"], row["count"]) for row in detail(record(refusals=None, denials=2))["refusals"]],
                         [("1", 2)])
        for raw in (record(refusals=None, denials=None), record(refusals=[item], result=None)):
            self.assertEqual(detail(raw)["refusals"], [])
        found = {action: detail(record(refusals=[{**item, "action": action}]))["refusals"][0]["sensitive"]
                 for action in ACTIONS}
        self.assertEqual({action for action, sensitive in found.items() if sensitive},
                         {"push", "credential", "cost", "network", "outside"})

    def test_page_highlights_the_sensitive_refusals_and_says_what_was_not_read(self):
        item = {"tool": "Bash", "by": "rule", "action": "delete", "paths": ["a.txt"], "repeated": False}
        raw = record(denials=5, refusals=[item, {**item, "by": None, "action": "unknown", "why": "complex", "repeated": True},
                                          {**item, "action": "push", "paths": []}])
        drawn, = draw("detail.js", ["detail", {"detail": detail(raw), "gates": {}}, "#status", "T001", None])
        self.assertIn("Permissões recusadas", drawn["text"])
        self.assertEqual([node["text"] for node in drawn["nodes"] if node["tag"] == "strong" and node["text"] == "push"],
                         ["push"])
        self.assertLess(drawn["text"].index("push"), drawn["text"].index("apagar"))
        for text in ("não identificada : comando complexo", "suspeita", "não informado", "regra de uma pessoa",
                     "2 recusas sem detalhe do harness"):
            self.assertIn(text, drawn["text"])

    def test_old_or_open_session_says_what_is_missing(self):
        found = detail(record(ended_at=None, partial=True, tool_output=None, reads=None))
        self.assertEqual((found["context"], found["tools"], found["files"], found["usual"]), (None, None, None, None))

    def test_usual_time_of_the_same_configuration(self):
        usual = {"median": 60.0, "p90": 90.0, "longest": 120.0, "of": 9}
        self.assertIsNone(detail(self.RAW)["usual"])
        found = inputs([self.RAW])
        row, = records.sessions(report.build(found), found["records"], found["prices"])
        known = {"session": {(DEVELOPER, MODEL, "high"): usual}, "checks": {}}
        self.assertEqual(session.detail(self.RAW, row, known, ROOT)["usual"], usual)

    def test_page_says_when_repetition_was_not_measured(self):
        for raw in (self.RAW, record(reads={"a.py": ["x", "x"]}, read_lines=None)):
            with self.subTest(lines=raw["read_lines"]):
                drawn, = draw("detail.js", ["detail", {"detail": detail(raw), "gates": {}}, "#status", "T001", None])
                # The note above the table has the same words, so only the cell proves it.
                self.assertIn("não medida", cells(drawn))


class PerformancePageTest(unittest.TestCase):
    def repeated(self, *raws):
        """The repeated reads of the developer: the values of the document and the cell drawn."""
        found = inputs(list(raws))
        document = report.build(found)
        rows = records.sessions(document, found["records"], found["prices"])
        roles = performance.performance(document, [], rows)["roles"]
        drawn, = draw("sections/performance.js", ["roles", roles])
        own = roles[DEVELOPER]
        # Columns: role, initial context, largest, answers, repeated reads, what filled the context.
        return own["repeated_reads"], own["measured_sessions"], cells(drawn)[4]

    def test_role_without_lines_says_not_measured(self):
        raw = record(reads={"a.py": ["x", "x"]}, read_lines=None)
        self.assertEqual(self.repeated(raw), (None, 0, "não medida"))

    def test_average_is_only_of_the_measured_sessions(self):
        measured = record(reads={"a.py": ["x", "x"]}, read_lines={"a.py": [[[1, 5]], [[5, 9]]]})
        old = record(2, reads={"a.py": ["x", "x"]}, read_lines=None)
        self.assertEqual(self.repeated(measured, old), (1, 1, "1"))


class DeliveryTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = Path(directory.name)

    def delivery(self, role, document, **row):
        path = self.project / f"docs/handoffs/T001/3-{role}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(document if isinstance(document, str) else json.dumps(document))
        return session.delivery(self.project, {"task": "T001", "number": 3, "role": role,
                                               "purpose": "implementation", **row})

    def items(self, *arguments):
        return {part["id"]: [(item["label"], item["mark"], item["text"]) for item in part["items"]]
                for part in self.delivery(*arguments)["parts"]}

    def test_each_role_shows_its_own_fields(self):
        self.assertEqual(self.items(PLANNER, {"criteria": [{"id": "C1", "criterion": "Soma.", "verification": "x"}],
                                              "steps": ["Criar o teste."], "risks": [], "invariants": ["fora"],
                                              "files": [{"path": "a.py", "symbols": ["a"], "reason": "Soma."}]}),
                         {"criteria": [("C1", None, "Soma.")], "steps": [(None, None, "Criar o teste.")],
                          "files": [("a.py", None, "Soma.")]})
        self.assertEqual(self.items(TESTER, {"red": {"gate": "g", "test": "test_a", "cause": "AssertionError"},
                                             "tests": [{"path": "t.py", "symbols": ["a", "b"]}, {"path": "u.py"}]}),
                         {"red": [("g", None, "test_a: AssertionError")],
                          "tests": [("t.py", None, "a, b"), ("u.py", None, None)]})
        deviations = [{"reason": "Faltava.", "paths": []}, {}]
        self.assertEqual(self.items(DEVELOPER, {"summary": "Feito.", "deviations": deviations}),
                         {"summary": [(None, None, "Feito.")], "deviations": [(None, None, "Faltava.")]})
        self.assertEqual(self.items(REVIEWER, {"summary": "Falta um caso.",
                                               "criteria": [{"criterion": "C1", "status": "proven", "evidence": "t.py:3"},
                                                            {"criterion": "C2", "status": "not_proven"}],
                                               "findings": [{"severity": "medium", "problem": "Sem teste."}]}),
                         {"summary": [(None, None, "Falta um caso.")], "findings": [(None, "medium", "Sem teste.")],
                          "criteria": [("C1", "proven", "t.py:3"), ("C2", "not_proven", None)]})
        self.assertEqual(self.delivery(REVIEWER, {"verdict": "approved"})["verdict"], "approved")
        # The second review delivers what the first one does.
        self.assertEqual(self.items(SECOND, {"summary": "Concorda.", "findings": [], "criteria": []}),
                         {"summary": [(None, None, "Concorda.")]})

    def test_new_file_of_the_plan_shows_its_reason_or_its_responsibility(self):
        new = {"symbols": ["a"], "new": True, "responsibility": "Soma a lista.", "used_by": "o total"}
        self.assertEqual(self.items(PLANNER, {"files": [{"path": "a.py", **new},
                                                        {"path": "b.py", "reason": "Separa a soma.", **new}]}),
                         {"files": [("a.py", None, "Soma a lista."), ("b.py", None, "Separa a soma.")]})

    def test_without_a_readable_handoff_there_is_no_delivery(self):
        self.assertIsNone(self.delivery(DEVELOPER, "{"))
        self.assertIsNone(self.delivery(DEVELOPER, "[]"))
        # An execution of the experiment works in a disposable repository, and the file here is of another session.
        self.assertIsNone(self.delivery(DEVELOPER, {"summary": "x"}, purpose="experiment"))
        self.assertIsNone(self.delivery(DEVELOPER, {"summary": "x"}, number=None))

    def test_versioned_handoffs_are_shown(self):
        found = [session.delivery(ROOT, {"task": "T056", "number": number, "role": role, "purpose": "implementation"})
                 for number, role in ((1, PLANNER), (2, TESTER), (3, DEVELOPER), (5, REVIEWER))]
        self.assertTrue(all(item and item["parts"] for item in found))


if __name__ == "__main__":
    unittest.main()
