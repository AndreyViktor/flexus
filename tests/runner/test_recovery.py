"""Rehearse authorized recoveries, stops and session records on the fixture of the role flow."""
import contextlib
import datetime
import io
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import unittest
from unittest.mock import patch

from providers import HarnessError
from providers.contract import Metrics
from runner.gates import gates
from runner.machine.state import MOMENT
from runner.records import telemetry
from runner.records.telemetry import MASK, Telemetry, mask
from delivery_case import (BACKLOG, CAUSE, DEVELOPER, FULL, OLD_TEST, PLANNER, RED_TEST, REVIEWER, TESTER, DeliveryCase,
                           case, declare, judge)

TWICE = {role: FULL[:index + 1] + FULL[index:] for index, role in enumerate(FULL)}
WEAK = case("Total", "self.assertIsNotNone(product.total([1, 2]))")


class RecoveryTests(DeliveryCase):
    def setUp(self):
        super().setUp()
        self.recoveries = 3

    def returning(self, expression, **fields):
        """A developer whose implementation returns the given expression."""
        def session():
            self.implement(**fields)
            self.write("product.py", f"import random\nimport tempfile\n\nNAME = 'flexus'\n\n\ndef total(values):\n"
                                     f"    return {expression}\n")
        return session

    def weaken(self, **fields):
        self.implement(**fields)
        self.write(RED_TEST, WEAK)

    def identities(self, path):
        """Check cycle, session ID and UTC times of every record and return the records."""
        records = [json.loads(line) for line in path.read_text().splitlines()]
        for record in records:
            self.assertEqual(record["cycle"], path.stem)
            self.assertEqual(record["session_id"], f"session-{record['session']}")
            started, ended = (datetime.datetime.strptime(record[key], MOMENT) for key in ("started_at", "ended_at"))
            self.assertLessEqual(started, ended)
        return records

    def results(self):
        return [(record.role, record.attempt, record.result) for record in self.records.records]

    def test_correctable_failure_returns_to_its_role_with_the_reason(self):
        def without_handoff():
            self.state("IN_PROGRESS")

        def malformed():
            self.plan()
            self.write(self.sessions[-1]["handoff"], "{")

        def passing():
            self.red()
            self.write(RED_TEST, case("Total", "self.assertEqual(product.total([]), 0)"))

        self.recoveries = 1
        for role, action, reason, refused in (
            (PLANNER, without_handoff, "não gravou", False),
            (PLANNER, malformed, "JSON inválido", True),
            (PLANNER, lambda: self.plan(criteria=[]), "criteria", True),
            (TESTER, passing, "RED não confirmado", True),
            (TESTER, lambda: self.red(red={"gate": "hint", "test": "test_total", "cause": CAUSE}), "não atende", True),
            (DEVELOPER, lambda: self.implement(evidence=["docs/evidence/ausente.md"]), "evidência não encontrada", True),
            (DEVELOPER, lambda: self.implement(resolutions=[{"finding": "R9", "action": "x"}]), "achados", True),
            (DEVELOPER, lambda: self.implement(test_changes=[{"path": OLD_TEST, "reason": "x"}]), "test_changes", True),
            (DEVELOPER, self.returning("0"), "Gate unit falhou", True),
        ):
            with self.subTest(role=role, reason=reason):
                self.sessions.clear()
                self.records = Telemetry()
                start = self.git("rev-parse", "HEAD")
                result, output = self.run_task(**{role: [action]})
                self.assertEqual((result, self.roles()), (0, TWICE[role]))
                self.assertIn("recuperação 1 de 1", output)
                first, second = [session for session in self.sessions if session["role"] == role]
                number = FULL.index(role) + 1
                self.assertEqual((first["handoff"], second["handoff"]), (
                    f"docs/handoffs/T001/{number}-{role}.json", f"docs/handoffs/T001/{number + 1}-{role}.json"))
                self.assertNotIn("Recuperação do papel", first["prompt"])
                self.assertRegex(second["prompt"], f"(?m)^Recuperação do papel: .*{reason}")
                self.assertIn(f"Handoff recusado: {first['handoff'] if refused else 'nenhum'}\n", second["prompt"])
                # The output of the gate stays out of the prompt of its recovery.
                self.assertNotIn("Traceback", second["prompt"])
                if refused:
                    self.assertEqual(self.git("show", f"{second['before']}:{first['handoff']}"),
                                     self.git("show", f"HEAD:{first['handoff']}"))
                self.git("reset", "-q", "--hard", start)

    def test_reason_in_the_prompt_is_one_masked_line(self):
        secret = "valor-ficticio-123"
        with patch.dict(os.environ, FLEXUS_TEST_TOKEN=secret):
            result, _ = self.run_task(tester=[lambda: self.red(red={"gate": "unit", "test": secret, "cause": CAUSE})])
        self.assertEqual((result, self.roles()), (0, TWICE[TESTER]))
        self.assertNotIn(secret, self.sessions[2]["prompt"])
        self.assertRegex(self.sessions[2]["prompt"], rf"(?m)^Recuperação do papel: RED não confirmado.*{re.escape(MASK)}\.$")

    def test_recovery_lists_the_failed_tests_without_the_output(self):
        # T049 R3: the developer recovery names the failed tests, masked, without traceback or assertion text.
        secret = "valor-ficticio-456"
        with patch.dict(os.environ, FLEXUS_TEST_TOKEN=secret):
            result, _ = self.run_task(developer=[self.returning(repr(secret)), self.returning("sum(values)")])
        self.assertEqual((result, self.roles()), (0, TWICE[DEVELOPER]))
        prompt = [session for session in self.sessions if session["role"] == DEVELOPER][1]["prompt"]
        self.assertRegex(prompt, r"(?m)^Testes que falharam: test_\w+ \(.+\)$")
        self.assertNotIn(secret, prompt)
        self.assertNotIn("Traceback", prompt)

    def test_unanswered_finding_is_recovered_inside_the_directed_correction(self):
        def correct(name):
            self.write("product.py", self.read("product.py") + "# ajuste\n")
            self.hand(DEVELOPER, resolutions=[{"finding": name, "action": "ajuste"}])

        result, _ = self.run_task(reviewer=[lambda: self.request_changes("R1")],
                                  developer=[self.implement, lambda: correct("R2"), lambda: correct("R1")])
        self.assertEqual((result, self.roles()), (0, FULL + [DEVELOPER, DEVELOPER, REVIEWER]))
        self.assertIn("Correção dirigida: docs/handoffs/T001/4-reviewer.json", self.sessions[5]["prompt"])
        self.assertEqual(self.results()[3:], [(REVIEWER, 1, "changes_requested"), (DEVELOPER, 1, "rejected"),
                                              (DEVELOPER, 2, "accepted"), (REVIEWER, 1, "accepted")])

    def test_limit_covers_every_role_of_the_task(self):
        self.recoveries = 1
        self.assertStops("limite de 1", FULL[:3] + [DEVELOPER], developer=[self.returning("0"), self.returning("1")])
        self.assertStops("limite de 1", [PLANNER] + FULL[:3], developer=[self.returning("0")],
                         technical_planner=[lambda: self.plan(criteria=[])])

    def test_repeated_failure_stops_and_preserves_the_state(self):
        self.backlog("T001 | TODO | — | somar | total soma a lista", "T002 | TODO | T001 | outra | aceite")
        for attempts in (["0", "0"], ["0", "1", "0"]):
            with self.subTest(attempts=attempts):
                self.sessions.clear()
                start = self.git("rev-parse", "HEAD")
                with self.assertRaisesRegex(RuntimeError, "sem progresso.*Gate unit falhou"):
                    self.run_task(developer=[self.returning(value) for value in attempts])
                self.assertEqual(self.roles(), FULL[:2] + [DEVELOPER] * len(attempts))
                self.assertEqual(self.git("rev-list", "--count", f"{start}..HEAD"), str(len(self.sessions)))
                self.assertEqual(self.git("status", "--porcelain"), "")
                self.assertIn("| T001 | IN_PROGRESS |", self.read(BACKLOG))
                self.assertIn("| T002 | TODO |", self.read(BACKLOG))
                self.git("reset", "-q", "--hard", start)

    def test_progress_is_judged_by_the_normalized_output(self):
        result, _ = self.run_task(developer=[self.returning(value) for value in ("0", "1", "2", "sum(values)")])
        self.assertEqual((result, self.roles()), (0, FULL[:2] + [DEVELOPER] * 4 + [REVIEWER]))
        self.git("reset", "-q", "--hard", self.sessions[0]["before"])
        noise = "print(tempfile.TemporaryDirectory().name, f'{random.random():.6f}s', object())"
        self.assertStops("sem progresso", FULL[:3] + [DEVELOPER], developer=[self.returning(noise)] * 2)

    def test_recovery_keeps_undeclared_test_changes_visible(self):
        declared = [{"path": RED_TEST, "reason": "contrato revisto"}]
        self.assertStops(f"sem progresso.*{RED_TEST}", FULL[:3] + [DEVELOPER], developer=[self.weaken])
        self.sessions.clear()
        result, _ = self.run_task(
            developer=[self.weaken, lambda: self.implement(test_changes=declared)],
            reviewer=[lambda: self.review(test_changes=[{"path": RED_TEST, "approved": True, "reason": "avaliado"}])])
        self.assertEqual((result, self.roles()), (0, TWICE[DEVELOPER]))
        self.assertIn(f"Testes existentes alterados pelo papel: {RED_TEST}", self.sessions[3]["prompt"])
        self.assertIn(f"Testes existentes alterados: {RED_TEST}", self.sessions[-1]["prompt"])

    def test_rewriting_the_handoff_does_not_hide_a_test_changed_by_the_refused_session(self):
        self.assertStops(f"sem progresso.*Testes sem justificativa: {RED_TEST}", FULL[:3] + [DEVELOPER],
                         developer=[self.weaken, lambda: self.hand(DEVELOPER)])

    def test_divergent_declaration_is_recovered_with_only_a_new_handoff(self):
        def tester():
            self.red()
            self.replace(OLD_TEST, "'flexus'", "product.NAME")

        self.recoveries = 1
        for role, action, path in ((TESTER, tester, OLD_TEST), (DEVELOPER, self.weaken, RED_TEST)):
            with self.subTest(role=role):
                self.sessions.clear()
                start = self.git("rev-parse", "HEAD")
                result, _ = self.run_task(**{role: [action, lambda: self.hand(role, test_changes=declare(path))],
                                             REVIEWER: [lambda: self.review(test_changes=judge(path))]})
                self.assertEqual((result, self.roles()), (0, TWICE[role]))
                index = FULL.index(role)
                refused, recovered, following = self.sessions[index:index + 3]
                self.assertEqual(self.git("diff", "--name-status", recovered["before"], following["before"]),
                                 f"A\t{recovered['handoff']}")
                self.assertEqual(self.git("cat-file", "-t", f"HEAD:{refused['handoff']}"), "blob")
                # The recovery keeps the initial commit of the stage, and the prompt has it once.
                for session in (index, index + 1):
                    self.assertEqual(self.fields("Commit inicial do papel", session), [refused["before"]])
                self.assertEqual(self.fields("Mudança em teste existente"), [
                    f"{path} · {role} · alteração · {refused['before']}..{following['before']} · {recovered['handoff']}"])
                self.git("reset", "-q", "--hard", start)

    def test_a_denied_permission_changes_neither_the_cause_nor_the_result(self):
        denied = Metrics(1.0, denials=1)

        def harness_error():
            self.implement()
            self.commit("feat(T001): parcial")
            error = HarnessError("sessão encerrada")
            error.metrics = denied
            raise error

        self.metrics, self.recoveries = {3: denied}, 0
        for developer, message, result in ((self.returning("0"), "Gate unit falhou", "rejected"),
                                           (harness_error, "sessão encerrada", "failed")):
            self.records = Telemetry()
            self.assertStops(message, FULL[:3], developer=[developer])
            self.assertEqual(self.results()[-1], (DEVELOPER, 1, result))
        self.metrics = {4: denied}
        self.sessions.clear()
        self.assertEqual((self.run_task()[0], self.roles()), (0, FULL))

    def test_failures_outside_the_authorization_are_not_repeated(self):
        def outside():
            self.red()
            self.write("product.py", "alterado = True\n")

        def early():
            self.implement(evidence=["docs/evidence/ausente.md"])
            self.state("DONE")

        def idle():
            self.write("docs/PROGRESS.md", "sem plano\n")

        def broken():
            raise HarnessError("falha do harness")

        self.assertStops("fora do papel", FULL[:2], tester=[outside])
        self.assertStops("'DONE'", FULL[:3], developer=[early])
        self.assertStops("'TODO'", [PLANNER], technical_planner=[idle])
        self.assertStops("falha do harness", FULL[:3], developer=[broken])
        for review in (lambda: self.review(summary=""), lambda: self.state("DONE"),
                       lambda: self.review(test_changes=[{"path": RED_TEST, "approved": True, "reason": "x"}])):
            self.assertStops("4-reviewer.json", FULL, reviewer=[review])
        for gate, message in (({"id": "tool", "command": ["flexus-missing-tool"]}, "não iniciou"),
                              ({"id": "writer", "python": ["-c", "open('product.py', 'a').write('#')"]}, "alterou o projeto")):
            self.extra_gates = [gate]
            self.assertStops(message, FULL[:3])
        self.extra_gates = []
        self.after_commit = lambda: self.write("rascunho.txt", "x\n")
        self.assertStops("não commitadas", [PLANNER])
        (self.root / "rascunho.txt").unlink()

    def test_records_sum_sessions_by_role_without_free_text(self):
        temporary = tempfile.TemporaryDirectory(prefix="flexus-records-")
        self.addCleanup(temporary.cleanup)
        directory = Path(temporary.name)
        self.records = Telemetry(directory / "runs")
        self.metrics = {3: Metrics(2.0, 10, 4, 2, 0.5, 0), 4: Metrics(3.0, 20, None, 3)}
        _, output = self.run_task(developer=[self.returning("0")])
        path, = (directory / "runs").glob("*.jsonl")
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)
        records = self.identities(path)
        for record in records:
            self.assertEqual(set(record), {"version", "cycle", "task", "role", "stage", "session", "session_id", "attempt",
                                           "harness", "alias", "model", "observed_model", "effort", "applied_effort",
                                           "started_at", "ended_at", "duration_seconds", "input_tokens",
                                           "cached_input_tokens", "uncached_input_tokens", "cache_write_tokens",
                                           "cache_read_tokens", "cache_write_5m_tokens", "cache_write_1h_tokens",
                                           "output_tokens", "cost_usd", "estimated_cost", "cost_difference", "denials", "models", "calls",
                                           "initial_context_tokens", "max_context_tokens", "incremental_divergence",
                                           "partial", "tool_output", "reads", "read_lines", "responses", "refusals", "result", "cause",
                                           "renews_at", "limit", "overage"})
            self.assertEqual(record["version"], "0.8.0")
        self.assertEqual([(item["role"], item["attempt"], item["result"]) for item in records],
                         [(PLANNER, 1, "accepted"), (TESTER, 1, "accepted"), (DEVELOPER, 1, "rejected"),
                          (DEVELOPER, 2, "accepted"), (REVIEWER, 1, "accepted")])
        self.assertEqual([item["stage"] for item in records], [1, 2, 3, 3, 4])
        self.assertEqual([item["session"] for item in records], [1, 2, 3, 4, 5])
        self.assertEqual((records[0]["input_tokens"], records[2]["input_tokens"], records[3]["cost_usd"]), (None, 10, None))
        self.assertIn("T001 · developer · sessões 2 · recuperações 1 · 5.0s · tokens de entrada 30 · "
                      "em cache 4 (1 de 2 sessões) · de saída 5 · recusas 0 (1 de 2 sessões) · "
                      "custo estimado US$ 0.5000 (1 de 2 sessões)\n", output)
        self.assertIn("T001 · technical_planner · sessões 1 · recuperações 0 · 1.0s\n", output)
        self.assertIn("T001 · total · sessões 5 · recuperações 1 · 8.0s", output)
        self.assertIn("Paradas que exigem uma pessoa: 0", output)
        self.assertIn(str(path), output)

    def test_summary_is_shown_when_the_cycle_stops(self):
        redirect = contextlib.redirect_stdout

        def wait():
            self.state("BLOCKED")
            self.replace(BACKLOG, "total soma a lista", "[AGUARDA_HUMANO] autorizar captura")

        temporary = tempfile.TemporaryDirectory(prefix="flexus-records-")
        self.addCleanup(temporary.cleanup)
        self.records = Telemetry(Path(temporary.name))
        output = io.StringIO()
        with patch("contextlib.redirect_stdout", lambda _: redirect(output)), self.assertRaises(RuntimeError):
            self.run_task(developer=[self.returning("0")] * 2)
        path, = Path(temporary.name).glob("*.jsonl")
        records = self.identities(path)
        self.assertEqual([(item["role"], item["result"]) for item in records][-1], (DEVELOPER, "rejected"))
        for record in records:
            self.assertEqual(set(record), set(telemetry.KEYS))
        self.assertIn("T001 · developer · sessões 2 · recuperações 1", output.getvalue())
        self.assertIn("Paradas que exigem uma pessoa: 1", output.getvalue())
        self.git("reset", "-q", "--hard", self.sessions[0]["before"])
        self.records = Telemetry()
        result, text = self.run_task(technical_planner=[wait])
        self.assertEqual((result, self.results()), (2, [(PLANNER, 1, "human_wait")]))
        self.assertIn("Paradas que exigem uma pessoa: 1", text)


class MaskTests(unittest.TestCase):
    def test_known_secrets_are_masked_and_common_text_is_kept(self):
        values = {"FLEXUS_TEST_TOKEN": "valor-ficticio-123", "FLEXUS_TEST_PASSWORD": "valor-ficticio-123-longo",
                  "FLEXUS_TEST_SECRET": "curto"}
        with patch.dict(os.environ, values):
            text = mask("a valor-ficticio-123 b valor-ficticio-123-longo c curto")
        self.assertEqual(text, f"a {MASK} b {MASK} c curto")
        fake = "Ab1" * 12
        for secret in (f"sk-ant-{fake}", f"ghp_{fake}", f"github_pat_{fake}", "AKIA" + "A1B2" * 4, f"eyJ{fake}.{fake}.{fake}",
                       f"-----BEGIN PRIVATE KEY-----\n{fake}\n-----END PRIVATE KEY-----"):
            self.assertEqual(mask(f"antes {secret} depois"), f"antes {MASK} depois")
        for text in (f"Authorization: Bearer {fake}", f"authorization: Basic {fake}", f"https://user:{fake}@example.invalid/x",
                     f'"api_key": "{fake}"', f"DB_PASSWORD={fake}"):
            self.assertNotIn(fake, mask(text))
        for text in ("tokens de entrada 17 · em cache 4", "Gate unit falhou com código 1.", "https://example.invalid/a:b",
                     "docs/handoffs/T001/3-developer.json", "AssertionError: 0 != 3"):
            self.assertEqual(mask(text), text)


class FingerprintTests(unittest.TestCase):
    def test_only_volatile_parts_are_ignored(self):
        def output(directory, duration, address, port, clock, cause):
            return (f"{clock} File \"{directory}/product/test.py\", line 3\n<object at {address}> 127.0.0.1:{port}\n"
                    f"AssertionError: {cause}\nRan 1 test in {duration}")

        first = output(f"{tempfile.gettempdir()}/flexus-a1", "0.012s", "0x10f", 5001, "10:00:01.25", "0 != 3")
        self.assertEqual(gates.fingerprint(first), gates.fingerprint(
            output(f"{tempfile.gettempdir()}/flexus-b2", "1.5 s", "0x2ac", 6002, "11:30:59.10", "0 != 3")))
        self.assertNotEqual(gates.fingerprint(first), gates.fingerprint(first.replace("0 != 3", "1 != 3")))
        self.assertNotEqual(gates.fingerprint(first), gates.fingerprint(first.replace("line 3", "line 4")))


if __name__ == "__main__":
    unittest.main()
