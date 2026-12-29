"""Rehearse the handoff versions, their fields and the identifiers of criteria and findings."""
import json
import re
import unittest
from unittest.mock import patch

from flexus_config.configuration import ConfigError
from runner import gates
from runner.delivery import HANDOFF_VERSION, read_handoff

from delivery_case import (ROOT, RED_TEST, PLANNER, TESTER, DEVELOPER, REVIEWER, FULL, PLAN_LISTS, ROLES, finding,
                           DeliveryCase)


def earlier(name, severity="medium", **fields):
    """A finding as the versions before 0.4.0 wrote it, without consequence."""
    return finding(name, severity, **fields)


class HandoffTests(DeliveryCase):
    """Validation of the handoffs of each role and version."""

    def test_handoffs_of_earlier_tasks_remain_valid(self):
        # The list is fixed because a refused handoff that a later recovery preserves may be invalid.
        paths = [path for task in ("T007", "T008", "T013", "T014") for path in (ROOT / "docs/handoffs" / task).iterdir()]
        self.assertEqual(len(paths), 20)
        for path in paths:
            role = path.stem.split("-", 1)[1]
            self.assertEqual(read_handoff(path.read_text(encoding="utf-8"), role, path.parent.name, str(path))["role"], role)

    def test_planner_0_3_0_refuses_a_handoff_without_patterns(self):
        handoff = {"version": "0.3.0", "task": "T001", "role": PLANNER,
                   "criteria": [{"id": "C1", "criterion": "total soma a lista", "verification": RED_TEST}],
                   "steps": ["testar", "implementar"],
                   "files": [{"path": "product.py", "symbols": ["total"], "reason": "soma a lista"}],
                   "constraints": [], "dependencies": [], "decisions": [], "test_strategy": [], "edge_cases": [],
                   "invariants": [], "out_of_scope": [], "risks": []}
        with self.assertRaisesRegex(ConfigError, "ausente: patterns"):
            read_handoff(json.dumps(handoff), PLANNER, "T001", "1-technical_planner.json")

    def planned(self, **fields):
        """A plan 0.3.0 of T001, as read_handoff receives it."""
        handoff = {"version": "0.3.0", "task": "T001", "role": PLANNER,
                   "criteria": [{"id": "C1", "criterion": "total soma a lista", "verification": RED_TEST}],
                   "steps": ["testar"], "files": [{"path": "product.py", "symbols": ["total"], "reason": "soma"}],
                   **dict.fromkeys(PLAN_LISTS, []), **fields}
        return read_handoff(json.dumps({key: value for key, value in handoff.items() if value is not None}),
                            PLANNER, "T001", "plano")

    def test_handoffs_0_3_0_require_each_field_of_the_role(self):
        self.assertEqual(self.planned()["files"][0]["path"], "product.py")
        for field in PLAN_LISTS:
            with self.subTest(field=field), self.assertRaisesRegex(ConfigError, f"ausente: {field}"):
                self.planned(**{field: None})
        for field in ("path", "symbols", "reason"):
            item = {"path": "product.py", "symbols": [], "reason": "soma"}
            del item[field]
            with self.subTest(file=field), self.assertRaisesRegex(ConfigError, f"files.0: .*ausente: {field}"):
                self.planned(files=[item])
        tester = {"version": "0.3.0", "task": "T001", "role": TESTER, "red": {"gate": "unit", "test": "t", "cause": "c"},
                  "tests": [], "fixtures": [], "limitations": []}
        developer = {"version": "0.3.0", "task": "T001", "role": DEVELOPER, "summary": "s", "evidence": ["e.md"],
                     "decisions": [], "deviations": [], "components": [], "tests_added": []}
        for handoff in (tester, developer):
            read_handoff(json.dumps(handoff), handoff["role"], "T001", "papel")
            for field in set(handoff) - {"version", "task", "role", "red", "summary", "evidence"}:
                with self.subTest(role=handoff["role"], field=field), \
                        self.assertRaisesRegex(ConfigError, f"ausente: {field}"):
                    read_handoff(json.dumps({key: value for key, value in handoff.items() if key != field}),
                                 handoff["role"], "T001", "papel")
        with self.assertRaisesRegex(ConfigError, "deviations.0: .*ausente: paths"):
            read_handoff(json.dumps({**developer, "deviations": [{"reason": "r"}]}), DEVELOPER, "T001", "papel")

    def test_handoffs_0_3_0_limit_the_size_of_each_field(self):
        file = {"path": "product.py", "symbols": ["total"], "reason": "soma"}
        self.assertEqual(len(self.planned(patterns=["p"] * 30, files=[{**file, "path": "p" * 300,
                                                                        "symbols": ["s" * 200]}])["patterns"]), 30)
        for fields, field in (({"patterns": ["p"] * 31}, "plano.patterns"),
                              ({"files": [{**file, "path": "p" * 301}]}, "plano.files.0.path"),
                              ({"files": [{**file, "symbols": ["s" * 201]}]}, "plano.files.0.symbols.0"),
                              ({"decisions": ["d" * 1001]}, "plano.decisions.0"),
                              ({"edge_cases": ["linha\noutra"]}, "plano.edge_cases.0")):
            with self.subTest(field=field), self.assertRaisesRegex(ConfigError, f"^{re.escape(field)}: "):
                self.planned(**fields)
        self.recoveries = 1
        result, output = self.run_task(**{PLANNER: [lambda: self.plan(invariants=["i"] * 31), self.plan]})
        self.assertEqual((result, self.roles()), (0, [PLANNER, *FULL]))
        self.assertIn("1-technical_planner.json.invariants", output)

    def test_plan_files_must_exist_unless_marked_new(self):
        existing = [{"path": "product.py", "symbols": ["total"], "reason": "soma"},
                    {"path": "docs/evidence/T001.md", "symbols": [], "reason": "evidência", "new": True},
                    {"path": RED_TEST, "symbols": [], "reason": "RED", "new": True}]
        missing = [{"path": "ausente.py", "symbols": [], "reason": "novo"}]
        self.assertStops("1-technical_planner.json: arquivo do plano não encontrado.*ausente.py", [PLANNER],
                         **{PLANNER: [lambda: self.plan(files=missing)]})
        self.recoveries = 1
        self.sessions.clear()
        result, output = self.run_task(**{PLANNER: [lambda: self.plan(files=missing),
                                                    lambda: self.plan(files=[{**missing[0], "new": True}, *existing])]})
        self.assertEqual((result, self.roles()), (0, [PLANNER, *FULL]))
        self.assertIn("recuperação 1 de 1 · technical_planner", output)
        self.assertIn("ausente.py", self.fields("Recuperação do papel", 1)[0])
        self.assertEqual(self.fields("Arquivos fora do plano sem desvio declarado"), ["nenhum"])

    def test_tester_cannot_cover_a_criterion_outside_the_plan(self):
        tests = [{"path": RED_TEST, "symbols": ["Total"], "criteria": ["C1", "C9"]}]
        # The RED gate never runs for a refused coverage.
        with patch.object(gates, "confirm_failure", side_effect=AssertionError("RED repetido")):
            self.assertStops("2-tester.json: critério fora do plano em tests: C9", [PLANNER, TESTER],
                             **{TESTER: [lambda: self.red(tests=tests)]})
        self.recoveries = 1
        self.sessions.clear()
        result, _ = self.run_task(**{TESTER: [lambda: self.red(tests=tests), self.red]})
        self.assertEqual((result, self.roles()), (0, [PLANNER, TESTER, *FULL[1:]]))

    def test_limit_exception_needs_a_reason_and_reaches_the_review(self):
        exception = {"path": "product.py", "function": "total", "value": 11, "reason": "tabela de casos"}
        unexplained = {key: value for key, value in exception.items() if key != "reason"}
        self.assertStops("3-developer.json.limit_exceptions.0: campo obrigatório ausente: reason", FULL[:3],
                         developer=[lambda: self.implement(limit_exceptions=[unexplained])])
        self.sessions.clear()
        whole = {"path": "tests/test_total.py", "value": 600, "reason": "tabela gerada"}
        result, _ = self.run_task(developer=[lambda: self.implement(limit_exceptions=[exception, whole])])
        self.assertEqual(result, 0)
        handoff = "docs/handoffs/T001/3-developer.json"
        self.assertEqual(self.fields("Exceção de limite"),
                         [f"product.py · total · valor 11 · tabela de casos · {handoff}",
                          f"tests/test_total.py · arquivo · valor 600 · tabela gerada · {handoff}"])
        self.assertNotIn("Exceção de limite", self.sessions[2]["prompt"])

    def test_review_learns_files_changed_outside_the_plan(self):
        def extra(**fields):
            return lambda: (self.write("extra.py", "EXTRA = 1\n"), self.implement(**fields))

        def correct():
            self.replace("product.py", "sum(values)", "sum(values or ())")
            self.hand(DEVELOPER, resolutions=[{"finding": "R1", "action": "trata vazio"}])

        line = "Arquivos fora do plano sem desvio declarado"
        start = self.git("rev-parse", "HEAD")
        result, _ = self.run_task(developer=[extra(), correct],
                                  reviewer=[lambda: self.request_changes("R1"), self.review])
        self.assertEqual((result, self.roles()), (0, FULL + [DEVELOPER, REVIEWER]))
        self.assertEqual(self.fields(line, 3), ["extra.py"])
        self.assertEqual(self.fields(line), ["extra.py"])
        self.git("reset", "-q", "--hard", start)
        self.sessions.clear()
        result, _ = self.run_task(developer=[extra(deviations=[{"reason": "auxiliar", "paths": ["extra.py"]}])])
        self.assertEqual(self.fields(line), ["nenhum"])

    def test_unverified_plan_marks_the_line_for_the_review(self):
        self.backlog("T001 | TODO | — | corrigir texto | [TRIVIAL] só texto. total soma a lista")
        result, _ = self.run_task(reviewer=[lambda: self.review(exception={"approved": True, "reason": "procede"})])
        self.assertEqual(result, 0)
        self.assertEqual(self.fields("Arquivos fora do plano sem desvio declarado"), ["não verificado"])

    def test_handoffs_0_2_0_of_earlier_tasks_remain_valid(self):
        paths = [path for task in ("T027", "T030", "T031", "T047") for path in (ROOT / "docs/handoffs" / task).iterdir()]
        self.assertEqual(len(paths), 23)
        versions = set()
        for path in paths:
            role = path.stem.split("-", 1)[1]
            handoff = read_handoff(path.read_text(encoding="utf-8"), role, path.parent.name, str(path))
            self.assertEqual(handoff["role"], role)
            versions.add(handoff["version"])
        self.assertIn("0.2.0", versions)

    def test_reviewer_0_2_0_refuses_a_finding_without_severity(self):
        finding = {"id": "R1", "file": "product.py", "problem": "caso vazio", "correction": "tratar",
                   "category": "implementation_defect", "origin": "implementation", "criterion": "C1",
                   "cause": {"description": "soma ignora a lista vazia", "basis": "confirmed"}}
        handoff = {"version": "0.2.0", "task": "T001", "role": REVIEWER, "verdict": "changes_requested",
                   "summary": "falta tratar a lista vazia",
                   "criteria": [{"criterion": "C1", "status": "not_proven", "evidence": "docs/evidence/T001.md"}],
                   "findings": [finding]}
        with self.assertRaisesRegex(ConfigError, "severity"):
            read_handoff(json.dumps(handoff), REVIEWER, "T001", "reviewer 0.2.0")

    def reviewed(self, verdict="changes_requested", **fields):
        """A review 0.2.0 of T001 with one criterion, as read_handoff receives it."""
        handoff = {"version": "0.2.0", "task": "T001", "role": REVIEWER, "verdict": verdict, "summary": "parecer",
                   "criteria": [{"criterion": "C1", "status": "not_proven" if verdict != "approved" else "proven",
                                 "evidence": "docs/evidence/T001.md"}],
                   **({"findings": [earlier("R1")]} if verdict != "approved" else {}), **fields}
        return read_handoff(json.dumps(handoff), REVIEWER, "T001", "parecer")

    def test_each_finding_field_is_required_and_listed(self):
        for field in ("severity", "category", "origin", "criterion", "correction", "cause"):
            item = earlier("R1")
            del item[field]
            with self.subTest(missing=field), self.assertRaisesRegex(ConfigError, f"ausente: {field}"):
                self.reviewed(findings=[item])
        with self.assertRaisesRegex(ConfigError, "ausente: basis"):
            self.reviewed(findings=[earlier("R1", cause={"description": "sem base"})])
        for field, value in (("severity", "critical"), ("category", "style"), ("origin", "review"),
                             ("cause", {"description": "x", "basis": "guess"}), ("criterion", "R1")):
            with self.subTest(field=field), self.assertRaisesRegex(ConfigError, f"findings.0.{field}"):
                self.reviewed(findings=[earlier("R1", **{field: value})])
        with self.assertRaisesRegex(ConfigError, "findings repete"):
            self.reviewed(findings=[earlier("R1"), earlier("R1")])

    def test_categories_distinguish_the_kinds_of_finding(self):
        categories = ("missing_coverage", "defective_test", "regression", "implementation_defect", "unproven_acceptance")
        schema = json.loads((ROOT / "schemas/handoff-0.2.0.schema.json").read_text(encoding="utf-8"))
        self.assertLessEqual(set(categories), set(
            schema["$defs"][REVIEWER]["properties"]["findings"]["items"]["properties"]["category"]["enum"]))
        for category in categories:
            self.assertEqual(self.reviewed(findings=[earlier("R1", category=category)])["findings"][0]["category"],
                             category)

    def test_plan_criteria_are_numbered_in_sequence(self):
        def plan(*ids):
            criteria = [{"id": item, "criterion": "c", "verification": "v"} if item else {"criterion": "c",
                                                                                         "verification": "v"}
                        for item in ids]
            return json.dumps({"version": "0.2.0", "task": "T001", "role": PLANNER, "criteria": criteria,
                               "steps": ["s"], "files": ["f"]})

        self.assertEqual(read_handoff(plan("C1", "C2"), PLANNER, "T001", "plano")["criteria"][1]["id"], "C2")
        for ids, message in (((None,), "ausente: id"), (("C1", "C1"), "sequência"), (("C2",), "sequência"),
                             (("C1", "C3"), "sequência"), (("X1",), "criteria.0.id")):
            with self.subTest(ids=ids), self.assertRaisesRegex(ConfigError, message):
                read_handoff(plan(*ids), PLANNER, "T001", "plano")
        self.assertStops("1-technical_planner.json.*sequência", [PLANNER], **{PLANNER: [
            lambda: self.plan(criteria=[{"id": "C2", "criterion": "c", "verification": "v"}])]})

    def test_approval_requires_every_criterion_proven_and_only_notes(self):
        manual = [{"criterion": "C1", "status": "manual_acceptance", "evidence": "aguarda a pessoa"}]
        self.assertEqual(self.reviewed("approved", criteria=manual)["verdict"], "approved")
        self.assertEqual(self.reviewed("approved", findings=[earlier("R1", "note")])["verdict"], "approved")
        previous = [{"finding": "R1", "status": "persists", "reason": "segue"}]
        for fields in ({"criteria": [{**manual[0], "status": "not_proven"}]}, {"findings": [earlier("R1")]},
                       {"previous_findings": previous}):
            with self.subTest(fields=fields), self.assertRaises(ConfigError):
                self.reviewed("approved", **fields)
        with self.assertRaisesRegex(ConfigError, "findings"):
            self.reviewed(findings=[earlier("R1", "note")])

    def test_review_judges_exactly_the_criteria_of_the_plan(self):
        two = [{"id": f"C{number}", "criterion": "c", "verification": "v"} for number in (1, 2)]

        def judged(*ids):
            return [{"criterion": item, "status": "proven", "evidence": "e"} for item in ids]

        start = self.git("rev-parse", "HEAD")
        result, _ = self.run_task(**{PLANNER: [lambda: self.plan(criteria=two)],
                                     REVIEWER: [lambda: self.review(criteria=judged("C2", "C1"))]})
        self.assertEqual(result, 0)
        self.assertEqual(self.fields("Critérios do plano"), ["C1, C2"])
        self.git("reset", "-q", "--hard", start)
        for review, message in (
                (lambda: self.review(criteria=judged("C1")), "criteria precisa avaliar.*C1, C2"),
                (lambda: self.review(criteria=judged("C1", "C2", "C3")), "criteria precisa avaliar"),
                (lambda: self.review(criteria=judged("C1", "C1", "C2")), "criteria repete"),
                (lambda: self.review(criteria=judged("C1", "C2"), findings=[finding("R1", "note", criterion="C9")]),
                 "critério fora do plano: R1"),
                (lambda: self.review(criteria=[*judged("C1"), {"criterion": "C2", "status": "not_proven",
                                                               "evidence": "e"}]), "4-reviewer.json")):
            with self.subTest(message=message):
                self.assertStops(message, FULL, **{PLANNER: [lambda: self.plan(criteria=two)], REVIEWER: [review]})

    def test_new_session_must_write_the_current_version(self):
        earlier = dict.fromkeys(PLAN_LISTS)
        for version, criterion in (("0.1.0", {}), ("0.2.0", {"id": "C1"})):
            with self.subTest(version=version):
                self.assertStops("1-technical_planner.json: uma sessão nova grava o handoff na versão 0.4.0", [PLANNER],
                                 **{PLANNER: [lambda: self.plan(version=version, files=["product.py"], **earlier, criteria=[
                                     {**criterion, "criterion": "total soma a lista", "verification": RED_TEST}])]})
        self.assertStops("1-technical_planner.json: uma sessão nova grava o handoff na versão 0.4.0", [PLANNER],
                         **{PLANNER: [lambda: self.plan(version="0.3.0")]})
        self.assertStops("4-reviewer.json: uma sessão nova", FULL, reviewer=[lambda: self.review(
            version="0.1.0", criteria=None)])
        with self.assertRaisesRegex(ConfigError, r"parecer.version: versão de handoff desconhecida; use 0.4.0"):
            self.reviewed(version="0.5.0")

    def test_trivial_review_numbers_the_acceptance_from_c1(self):
        self.backlog("T001 | TODO | — | corrigir texto | [TRIVIAL] só texto. total soma a lista")
        accepted = {"approved": True, "reason": "procede"}
        self.assertStops("criteria precisa avaliar.*C1", [DEVELOPER, REVIEWER], reviewer=[lambda: self.review(
            exception=accepted, criteria=[{"criterion": "C2", "status": "proven", "evidence": "e"}])])
        self.sessions.clear()
        result, _ = self.run_task(reviewer=[lambda: self.review(exception=accepted)])
        self.assertEqual(result, 0)
        self.assertIn("sem plano", self.fields("Critérios do plano")[0])

    def test_next_review_answers_each_earlier_finding(self):
        def correct():
            self.replace("product.py", "sum(values)", "sum(values or ())")
            self.hand(DEVELOPER, resolutions=[{"finding": "R1", "action": "trata"}, {"finding": "R2", "action": "nada"}])

        def answer(*items, findings=None):
            previous = [{"finding": name, "status": status, "reason": "conferido"} for name, status in items]
            return lambda: self.review(verdict="changes_requested" if findings else "approved",
                                       previous_findings=previous, findings=findings)

        flow = {DEVELOPER: [self.implement, correct]}
        first = "docs/handoffs/T001/4-reviewer.json"
        start = self.git("rev-parse", "HEAD")
        result, _ = self.run_task(**flow, reviewer=[lambda: self.request_changes("R1", "R2"),
                                                    answer(("R1", "resolved"), ("R2", "withdrawn"))])
        self.assertEqual((result, self.roles()), (0, FULL + [DEVELOPER, REVIEWER]))
        self.assertEqual(self.fields("Achados da revisão anterior"), [f"R1, R2 · {first}"])
        self.assertEqual(self.fields("Achados da revisão anterior", 3), [])
        self.git("reset", "-q", "--hard", start)
        for review, message in (
                (answer(("R1", "resolved")), "previous_findings precisa avaliar.*R1, R2"),
                (answer(("R1", "resolved"), ("R2", "resolved"), ("R3", "resolved")), "previous_findings precisa"),
                (answer(("R1", "persists"), ("R2", "resolved"), findings=[finding("R3")]), "persists"),
                (answer(("R1", "resolved"), ("R2", "resolved"), findings=[finding("R1")]), "persists")):
            with self.subTest(message=message):
                self.assertStops(message, FULL + [DEVELOPER, REVIEWER], **flow,
                                 reviewer=[lambda: self.request_changes("R1", "R2"), review])
        self.assertStops("previous_findings precisa avaliar.*nenhum", FULL, reviewer=[
            lambda: self.review(previous_findings=[{"finding": "R1", "status": "resolved", "reason": "x"}])])

    def judged(self, verdict, *found, status=None, version="0.4.0"):
        """A review of the given version with one criterion, as read_handoff receives it."""
        status = status or ("proven" if verdict == "approved" else "not_proven")
        return self.reviewed(verdict, version=version, findings=list(found),
                             criteria=[{"criterion": "C1", "status": status, "evidence": "e"}])

    def test_0_4_0_verdict_follows_the_high_findings(self):
        # C1: an approval takes medium, low and note; a request for changes needs a high finding.
        light = [finding(name, severity) for name, severity in (("R1", "medium"), ("R2", "low"), ("R3", "note"))]
        for item in light:
            with self.subTest(severity=item["severity"]):
                self.assertEqual(self.judged("approved", item)["verdict"], "approved")
                with self.assertRaisesRegex(ConfigError, "findings"):
                    self.judged("changes_requested", item)
        self.judged("approved", *light)
        self.judged("changes_requested", finding("R4"), *light)
        for found in ([finding("R4")], [*light, finding("R4")]):
            with self.assertRaises(ConfigError):
                self.judged("approved", *found)
        with self.assertRaises(ConfigError):
            self.judged("approved", light[0], status="not_proven")

    def test_0_4_0_high_needs_consequence_and_missing_coverage_an_unproven_criterion(self):
        # C2
        bare = finding("R1")
        del bare["consequence"]
        with self.assertRaisesRegex(ConfigError, "ausente: consequence"):
            self.judged("changes_requested", bare)
        self.judged("approved", finding("R1", "medium", category="missing_coverage"))
        coverage = finding("R1", category="missing_coverage")
        self.judged("changes_requested", coverage, status="not_proven")
        for status, criterion in (("proven", "C1"), ("manual_acceptance", "C1"), ("not_proven", None)):
            with self.subTest(status=status, criterion=criterion), \
                    self.assertRaisesRegex(ConfigError, "missing_coverage high"):
                self.judged("changes_requested", {**coverage, "criterion": criterion}, status=status)

    def test_0_3_0_keeps_its_own_rule(self):
        # C9
        with self.assertRaises(ConfigError):
            self.judged("approved", earlier("R1"), version="0.3.0")
        self.judged("changes_requested", earlier("R1"), version="0.3.0")

    def test_role_instructions_show_valid_handoffs(self):
        fields = {}
        for role in ROLES:
            text = (ROOT / f"agents/{role}.md").read_text(encoding="utf-8")
            examples = re.findall(r"```json\n(.*?)```", text, re.S)
            self.assertTrue(examples, role)
            for example in examples:
                handoff = read_handoff(example, role, "T001", role)
                self.assertEqual((handoff["role"], handoff["version"]), (role, HANDOFF_VERSION))
                fields.setdefault(role, set()).update(handoff)
        self.assertEqual(HANDOFF_VERSION, "0.4.0")
        self.assertLessEqual({"findings", "criteria", "previous_findings"}, fields[REVIEWER])
        self.assertLessEqual({"files", *PLAN_LISTS}, fields[PLANNER])
        self.assertLessEqual({"tests", "fixtures", "limitations"}, fields[TESTER])
        self.assertLessEqual({"decisions", "deviations", "components", "tests_added"}, fields[DEVELOPER])


if __name__ == "__main__":
    unittest.main()
