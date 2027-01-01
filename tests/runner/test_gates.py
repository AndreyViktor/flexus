"""Exercise the shared gate executor with real Git repositories and real gate processes."""
import contextlib
from dataclasses import replace
import datetime
import io
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from runner.gates import gates
from runner.records.telemetry import MASK

ROOT = Path(__file__).resolve().parents[2]
CATALOG = "quality-gates/project.json"
BACKLOG = "docs/TASKS.md"
STAGES = ("task", "feature", "release")


def day(offset):
    return (datetime.date.today() + datetime.timedelta(days=offset)).isoformat()


def ignore_sigint():
    """Runs in the child before exec, as a launch in the background leaves SIGINT."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)


class GateTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="flexus-gates-")
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name).resolve()
        self.log = base / "log"
        self.bin = base / "bin"
        self.bin.mkdir()
        self.root = base / "project"
        self.root.mkdir()
        self.git("init", "-qb", "main")
        # Detached maintenance can write to .git while the temporary directory is removed.
        for key, value in (("user.name", "Flexus Test"), ("user.email", "flexus@example.invalid"),
                           ("commit.gpgsign", "false"), ("maintenance.auto", "false")):
            self.git("config", key, value)
        self.write(".gitignore", "out/\n")
        self.write(BACKLOG, "| T001 | TODO | — | first | evidence |\n")

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True, check=True).stdout.strip()

    def write(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def commit(self, message="chore: fixture"):
        self.git("add", ".")
        self.git("commit", "-qm", message)

    def gate(self, name, code="pass", **fields):
        """A gate that logs its execution before running the given code."""
        return {"id": name, "python": ["-c", f"open({str(self.log)!r}, 'a').write({name + chr(10)!r})\n{code}"], **fields}

    def catalog(self, *entries, exceptions=None):
        document = {"version": "0.1.0", "gates": list(entries)}
        if exceptions is not None:
            document["exceptions"] = exceptions
        self.write(CATALOG, json.dumps(document))

    def run_stage(self, stage="task", code=0, base="HEAD", catalog=CATALOG):
        """Return the output and the gates executed, in order."""
        self.log.write_text("")
        result = subprocess.run(
            [sys.executable, "-B", "-m", "runner.gates", "--project-dir", str(self.root), "--stage", stage,
             "--base", base, "--catalog", catalog],
            cwd=ROOT, capture_output=True, text=True, timeout=60,
            env=dict(os.environ, PATH=f"{self.bin}{os.pathsep}{os.environ['PATH']}"))
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, code, output)
        self.assertNotIn("Traceback", output)
        return output, self.log.read_text().splitlines()

    def assertResult(self, output, status, gate, reason=""):
        self.assertRegex(output, rf"(?m)^{status} +{gate} · .*{reason}")

    def test_each_stage_runs_methodology_and_project_gates(self):
        self.catalog(self.gate("always"), *(self.gate(f"only-{stage}", stages=[stage]) for stage in STAGES))
        self.commit()
        for stage in STAGES:
            with self.subTest(stage=stage):
                output, executed = self.run_stage(stage)
                # The gates run at the same time, so the log has no order.
                self.assertEqual(sorted(executed), sorted(["always", f"only-{stage}"]))
                self.assertResult(output, "PASS", "always", "projeto")
                self.assertResult(output, "PASS", "diff-check", "metodologia")
                other = "task" if stage != "task" else "release"
                self.assertResult(output, "NOT_APPLICABLE", f"only-{other}", f"fora da etapa {stage}")

    def test_required_failure_block_or_missing_evidence_prevents_conclusion(self):
        cases = {
            "fail": (self.gate("bad", "raise SystemExit(3)"), "FAIL", "código 3"),
            "absent tool": ({"id": "bad", "command": ["flexus-missing-tool"]}, "BLOCKED", "flexus-missing-tool"),
            "timeout": (self.gate("bad", "import time; time.sleep(30)", timeout=1), "FAIL", "limite de 1s"),
            "evidence": (self.gate("bad", evidence="out/report.json"), "BLOCKED", "evidência ausente: out/report.json"),
            "empty evidence": (self.gate("bad", "import pathlib; p = pathlib.Path('out'); p.mkdir(exist_ok=True); "
                                                "(p / 'empty').touch()", evidence="out/empty"),
                               "BLOCKED", "evidência ausente"),
        }
        for name, (entry, status, reason) in cases.items():
            for mode, code in (("required", 1), ("diagnostic", 0)):
                with self.subTest(case=name, mode=mode):
                    self.catalog({**entry, "mode": mode}, self.gate("later"))
                    self.commit()
                    output, executed = self.run_stage(code=code)
                    self.assertResult(output, status, "bad", reason)
                    # Remaining gates still report, so one run shows every problem.
                    self.assertIn("later", executed)

    def test_evidence_must_come_from_this_execution(self):
        self.write("out/report.json", "old")
        self.catalog(self.gate("report", evidence="out/report.json"))
        self.commit()
        self.assertResult(self.run_stage(code=1)[0], "BLOCKED", "report", "evidência ausente")
        self.catalog(self.gate("report", "open('out/report.json', 'w').write('new')", evidence="out/report.json"))
        self.commit()
        self.assertResult(self.run_stage()[0], "PASS", "report")

    def test_timeout_stops_descendants(self):
        marker = self.root.parent / "survived"
        child = f"import time; time.sleep(3); open({str(marker)!r}, 'w')"
        self.catalog(self.gate("slow", f"import subprocess, sys; subprocess.run([sys.executable, '-c', {child!r}])",
                               timeout=1))
        self.commit()
        self.run_stage(code=1)
        time.sleep(3)
        self.assertFalse(marker.exists())

    def test_failed_tests_are_named_masked_on_the_terminal_with_or_without_capture(self):
        # T104 C3: the terminal names the failed tests, masked as in the prompt, with no traceback or assertion text.
        secret = "segredoficticio789"
        failing = self.gate("bad", f"import sys\nsys.stderr.write('FAIL: test_{secret} (suite.Case)\\n"
                                   f"AssertionError: {secret} ausente\\n')\nraise SystemExit(1)")
        self.catalog(self.gate("good"), failing)
        self.commit()
        expected = rf"(?m)^Testes que falharam: test_{re.escape(MASK)} \(suite\.Case\)$"
        with patch.dict(os.environ, FLEXUS_TEST_TOKEN=secret):
            output, _ = self.run_stage(code=1)
            catalog = gates.read_catalog((self.root / CATALOG).read_text(), CATALOG, gates.PROJECT)
            terminal = io.StringIO()
            with contextlib.redirect_stdout(terminal), self.assertRaises(gates.GateFailure):
                gates.conclude(gates.execute(gates.Context(self.root, "HEAD", frozenset()), "task", catalog,
                                             lambda title, text: None), "task")
        for label, text in (("cli", output), ("capture", terminal.getvalue())):
            with self.subTest(run=label):
                # The raw output of a gate runs before the summary and stays as it is; the summary has no secret.
                summary = text[text.index("Resultados da etapa task:"):]
                self.assertRegex(summary, r"(?m)^FAIL +bad · [^\n]*\nTestes que falharam: ")
                self.assertRegex(summary, expected)
                self.assertEqual(text.count("Testes que falharam:"), 1)
                self.assertNotIn(secret, summary)
                self.assertNotIn("AssertionError", summary)
                self.assertNotIn("Traceback", summary)

    def test_profiles_decide_applicability_with_reason(self):
        self.write("tsconfig.json", "{}")
        self.catalog(self.gate("types", profiles=["typescript", "electron"]), self.gate("native", profiles=["swift"]))
        self.commit()
        output, executed = self.run_stage()
        self.assertEqual(executed, ["types"])
        self.assertResult(output, "NOT_APPLICABLE", "native", "swift")

    def test_delivery_cannot_drop_a_profile_of_the_base(self):
        self.write("tsconfig.json", "{}")
        self.write("native/core/Package.swift", "// swift\n")
        self.catalog(self.gate("types", profiles=["typescript"]), self.gate("native", profiles=["swift"]),
                     self.gate("react", profiles=["react"]))
        self.commit()
        self.write("flexus.yaml", "profiles: [react]\n")
        (self.root / "tsconfig.json").unlink()
        self.assertEqual(sorted(self.run_stage()[1]), sorted(["types", "native", "react"]))
        self.commit()
        self.assertEqual(self.run_stage()[1], ["react"])

    def test_stage_without_project_evidence_is_not_concluded(self):
        for entries in ((self.gate("native", profiles=["swift"]),), (self.gate("later", stages=["release"]),),
                        (self.gate("hint", mode="diagnostic"),)):
            self.catalog(*entries)
            self.commit()
            self.assertIn("nenhum gate obrigatório do projeto", self.run_stage(code=1)[0])

    def test_gates_of_the_base_survive_weaker_definitions(self):
        strict = self.gate("strict", "raise SystemExit(4)")
        self.catalog(strict, self.gate("other"))
        self.commit()
        for name, entries in {
            "removed": (self.gate("other"),),
            "diagnostic": ({**strict, "mode": "diagnostic"}, self.gate("other")),
            "other command": (self.gate("strict"), self.gate("other")),
            "other stage": ({**strict, "stages": ["release"]}, self.gate("other")),
        }.items():
            with self.subTest(name):
                self.catalog(*entries)
                output, executed = self.run_stage(code=1)
                self.assertResult(output, "FAIL", "strict", "código 4")
                self.assertEqual(output.count("definição proposta"), name != "removed")
                self.assertEqual(executed.count("other"), 1)
        (self.root / CATALOG).unlink()
        self.assertIn(CATALOG, self.run_stage(code=1)[0])

    def test_exception_is_adopted_from_base_and_never_hides_the_gate(self):
        entry = self.gate("flaky", "raise SystemExit(5)", exceptions="allowed")
        waiver = {"gate": "flaky", "reason": "fornecedor fora do ar", "expires": day(0)}
        self.catalog(entry)
        self.commit()
        self.catalog(entry, exceptions=[waiver])
        self.assertResult(self.run_stage(code=1)[0], "FAIL", "flaky")
        self.commit()
        output, executed = self.run_stage()
        self.assertEqual(executed, ["flaky"])
        self.assertResult(output, "FAIL", "flaky", f"exceção até {day(0)}: fornecedor fora do ar")
        self.catalog(entry, exceptions=[{**waiver, "expires": day(-1)}])
        self.commit()
        self.assertIn("exceção vencida", self.run_stage(code=1)[0])

    def test_deduplication_shares_identical_executions_only(self):
        shared = self.gate("shared", "raise SystemExit(6)")
        self.catalog({**shared, "id": "diagnostic", "mode": "diagnostic"}, {**shared, "id": "required"},
                     {**shared, "id": "limited", "timeout": 60}, {**shared, "id": "native", "profiles": ["swift"]})
        self.commit()
        output, executed = self.run_stage(code=1)
        self.assertEqual(executed, ["shared", "shared"])
        for name in ("diagnostic", "required", "limited"):
            self.assertResult(output, "FAIL", name, "código 6")
        self.assertResult(output, "FAIL", "required", "mesma execução de diagnostic")
        self.assertIn("Gate required falhou", output)

    def test_legacy_verify_keeps_every_check_beside_its_components(self):
        checks = ("lint", "format", "types", "vitest", "python", "build")
        npm = self.bin / "npm"
        npm.write_text(f"""#!{sys.executable}
import os, sys
names = {checks!r} if sys.argv[2] == "verify" else (sys.argv[2],)
with open({str(self.log)!r}, "a") as log:
    for name in names:
        print(name, file=log)
        if os.path.exists("out/break-" + name):
            sys.exit(1)
""")
        npm.chmod(0o700)
        self.catalog({"id": "lint", "command": ["npm", "run", "lint"], "stages": ["task"]},
                     {"id": "verify", "command": ["npm", "run", "verify"]},
                     {"id": "verify-ci", "command": ["npm", "run", "verify"], "stages": ["release"]})
        self.commit()
        # lint and verify run at the same time, so their lines interleave in the log.
        self.assertEqual(sorted(self.run_stage("task")[1]), sorted(["lint", *checks]))
        for stage in ("feature", "release"):
            self.assertEqual(self.run_stage(stage)[1], list(checks))
        for check in checks:
            with self.subTest(check):
                self.write(f"out/break-{check}", "")
                self.assertResult(self.run_stage("release", code=1)[0], "FAIL", "verify")
                (self.root / f"out/break-{check}").unlink()

    def test_finished_task_needs_evidence_in_the_project(self):
        self.catalog(self.gate("tests"))
        self.write(BACKLOG, "| T001 | TODO | — | first | x |\n| T002 | DONE | — | before the rule | x |\n")
        self.commit()
        for row, code in (("T001 | DONE | — | first | x", 1),
                          ("T001 | DONE | — | first | [Evidências](evidence/none.md)", 1),
                          ("T001 | DONE | — | first | [Evidências](../out/ignored.md)", 1),
                          ("T001 | DONE | — | first | [Evidências](../../outside.md)", 1),
                          ("T001 | DONE | — | first | [Evidências](evidence/T001.md)", 0),
                          ("T001 | DONE + ACEITE_PENDENTE | — | first | [AGUARDA_HUMANO] ouvir", 1),
                          ("T001 | BLOCKED | — | first | [AGUARDA_HUMANO] ouvir", 0)):
            with self.subTest(row=row):
                self.write("docs/evidence/T001.md", "ok\n")
                self.write("out/ignored.md", "ok\n")
                (self.root.parent / "outside.md").write_text("ok\n")
                self.write(BACKLOG, f"| {row} |\n| T002 | DONE | — | before the rule | x |\n")
                output, _ = self.run_stage(code=code)
                self.assertResult(output, "FAIL" if code else "PASS", "task-evidence", "T001" if code else "")
                self.assertNotIn("T002", output)

    def test_whitespace_errors_since_the_base_are_refused(self):
        self.catalog(self.gate("tests"))
        self.write("old.txt", "legacy  \n")
        self.commit()
        self.run_stage()
        self.write("old.txt", "legacy  \nnew  \n")
        output, _ = self.run_stage(code=1)
        self.assertResult(output, "FAIL", "diff-check")
        self.assertIn("old.txt:2", output)

    def test_gate_that_changes_the_project_discards_the_run(self):
        self.catalog(self.gate("format", "open('docs/TASKS.md', 'a').write('x')", mode="diagnostic"), self.gate("later"))
        self.commit()
        output, executed = self.run_stage(code=1)
        # The tree is compared after the whole round, which names every gate that ran.
        self.assertRegex(output, r"format, later alterou o projeto")
        self.assertEqual(sorted(executed), ["format", "later"])
        self.assertNotIn("PASS", output)

    def test_integrated_stages_require_a_commit(self):
        self.catalog(self.gate("tests"))
        self.commit()
        self.write("draft.txt", "x\n")
        self.run_stage("task")
        for stage in ("feature", "release"):
            output, executed = self.run_stage(stage, code=1)
            self.assertIn("alterações locais", output)
            self.assertEqual(executed, [])

    def test_contract_rejects_ambiguous_catalogs(self):
        valid = {"id": "x", "command": ["true"]}
        waiver = {"gate": "x", "reason": "r", "expires": day(1)}
        invalid = [
            [], {}, {"version": "0.1.0", "gates": []}, {"version": "0.2.0", "gates": [valid]},
            [{"id": "x", "python": ["-c", ""], "mode": "diagnostic"}], [valid],
            *({"version": "0.1.0", "gates": [entry]} for entry in (
                {"id": "x"}, {**valid, "python": ["-c", ""]}, {**valid, "mode": "optional"}, {**valid, "command": "true"},
                {**valid, "command": []}, {**valid, "stages": []}, {**valid, "stages": ["deploy"]},
                {**valid, "profiles": []}, {**valid, "timeout": 0}, {**valid, "timeout": True},
                {**valid, "evidence": "/tmp/x"}, {**valid, "evidence": "../x"}, {**valid, "verifier": "unknown"},
                {**valid, "covers": ["lint"]}, {**valid, "id": "X Y"})),
            {"version": "0.1.0", "gates": [valid, {**valid, "command": ["false"]}]},
            *({"version": "0.1.0", "gates": [{**valid, "exceptions": "allowed"}], "exceptions": entries} for entries in (
                [{**waiver, "gate": "y"}], [waiver, waiver], [{**waiver, "expires": "2026-02-30"}],
                [{**waiver, "reason": " "}], [{"gate": "x", "reason": "r"}])),
            {"version": "0.1.0", "gates": [valid], "exceptions": [waiver]},
        ]
        for document in invalid:
            with self.subTest(document=document), self.assertRaisesRegex(ValueError, "catalog.json"):
                gates.read_catalog(json.dumps(document), "catalog.json", gates.PROJECT)
        with self.assertRaisesRegex(ValueError, "duplicadas"):
            gates.read_catalog('[{"id": "x", "id": "y", "python": ["-c", ""]}]', "catalog.json", gates.PROJECT)

    def test_progress_refuses_finished_sections(self):
        self.catalog({"id": "progress", "verifier": "progress"})
        self.write(BACKLOG, "| T001 | DONE | — | first | [Evidências](evidence/T001.md) |\n"
                            "| T002 | DONE + ACEITE_PENDENTE | — | second | [Evidências](evidence/T002.md) [AGUARDA_HUMANO] ouvir |\n"
                            "| T003 | IN_PROGRESS | — | third | x |\n")
        self.write("docs/evidence/T001.md", "ok\n")
        self.write("docs/evidence/T002.md", "ok\n")
        self.write("docs/PROGRESS.md", "# Estado\n\n## T001\n\nfeito\n\n## Situação de T002\n\nfeito\n")
        self.commit()
        output, _ = self.run_stage(code=1)
        self.assertResult(output, "FAIL", "progress", "T001")
        self.assertResult(output, "FAIL", "progress", "T002")
        self.write(BACKLOG, "| T001 | DONE | — | first | [Evidências](evidence/T001.md) |\n"
                            "| T003 | IN_PROGRESS | — | third | x |\n")
        self.write("docs/PROGRESS.md", "# Estado depois de T001\n\n## T003\n\nparte de T001\n\n### T001\n\nx\n")
        self.commit()
        self.assertResult(self.run_stage()[0], "PASS", "progress")

    def test_progress_passes_without_the_file(self):
        self.catalog({"id": "progress", "verifier": "progress"})
        self.write(BACKLOG, "| T001 | DONE | — | first | [Evidências](evidence/T001.md) |\n")
        self.write("docs/evidence/T001.md", "ok\n")
        self.commit()
        self.assertResult(self.run_stage()[0], "PASS", "progress")

    def test_dogfood_catalog_requires_the_progress_check_in_task(self):
        catalog = gates.read_catalog((ROOT / "quality-gates/dogfood.json").read_text(encoding="utf-8"),
                                     "dogfood", gates.PROJECT)
        progress = [gate for gate in catalog.gates if gate.verifier == "progress"]
        self.assertEqual(len(progress), 1)
        self.assertEqual((progress[0].stages, progress[0].required), (("task",), True))

    def test_project_cannot_redefine_methodology_gate(self):
        self.catalog(self.gate("diff-check"), self.gate("tests"))
        self.commit()
        self.assertIn("diff-check", self.run_stage(code=1)[0])

    def test_pinned_dogfood_format_means_required_in_every_stage(self):
        self.write(CATALOG, json.dumps([self.gate("short", "raise SystemExit(7)")]))
        self.commit()
        for stage in STAGES:
            output, executed = self.run_stage(stage, code=1)
            self.assertEqual(executed, ["short"])
            self.assertResult(output, "FAIL", "short", "código 7")

    def test_results_report_duration_and_the_gate_they_reuse(self):
        self.commit()
        shared = self.gate("shared", "pass")
        catalog = gates.read_catalog(json.dumps({"version": "0.1.0", "gates": [
            shared, {**shared, "id": "reused"}, {**shared, "id": "release", "stages": ["release"]}]}), CATALOG,
            gates.PROJECT)
        context = gates.Context(self.root, "HEAD", frozenset())
        reported = []
        with contextlib.redirect_stdout(io.StringIO()):
            results = gates.execute(context, "task", catalog, report=reported.append)
        executed, reused, release = results
        self.assertEqual(reported, results)
        self.assertEqual((executed.status, executed.gate.id, executed.same_as), (gates.PASS, "shared", None))
        self.assertIsInstance(executed.duration, float)
        self.assertEqual((reused.status, reused.duration, reused.same_as), (gates.PASS, None, "shared"))
        self.assertEqual((release.status, release.duration, release.same_as),
                         (gates.NOT_APPLICABLE, None, None))

    def test_reported_results_carry_the_waiver_and_the_mode(self):
        self.commit()
        catalog = gates.read_catalog(json.dumps({"version": "0.1.0", "gates": [
            self.gate("flaky", "raise SystemExit(5)", exceptions="allowed"),
            self.gate("advisory", "raise SystemExit(6)", mode="diagnostic")],
            "exceptions": [{"gate": "flaky", "reason": "fornecedor fora do ar", "expires": day(1)}]}), CATALOG,
            gates.PROJECT)
        context = gates.Context(self.root, "HEAD", frozenset())
        reported = []
        with contextlib.redirect_stdout(io.StringIO()):
            gates.execute(context, "task", catalog, report=reported.append)
        self.assertEqual([(result.gate.id, result.status, result.excused, result.gate.required)
                          for result in reported],
                         [("flaky", gates.FAIL, True, True), ("advisory", gates.FAIL, False, False)])

    def test_red_reports_each_check_with_whether_it_was_confirmed(self):
        self.commit()
        catalog = gates.read_catalog(json.dumps({"version": "0.1.0", "gates": [
            self.gate("unit", "raise SystemExit('causa esperada')"), self.gate("passing", "pass")]}), CATALOG,
            gates.PROJECT)
        context = gates.Context(self.root, "HEAD", frozenset())
        reported = []

        def record(result, confirmed):
            reported.append((result.gate.id, result.status, isinstance(result.duration, float), confirmed))

        with contextlib.redirect_stdout(io.StringIO()):
            gates.confirm_failure(context, "task", catalog, "unit", ("causa esperada",), report=record)
            with self.assertRaisesRegex(gates.GateFailure, "não confirmado"):
                gates.confirm_failure(context, "task", catalog, "passing", ("causa esperada",), report=record)
        self.assertEqual(reported, [("unit", gates.FAIL, True, True), ("passing", gates.PASS, True, False)])

    def test_red_needs_a_binding_gate_that_leaves_the_project_unchanged(self):
        self.commit()
        failing = "raise SystemExit('causa esperada')"
        entries = [self.gate("unit", failing), self.gate("later", failing, stages=["release"]),
                   self.gate("swift", failing, profiles=["swift"]), self.gate("waived", failing, exceptions="allowed"),
                   self.gate("writer", f"open('docs/TASKS.md', 'a').write('x')\n{failing}"),
                   {"id": "absent", "command": ["flexus-missing-tool"]},
                   {"id": "whitespace", "verifier": "diff-check"}]
        catalog = gates.read_catalog(json.dumps({"version": "0.1.0", "gates": entries, "exceptions": [
            {"gate": "waived", "reason": "r", "expires": day(1)}]}), CATALOG, gates.PROJECT)
        context = gates.Context(self.root, "HEAD", frozenset())

        def confirm(name):
            with contextlib.redirect_stdout(io.StringIO()):
                gates.confirm_failure(context, "task", catalog, name, ("causa esperada",))

        confirm("unit")
        for name, message in (("later", "não atende"), ("swift", "não atende"), ("waived", "não atende"),
                              ("whitespace", "não atende"), ("absent", "não iniciou"), ("writer", "alterou o projeto")):
            with self.subTest(gate=name), self.assertRaisesRegex(gates.GateError, message):
                confirm(name)

    def test_only_correctable_failures_carry_the_fingerprint_of_the_output(self):
        self.write("old.txt", "x\n")
        self.commit()
        context = gates.Context(self.root, "HEAD", frozenset())
        failing = self.gate("unit", "print('detalhe'); raise SystemExit(3)")
        absent = {"id": "absent", "command": ["flexus-missing-tool"]}

        def conclude(*entries):
            catalog = gates.read_catalog(json.dumps({"version": "0.1.0", "gates": entries}), CATALOG, gates.PROJECT)
            received = []
            with contextlib.redirect_stdout(io.StringIO()) as output, self.assertRaises(gates.GateError) as raised:
                gates.conclude(gates.execute(context, "task", catalog, lambda *item: received.append(item)), "task")
            self.assertNotIn("detalhe", output.getvalue() + str(raised.exception))
            return raised.exception, received

        error, received = conclude(failing)
        self.assertIsInstance(error, gates.GateFailure)
        self.assertEqual(error.fingerprint, gates.fingerprint("detalhe\n"))
        self.assertEqual(received, [("Gate unit · task", "detalhe\n")])
        self.assertNotIsInstance(conclude(failing, absent)[0], gates.GateFailure)
        self.assertNotIsInstance(conclude({**failing, "stages": ["release"]})[0], gates.GateFailure)
        catalog = gates.read_catalog(json.dumps({"version": "0.1.0", "gates": [failing, absent]}), CATALOG, gates.PROJECT)
        for name, correctable in (("unit", True), ("absent", False), ("unknown", True)):
            with contextlib.redirect_stdout(io.StringIO()) as output, self.assertRaises(gates.GateError) as raised:
                gates.confirm_failure(context, "task", catalog, name, ("outra causa",), lambda *_: None)
            self.assertEqual(isinstance(raised.exception, gates.GateFailure), correctable, name)
            self.assertNotIn("detalhe", output.getvalue())
        self.write("old.txt", "segredo  \n")
        error, received = conclude({"id": "whitespace", "verifier": "diff-check"})
        self.assertIsInstance(error, gates.GateFailure)
        self.assertIn("old.txt:1", received[0][1])

    def test_tracking_only_changes_reuse_the_last_pass(self):
        # C1: when only tracking files changed since the PASS, the command does not run again.
        self.catalog(self.gate("always"))
        self.commit("feat: codigo")
        passed = self.git("rev-parse", "HEAD")
        self.write("docs/handoffs/T001/2-tester.json", "{}\n")
        self.commit("docs(T001): registrar handoff")
        self.log.write_text("")
        catalog = gates.read_catalog((self.root / CATALOG).read_text(encoding="utf-8"), CATALOG, gates.PROJECT)
        context = gates.Context(self.root, "HEAD", frozenset())
        with contextlib.redirect_stdout(io.StringIO()):
            results = gates.execute(context, "task", catalog, reuse=lambda: lambda gate: passed)
        self.assertEqual(self.log.read_text(), "")
        self.assertEqual((results[0].status, results[0].reused_from), (gates.PASS, passed))

    def test_gates_run_at_the_same_time_up_to_the_parallel_limit(self):
        # C1: two gates of 2 s with parallel 2 end before 3.5 s, and each one keeps its own result.
        self.commit()
        catalog = gates.Catalog(
            (gates.Gate("first", gates.PROJECT, command=(sys.executable, "-c", "import time; time.sleep(2); print('a')")),
             gates.Gate("second", gates.PROJECT, command=(sys.executable, "-c", "import time; time.sleep(2); print('b')"))),
            parallel=2)
        context = gates.Context(self.root, "HEAD", frozenset())
        started = time.monotonic()
        with contextlib.redirect_stdout(io.StringIO()):
            results = gates.execute(context, "task", catalog)
        self.assertLess(time.monotonic() - started, 3.5)
        self.assertEqual([(result.gate.id, result.status) for result in results],
                         [("first", gates.PASS), ("second", gates.PASS)])

    def test_parallel_1_runs_in_sequence(self):
        # C1: the limit of the catalog holds, so two gates of 2 s take at least 4 s.
        self.commit()
        sleep = (sys.executable, "-c", "import time; time.sleep(2)")
        catalog = gates.Catalog((gates.Gate("first", gates.PROJECT, command=sleep),
                                 gates.Gate("second", gates.PROJECT, command=(*sleep, "x"))), parallel=1)
        started = time.monotonic()
        with contextlib.redirect_stdout(io.StringIO()):
            gates.execute(gates.Context(self.root, "HEAD", frozenset()), "task", catalog)
        self.assertGreaterEqual(time.monotonic() - started, 4)

    def test_results_follow_the_catalog_when_an_earlier_gate_ends_later(self):
        # C1, C2 and C4: order of results, report, capture and terminal; separate outputs; one run per execution.
        self.commit()
        def writer(name, pause):
            return self.gate(name, f"import time\nfor i in range(3):\n print('{name}', i, flush=True); time.sleep({pause})")
        self.catalog(writer("a", 0.4), writer("b", 0.1), {**writer("a", 0.4), "id": "c"})
        catalog = gates.read_catalog((self.root / CATALOG).read_text(), CATALOG, gates.PROJECT)
        self.log.write_text("")
        reported, captured = [], []
        with contextlib.redirect_stdout(io.StringIO()):
            results = gates.execute(gates.Context(self.root, "HEAD", frozenset()), "task", catalog,
                                    lambda title, text: captured.append((title, text)), reported.append)
        self.assertEqual([result.gate.id for result in results], ["a", "b", "c"])
        self.assertEqual([result.gate.id for result in reported], ["a", "b", "c"])
        self.assertEqual([title for title, _ in captured], ["Gate a · task", "Gate b · task"])
        self.assertEqual([text for _, text in captured], ["a 0\na 1\na 2\n", "b 0\nb 1\nb 2\n"])
        self.assertEqual(sorted(self.log.read_text().splitlines()), ["a", "b"])
        self.assertEqual((results[2].status, results[2].same_as, results[2].started), (gates.PASS, "a", None))
        self.assertLessEqual(results[0].started, results[1].started + 1)
        self.assertLess(results[1].finished, results[0].finished)
        output, _ = self.run_stage()
        self.assertLess(output.index("a 2"), output.index("Gate b · task"))
        self.assertLess(output.index("Gate b · task"), output.index("b 0"))

    def test_catalog_refuses_an_invalid_parallel(self):
        for value in (0, 1.5, True):
            with self.subTest(value=value), self.assertRaises(gates.ConfigError):
                gates.read_catalog(json.dumps({"version": "0.1.0", "gates": [self.gate("a")], "parallel": value}),
                                   CATALOG, gates.PROJECT)
        self.assertEqual(gates.read_catalog(json.dumps({"version": "0.1.0", "gates": [self.gate("a")], "parallel": 3}),
                                            CATALOG, gates.PROJECT).parallel, 3)
        self.assertIsNone(gates.read_catalog(json.dumps([{"id": "a", "python": ["-c", "pass"]}]),
                                             CATALOG, gates.PROJECT).parallel)

    def test_tampering_by_a_later_gate_discards_an_earlier_one(self):
        # C2: nothing is reported when the round changed the tree.
        self.commit()
        self.catalog(self.gate("clean", "import time; time.sleep(1)"),
                     self.gate("writer", "open('docs/TASKS.md', 'a').write('x')"))
        catalog = gates.read_catalog((self.root / CATALOG).read_text(), CATALOG, gates.PROJECT)
        self.commit()
        self.log.write_text("")
        reported = []
        with contextlib.redirect_stdout(io.StringIO()), \
                self.assertRaisesRegex(gates.GateTampering, "alterou o projeto"):
            gates.execute(gates.Context(self.root, "HEAD", frozenset()), "task", catalog, report=reported.append)
        self.assertEqual(reported, [])
        self.assertEqual(sorted(self.log.read_text().splitlines()), ["clean", "writer"])

    def overrunning(self, *slow_runs, code="pass"):
        """A gate with a short limit that exceeds it in the given runs, and the round that executes it."""
        runs = self.root.parent / "runs"
        script = (f"import time; from pathlib import Path; log = Path({str(runs)!r}); log.open('a').write('run\\n'); "
                  f"time.sleep(30) if len(log.read_text().split()) in {set(slow_runs) or {0}!r} else None; {code}")
        if not self.git("for-each-ref"):
            self.commit()
        catalog = gates.Catalog((gates.Gate("slow", gates.PROJECT, (sys.executable, "-c", script), timeout=1),))
        return gates.Context(self.root, "HEAD", frozenset()), catalog, runs

    def test_an_overrun_is_repeated_once_and_never_becomes_a_pass(self):
        # T103 C4
        for slow, repeat, status, repeated, count in (((1,), True, gates.PASS, True, 2),
                                                      ((1, 2), True, gates.FAIL, True, 2),
                                                      ((1,), False, gates.FAIL, False, 1)):
            with self.subTest(slow=slow, repeat=repeat):
                (self.root.parent / "runs").unlink(missing_ok=True)
                context, catalog, runs = self.overrunning(*slow)
                seen = []
                with contextlib.redirect_stdout(io.StringIO()):
                    result, = gates.execute(context, "task", catalog, repeat=repeat,
                                            begun=seen.append, ended=lambda name, *_: seen.append(name))
                    self.assertEqual((result.status, result.repeated, len(runs.read_text().split()), seen),
                                     (status, repeated, count, ["slow", "slow"]))
                    if status == gates.PASS:
                        gates.conclude([result], "task")
                    else:
                        with self.assertRaises(gates.GateFailure) as raised:
                            gates.conclude([result], "task")
                        self.assertEqual(raised.exception.exceeded, repeated)

    def test_a_failure_by_code_is_not_repeated(self):
        context, catalog, runs = self.overrunning(code="raise SystemExit(1)")
        with contextlib.redirect_stdout(io.StringIO()):
            result, = gates.execute(context, "task", catalog, repeat=True)
        self.assertEqual((result.status, result.repeated, len(runs.read_text().split())), (gates.FAIL, False, 1))

    def test_the_red_of_a_resumption_is_repeated_after_an_overrun(self):
        context, catalog, runs = self.overrunning(1, code="print('cause'); raise SystemExit(1)")
        reports = []
        with contextlib.redirect_stdout(io.StringIO()):
            gates.confirm_failure(context, "task", catalog, "slow", ("cause",), repeat=True,
                                  report=lambda result, confirmed: reports.append((result.repeated, confirmed)))
        self.assertEqual(reports, [(False, False), (True, True)])

    def test_timeout_stops_only_its_gate(self):
        # C3: the other gate ends normally.
        marker = self.root.parent / "survived"
        child = f"import time; time.sleep(3); open({str(marker)!r}, 'w')"
        self.catalog(self.gate("slow", f"import subprocess, sys; subprocess.run([sys.executable, '-c', {child!r}])",
                               timeout=1), self.gate("quick", "import time; time.sleep(0.5)"))
        self.commit()
        output, _ = self.run_stage(code=1)
        self.assertResult(output, "FAIL", "slow", "limite de 1s")
        self.assertResult(output, "PASS", "quick")
        time.sleep(3)
        self.assertFalse(marker.exists())

    def test_signals_stop_every_running_gate(self):
        # C3: SIGINT and SIGTERM reach the process groups of all the gates. C1: SIGINT also does when the
        # runner was started with SIGINT ignored, as a background launch does.
        pids = [self.root.parent / f"pid-{name}" for name in ("one", "two")]
        def holder(path):
            child = "import time; time.sleep(30)"
            return (f"import subprocess, sys\nchild = subprocess.Popen([sys.executable, '-c', {child!r}])\n"
                    f"open({str(path)!r}, 'w').write(str(child.pid))\nchild.wait()")
        self.catalog(self.gate("one", holder(pids[0])), self.gate("two", holder(pids[1])))
        self.commit()
        for number, ignored in ((2, False), (15, False), (2, True)):
            with self.subTest(signal=number, sigint_ignored=ignored):
                for path in pids:
                    path.unlink(missing_ok=True)
                process = subprocess.Popen(
                    [sys.executable, "-B", "-m", "runner.gates", "--project-dir", str(self.root), "--stage", "task",
                     "--base", "HEAD", "--catalog", CATALOG], cwd=ROOT, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, preexec_fn=ignore_sigint if ignored else None)
                try:
                    deadline = time.monotonic() + 20
                    while not all(path.exists() and path.read_text() for path in pids) and time.monotonic() < deadline:
                        time.sleep(0.05)
                    process.send_signal(number)
                    self.assertNotEqual(process.wait(10), 0)
                    for path in pids:
                        pid = int(path.read_text())
                        for _ in range(50):
                            try:
                                os.kill(pid, 0)
                            except ProcessLookupError:
                                break
                            time.sleep(0.1)
                        else:
                            os.kill(pid, 9)
                            self.fail(f"filho {pid} sobreviveu ao sinal {number}")
                finally:
                    # Leave no process behind when the runner ignored the signal.
                    if process.poll() is None:
                        process.kill()
                    process.wait()
                    for path in pids:
                        if path.exists() and path.read_text():
                            with contextlib.suppress(ProcessLookupError):
                                os.kill(int(path.read_text()), 9)


    def test_opened_and_ended_tell_the_round_while_it_runs(self):
        # T072 C1 and C2: the reused gate is not announced, and each end comes in the order in which it happens.
        self.commit()
        self.catalog(self.gate("slow", "import time; time.sleep(1)"), self.gate("reused", "raise SystemExit(1)"),
                     self.gate("quick", "raise SystemExit(1)"))
        catalog = gates.read_catalog((self.root / CATALOG).read_text(), CATALOG, gates.PROJECT)
        self.commit()
        self.log.write_text("")
        opened, ended, order = [], [], []
        with contextlib.redirect_stdout(io.StringIO()):
            gates.execute(gates.Context(self.root, "HEAD", frozenset()), "task", catalog,
                          reuse=lambda: lambda gate: "a" * 40 if gate.id == "reused" else None,
                          opened=lambda names, reused: opened.append((names, reused)),
                          ended=lambda name, status, seconds, tests: ended.append((name, status)))
            self.assertEqual(opened, [(["slow", "quick"], [("reused", "a" * 40)])])
            self.assertEqual(ended, [("quick", gates.FAIL), ("slow", gates.PASS)])
            gates.execute(gates.Context(self.root, "HEAD", frozenset()), "task", catalog,
                          reuse=lambda: lambda gate: "a" * 40, opened=lambda *found: opened.append(found))
            self.assertEqual(len(opened), 1)
            gates.confirm_failure(gates.Context(self.root, "HEAD", frozenset()), "task", catalog, "quick", (),
                                  opened=lambda *found: opened.append(found))
            self.assertEqual(opened[-1], (["quick"], []))
            # T106 C1: with one gate at a time, each start comes only after the end of the one before.
            gates.execute(gates.Context(self.root, "HEAD", frozenset()), "task", replace(catalog, parallel=1),
                          reuse=lambda: lambda gate: "a" * 40 if gate.id == "reused" else None,
                          begun=lambda name: order.append(("begun", name)),
                          ended=lambda name, *_: order.append(("ended", name)))
        self.assertEqual(order, [("begun", "slow"), ("ended", "slow"), ("begun", "quick"), ("ended", "quick")])

if __name__ == "__main__":
    unittest.main()
