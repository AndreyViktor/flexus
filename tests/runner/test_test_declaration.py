"""Rehearse the declaration and the review of the existing tests that a stage changed."""
import unittest

from runner.delivery.delivery import TEST_FILE, RecoverableError

from delivery_case import RED_TEST, OLD_TEST, DEVELOPER, REVIEWER, FULL, case, declare, judge, DeliveryCase


class TestDeclarationTests(DeliveryCase):
    """Declaration of changed tests and the history that the review receives (T043)."""

    def test_existing_test_changes_require_declaration_and_review(self):
        weaker = case("Total", "self.assertIsNotNone(product.total([1, 2]))")
        declared = [{"path": RED_TEST, "reason": "contrato revisto"}]

        def verdict(approved):
            return [{"path": RED_TEST, "approved": approved, "reason": "avaliado"}]

        def weaken(**fields):
            self.implement(**fields)
            self.write(RED_TEST, weaker)

        def remove_old():
            self.implement()
            (self.root / OLD_TEST).unlink()

        def tester_edits_old():
            self.red()
            self.replace(OLD_TEST, "'flexus'", "product.NAME")

        self.assertStops(RED_TEST, FULL[:3], developer=[weaken])
        self.assertStops(OLD_TEST, FULL[:3], developer=[remove_old])
        self.assertStops(OLD_TEST, FULL[:2], tester=[tester_edits_old])
        developer = [lambda: weaken(test_changes=declared)]
        self.assertStops(RED_TEST, FULL, developer=list(developer))
        self.assertStops("4-reviewer.json", FULL, developer=list(developer),
                         reviewer=[lambda: self.review(test_changes=verdict(False))])
        self.sessions.clear()
        result, _ = self.run_task(developer=list(developer), reviewer=[lambda: self.review(test_changes=verdict(True))])
        self.assertEqual((result, self.roles()), (0, FULL))
        self.assertIn(f"Testes existentes alterados: {RED_TEST}", self.sessions[-1]["prompt"])

    def test_redeclared_test_from_an_accepted_stage_warns_without_stopping(self):
        justified = [{"path": OLD_TEST, "reason": "contrato revisto"}]
        verdict = [{"path": OLD_TEST, "approved": True, "reason": "avaliado"}]

        def weaken_old():
            self.implement(test_changes=justified)
            self.write(OLD_TEST, case("Name", "self.assertTrue(product.NAME)"))

        def correct():
            self.replace("product.py", "sum(values)", "sum(values or ())")
            self.hand(DEVELOPER, resolutions=[{"finding": "R1", "action": "trata vazio"}], test_changes=justified)

        try:
            result, output = self.run_task(
                developer=[weaken_old, correct],
                reviewer=[lambda: self.request_changes("R1", test_changes=verdict), lambda: self.review(test_changes=verdict)])
        except (RuntimeError, ValueError) as error:
            self.fail(f"o ciclo parou: {error}")
        self.assertEqual((result, self.roles()), (0, FULL + [DEVELOPER, REVIEWER]))
        self.assertIn(OLD_TEST, output)

    def test_review_receives_the_history_that_the_total_diff_hides(self):
        original = self.read(OLD_TEST)

        def weaken():
            self.implement(test_changes=declare(RED_TEST))
            self.write(RED_TEST, case("Total", "self.assertIsNotNone(product.total([1, 2]))"))

        def remove():
            self.implement(test_changes=declare(RED_TEST))
            (self.root / RED_TEST).unlink()

        def alter_old():
            self.implement(test_changes=declare(OLD_TEST))
            self.write(OLD_TEST, case("Name", "self.assertTrue(product.NAME)"))

        def restore_old():
            self.correct(test_changes=declare(OLD_TEST))
            self.write(OLD_TEST, original)

        for name, path, developer, kinds, status in (
            ("enfraquecido", RED_TEST, [weaken], {2: "alteração"}, "A"),
            ("removido", RED_TEST, [remove], {2: "remoção"}, ""),
            ("restaurado", OLD_TEST, [alter_old, restore_old], {2: "alteração", 4: "alteração"}, ""),
        ):
            with self.subTest(name):
                requests = [lambda: self.request_changes("R1", test_changes=judge(path))] * (len(developer) - 1)
                roles = FULL + [DEVELOPER, REVIEWER] * len(requests)
                self.assertStops(f"avaliar exatamente.*{path}", roles, developer=developer, reviewer=[*requests, self.review])
                start = self.git("rev-parse", "HEAD")
                self.sessions.clear()
                result, _ = self.run_task(developer=developer,
                                          reviewer=[*requests, lambda: self.review(test_changes=judge(path))])
                self.assertEqual((result, self.roles()), (0, roles))
                self.assertEqual(self.fields("Mudança em teste existente"),
                                 [self.change(path, session, kind) for session, kind in kinds.items()])
                self.assertEqual(self.git("diff", "--name-status", start, "HEAD", "--", path)[:1], status)
                self.git("reset", "-q", "--hard", start)

    def test_correction_justifies_only_its_own_changes(self):
        def both():
            self.implement(test_changes=declare(OLD_TEST, RED_TEST))
            self.write(OLD_TEST, case("Name", "self.assertTrue(product.NAME)"))
            self.write(RED_TEST, case("Total", "self.assertEqual(product.total([3]), 3)"))

        def only_old():
            self.correct(test_changes=declare(OLD_TEST))
            self.write(OLD_TEST, case("Name", "self.assertIn('flexus', product.NAME)"))

        first = lambda: self.request_changes("R1", test_changes=judge(OLD_TEST, RED_TEST))
        self.assertStops("avaliar exatamente", FULL + [DEVELOPER, REVIEWER], developer=[both, only_old],
                         reviewer=[first, lambda: self.review(test_changes=judge(OLD_TEST))])
        self.sessions.clear()
        result, output = self.run_task(developer=[both, only_old], reviewer=[
            first, lambda: self.review(test_changes=judge(OLD_TEST, RED_TEST))])
        self.assertEqual((result, self.roles()), (0, FULL + [DEVELOPER, REVIEWER]))
        self.assertNotIn("Aviso", output)
        self.assertEqual(self.fields("Testes existentes alterados"), [f"{OLD_TEST}, {RED_TEST}"])
        self.assertEqual(self.fields("Mudança em teste existente"),
                         [self.change(OLD_TEST, 2), self.change(OLD_TEST, 4), self.change(RED_TEST, 2)])
        for session in (1, 2, 4):
            self.assertEqual(self.fields("Commit inicial do papel", session), [self.sessions[session]["before"]])
        handoff = self.sessions[2]["handoff"]
        self.assertEqual([self.fields("Testes já justificados em etapas aceitas", session) for session in (1, 2, 4)],
                         [[], ["nenhum"], [f"{OLD_TEST} ({handoff}), {RED_TEST} ({handoff})"]])

    def test_divergent_declaration_is_correctable_and_names_each_group(self):
        new, never = "tests/test_new.py", "tests/test_never.py"

        def develop(action, altered, declared):
            action(test_changes=declare(*declared))
            for path in altered:
                self.write(path, case("Other", "self.assertTrue(product.NAME)"))

        for name, altered, declared, missing, surplus in (
            ("omitido", [OLD_TEST], [], OLD_TEST, "nenhum"),
            ("nunca alterado", [], [never], "nenhum", never),
            ("arquivo novo", [new], [new], "nenhum", new),
            ("omitido e nunca alterado", [OLD_TEST], [never], OLD_TEST, never),
        ):
            with self.subTest(name):
                self.assertDiverges(missing, surplus, 2, developer=[lambda: develop(self.implement, altered, declared)])
        with self.subTest("omitido e já justificado"):
            self.assertDiverges(RED_TEST, "nenhum", 4, developer=[
                lambda: develop(self.implement, [OLD_TEST], [OLD_TEST]),
                lambda: develop(self.correct, [RED_TEST], [OLD_TEST])],
                reviewer=[lambda: self.request_changes("R1", test_changes=judge(OLD_TEST))])

    def assertDiverges(self, missing, surplus, session, **overrides):
        self.sessions.clear()
        start = self.git("rev-parse", "HEAD")
        with self.assertRaises(RecoverableError) as stopped:
            self.run_task(**overrides)
        opened = self.sessions[session]
        self.assertEqual(self.sessions[-1], opened)
        self.assertEqual(str(stopped.exception), (
            f"{opened['handoff']}: test_changes de {DEVELOPER} difere dos testes existentes alterados desde "
            f"{opened['before']}. Testes sem justificativa: {missing}. Declarações excedentes: {surplus}."))
        self.git("reset", "-q", "--hard", start)

    def test_test_files_are_recognized_across_stacks(self):
        for path in ("tests/runner/test_cycle.py", "src/sum.test.ts", "src/Sum.spec.tsx", "src/__tests__/sum.ts", "conftest.py",
                     "src/__snapshots__/sum.snap", "e2e/flow.ts", "native/Audio/Tests/AudioTests/MixerTests.swift",
                     "native/AudioTests/fixture.json", "test_sum.py"):
            self.assertTrue(TEST_FILE.search(path), path)
        for path in ("runner/delivery.py", "src/latest/index.ts", "src/contest.ts", "docs/evidence/T001.md", "src/testing.ts",
                     "src/attestation/key.ts"):
            self.assertFalse(TEST_FILE.search(path), path)


if __name__ == "__main__":
    unittest.main()
