"""Rehearse the blocks of facts, claims and original requirement of each prompt."""
import re
import unittest

from runner.delivery import delivery
from runner.gates import code_limits

from delivery_case import ROOT, BACKLOG, PLANNER, TESTER, DEVELOPER, REVIEWER, FULL, DeliveryCase

SPEC = "docs/specs/requisito.md"
SPEC_TEXT = "# Requisito\n\n## Soma\n\n- total soma a lista\n- lista vazia retorna zero\n"
REQUIREMENT = ("T001 | TODO | — | somar valores | [Especificação](specs/requisito.md#soma) total soma a lista e "
               "retorna zero na lista vazia. [Evidências](evidence/T001.md)")
EXCEPTION = "mudança sem comportamento testável"


class FactsAndRequirementTests(DeliveryCase):
    """The blocks of facts, claims and original requirement that each prompt receives (T034)."""

    def test_developer_prompt_repeats_each_accepted_stage_range(self):
        result, _ = self.run_task()
        self.assertEqual((result, self.roles()), (0, FULL))
        planner_range = f"{self.sessions[0]['before']}..{self.sessions[1]['before']}"
        lines = [line for line in self.sessions[2]["prompt"].splitlines() if planner_range in line]
        self.assertGreaterEqual(len(lines), 1, "etapa do planner")

    def test_reviewer_prompt_states_the_gates_of_the_verified_commit(self):
        result, _ = self.run_task()
        self.assertEqual((result, self.roles()), (0, FULL))
        verified = self.sessions[-1]["before"]
        lines = [line for line in self.sessions[-1]["prompt"].splitlines() if "unit" in line and verified in line]
        self.assertGreaterEqual(len(lines), 1, "gate unit do commit verificado")

    def test_only_the_review_receives_the_changes_that_no_test_notices(self):
        """T118: the lines go to the facts of the review, about the commit of the developer, and reject nothing."""
        asked = []

        def unnoticed(reference, commit):
            asked.append((reference, commit))
            return ["Mudanças que nenhum teste nota: resumo", "Não notada: product.py:5 · `a` → `b`"]

        self.unnoticed = unnoticed
        start = self.git("rev-parse", "HEAD")
        result, _ = self.run_task()
        self.assertEqual((result, self.roles()), (0, FULL))
        self.assertEqual(asked, [(start, self.sessions[-1]["before"])])
        self.assertEqual(["Não notada" in session["prompt"] for session in self.sessions], [False, False, False, True])
        facts = self.sessions[-1]["prompt"].split("## Alegações")[0]
        self.assertIn("Não notada: product.py:5 · `a` → `b`", facts)

    def test_only_the_review_receives_the_copied_block_which_rejects_nothing(self):
        """T119: the duplication is a fact of the review, and the task still ends."""
        block = "".join(f"    print(len(value), str(value), sorted(value), {n}, end=str({n}))\n" for n in range(8))

        def copied():
            self.implement()
            self.write("copies.py", f"def one(value):\n{block}\n\ndef two(value):\n{block}")

        self.unnoticed = code_limits.reviewed(self.root, True, None)
        result, _ = self.run_task(developer=[copied])
        self.assertEqual((result, self.roles()), (0, FULL))
        self.assertEqual(["Duplicação: copies.py" in session["prompt"] for session in self.sessions],
                         [False, False, False, True])
        self.assertTrue(any(line.startswith("Duplicação: copies.py") for line in self.blocks(3)[0]))

    def test_only_the_review_receives_the_reason_of_an_inner_import(self):
        """T132: the gate accepts the written reason, and the review judges it."""
        def kept():
            self.implement()
            self.write("late.py", "def load(text):\n    import json  # import interno: caro\n"
                                  "    return json.loads(text)\n\n\nprint(load)\n")

        result, _ = self.run_task(developer=[kept])
        self.assertEqual((result, self.roles()), (0, FULL))
        line = "Motivo de import interno: late.py · json · caro"
        self.assertEqual([line in session["prompt"] for session in self.sessions], [False, False, False, True])

    def test_claim_lines_name_the_handoff_they_come_from(self):
        planner = [lambda: self.plan(exception=EXCEPTION)]
        result, _ = self.run_task(**{PLANNER: planner, REVIEWER: [
            lambda: self.review(exception={"approved": True, "reason": "procede"})]})
        self.assertEqual((result, self.roles()), (0, [PLANNER, DEVELOPER, REVIEWER]))
        lines = [line for line in self.sessions[1]["prompt"].splitlines() if EXCEPTION in line]
        self.assertGreaterEqual(len(lines), 1, "exceção do plano")
        self.assertIn("docs/handoffs/T001/1-technical_planner.json", lines[0])

    def test_reviewer_is_told_when_the_requirement_did_not_change(self):
        self.write(SPEC, SPEC_TEXT)
        self.backlog(REQUIREMENT)
        result, _ = self.run_task()
        self.assertEqual((result, self.roles()), (0, FULL))
        self.assertIn("Requisito alterado desde o commit inicial: não", self.sessions[-1]["prompt"])

    def test_reviewer_gets_the_original_requirement_and_the_diff_when_it_changed(self):
        self.write(SPEC, SPEC_TEXT)
        self.backlog(REQUIREMENT)

        def weaken():
            self.implement()
            self.replace(BACKLOG, " e retorna zero na lista vazia", "")
            self.write(SPEC, "# Requisito\n\n## Soma\n\n- total soma a lista\n")

        result, _ = self.run_task(developer=[weaken])
        self.assertEqual((result, self.roles()), (0, FULL))
        prompt, lines = self.sessions[-1]["prompt"], self.sessions[-1]["prompt"].splitlines()
        self.assertIn(f"> | {REQUIREMENT} |", prompt)
        self.assertIn("> - lista vazia retorna zero", prompt)
        self.assertNotIn("Requisito alterado desde o commit inicial: não", prompt)
        self.assertTrue(any(line.startswith("-") and "retorna zero na lista vazia" in line for line in lines),
                        "diferença do requisito")
        self.assertTrue(any(line.startswith("-") and "lista vazia retorna zero" in line for line in lines),
                        "diferença da seção")

    def test_gate_output_never_reaches_a_prompt(self):
        marker = "MARCADOR-T034"
        self.extra_gates = [{"id": "ruidoso", "python": ["-c", "import sys; print('%s'); print('%s', file=sys.stderr)"
                                                         % (marker, marker)]}]
        self.recoveries = 1

        def unfinished():
            self.implement()
            self.write("product.py", self.read("product.py").replace("sum(values)", "0"))

        result, output = self.run_task(developer=[unfinished, self.implement])
        self.assertEqual((result, self.roles()), (0, [PLANNER, TESTER, DEVELOPER, DEVELOPER, REVIEWER]))
        self.assertIn("ruidoso", output)
        for session in self.sessions:
            self.assertNotIn(marker, session["prompt"])

    def test_reviewer_facts_state_result_and_duration_of_each_gate(self):
        self.recoveries = 1

        def unfinished():
            self.implement()
            self.write("product.py", self.read("product.py").replace("sum(values)", "0"))

        result, _ = self.run_task(developer=[unfinished, self.implement])
        self.assertEqual((result, self.roles()), (0, [PLANNER, TESTER, DEVELOPER, DEVELOPER, REVIEWER]))
        first, verified = self.sessions[3]["before"], self.sessions[4]["before"]
        facts, _ = self.blocks(4)
        found = {}
        for line in facts:
            if line.startswith("Gate executado: "):
                match = re.fullmatch(r"Gate executado: ([0-9a-f]{40}) · ([\w-]+) · (PASS|FAIL|SKIP|EXCUSED) · \d+\.\ds",
                                     line)
                self.assertIsNotNone(match, line)
                commit, gate, status = match.groups()
                self.assertNotIn(gate, found.setdefault(commit, {}), line)
                found[commit][gate] = status
        self.assertEqual(set(found), {first, verified})
        self.assertEqual(set(found[first]), set(found[verified]))
        self.assertEqual((found[first]["unit"], found[verified]["unit"]), ("FAIL", "PASS"))

    def blocks(self, session):
        """Facts and claims of a prompt, split by their headers."""
        prompt = self.sessions[session]["prompt"]
        before, _, claims = prompt.partition(f"## {delivery.CLAIMS}\n")
        return before.partition(f"## {delivery.FACTS}\n")[2].splitlines(), claims.split("\n## ")[0].splitlines()

    def test_facts_match_git_for_every_session(self):
        result, _ = self.run_task()
        self.assertEqual((result, self.roles()), (0, FULL))
        base = self.sessions[0]["before"]
        for index, session in enumerate(self.sessions):
            facts, _ = self.blocks(index)
            fields = lambda name: [line.partition(": ")[2] for line in facts if line.startswith(f"{name}: ")]
            self.assertEqual(fields("Commit inicial da tarefa"), [base], session["role"])
            self.assertEqual(fields("Commit atual"), [session["before"]], session["role"])
            stages = []
            for stage, following in zip(self.sessions[:index], self.sessions[1:index + 1]):
                rows = sorted(line.split("\t")[::-1] for line in self.git(
                    "diff", "--name-status", "--no-renames", stage["before"], following["before"]).splitlines())
                stages.append(f"{stage['role']} · {stage['handoff']} · {stage['before']}..{following['before']} · "
                              + ", ".join(f"{status} {path}" for path, status in rows))
            self.assertEqual(fields("Etapa aceita"), stages, session["role"])
            numbers = [row.split("\t")[:2] for row in self.git(
                "diff", "--numstat", "--no-renames", base, session["before"]).splitlines()]
            self.assertEqual(fields("Diferença desde o commit inicial"), [
                f"{len(numbers)} arquivo(s) · +{sum(int(row[0]) for row in numbers)} · "
                f"-{sum(int(row[1]) for row in numbers)}"], session["role"])
            red = [line for line in facts if line.startswith("RED")]
            if session["role"] in (PLANNER, TESTER):
                self.assertEqual(red, ["RED: ainda não confirmado"], session["role"])
            else:
                self.assertEqual(len(red), 1, session["role"])
                self.assertTrue(red[0].startswith(f"RED confirmado em {self.sessions[2]['before']}: gate "),
                                session["role"])

    def test_claims_and_facts_stay_in_their_own_blocks(self):
        planner = [lambda: self.plan(exception=EXCEPTION)]
        result, _ = self.run_task(**{PLANNER: planner, REVIEWER: [
            lambda: self.request_changes("R1", exception={"approved": True, "reason": "procede"}),
            lambda: self.review(exception={"approved": True, "reason": "procede"})]},
            developer=[self.implement, self.correct])
        self.assertEqual((result, self.roles()), (0, [PLANNER, DEVELOPER, REVIEWER, DEVELOPER, REVIEWER]))
        for index in range(1, len(self.sessions)):
            facts, claims = self.blocks(index)
            role = self.sessions[index]["role"]
            self.assertEqual([line for line in claims if EXCEPTION in line],
                             [f"Exceção ao RED do plano: {EXCEPTION} · docs/handoffs/T001/1-technical_planner.json"],
                             role)
            self.assertFalse([line for line in facts if EXCEPTION in line or "Achados" in line], role)
            self.assertIn("RED: dispensado pelo plano, motivo nas alegações", facts, role)
            self.assertTrue(any(line.startswith("Testes existentes alterados: ") for line in facts), role)
            for prefix in ("RED", "Gate", "Testes existentes alterados", "Mudança em teste existente"):
                self.assertFalse([line for line in claims if line.startswith(prefix)], f"{role} · {prefix}")
        self.assertTrue(any(line.startswith("Gate executado: ") for line in self.blocks(2)[0]))
        for index in (3, 4):
            achados = [line for line in self.blocks(index)[1] if line.startswith("Achados da revisão anterior: ")]
            self.assertEqual(achados, ["Achados da revisão anterior: R1 · docs/handoffs/T001/3-reviewer.json"])

    def test_block_headers_are_documented(self):
        for path in ("agents/codex-executor.md", "docs/WORKFLOW.md"):
            text = (ROOT / path).read_text(encoding="utf-8")
            for header in (delivery.FACTS, delivery.CLAIMS, delivery.REQUIREMENT):
                self.assertIn(header, text, path)

    def test_history_of_finished_sections_is_documented(self):
        for path in ("AGENTS.md", "docs/WORKFLOW.md", "agents/codex-executor.md", "agents/reviewer.md"):
            with self.subTest(path=path):
                self.assertIn("docs/history/progress/", (ROOT / path).read_text(encoding="utf-8"), path)


if __name__ == "__main__":
    unittest.main()
