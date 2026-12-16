"""Rehearse the role flow with real Git, real gates and simulated harness sessions."""
import contextlib
import io
import json
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from flexus_config.configuration import ConfigError
from providers import HARNESSES, Agent
from providers.contract import Metrics, Session
from runner import cycle, gates
from runner import delivery
from runner.delivery import (HANDOFF_VERSION, MAX_CORRECTIONS, ROLES, TEST_FILE, Delivery, RecoverableError,
                             read_handoff)
from runner.state import Execution
from runner.telemetry import Telemetry

ROOT = Path(__file__).resolve().parents[2]
BACKLOG = "docs/TASKS.md"
RED_TEST = "tests/test_total.py"
OLD_TEST = "tests/test_name.py"
CAUSE = "AssertionError: 0 != 3"
PLANNER, TESTER, DEVELOPER, REVIEWER = ROLES
FULL = [PLANNER, TESTER, DEVELOPER, REVIEWER]
PLAN_LISTS = ("patterns", "constraints", "dependencies", "decisions", "test_strategy", "edge_cases", "invariants",
              "out_of_scope")
PLANNED = [{"path": path, "symbols": [], "reason": "entrega", "new": True}
           for path in ("product.py", RED_TEST, "docs/evidence/T001.md")]


def case(name, body):
    return (f"import unittest\nimport product\n\n\nclass {name}(unittest.TestCase):\n"
            f"    def test_{name.lower()}(self):\n        {body}\n")


def declare(*paths):
    return [{"path": path, "reason": "contrato revisto"} for path in paths]


def finding(name, severity="medium", **fields):
    return {"id": name, "severity": severity, "category": "implementation_defect", "origin": "implementation",
            "criterion": "C1", "file": "product.py", "problem": "caso vazio", "correction": "tratar",
            "cause": {"description": "soma ignora a lista vazia", "basis": "confirmed"}, **fields}


def judge(*paths):
    return [{"path": path, "approved": True, "reason": "avaliado"} for path in paths]


class DeliveryCase(unittest.TestCase):
    """Fixture shared with the recovery tests. It has no test of its own."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="flexus-delivery-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.git("init", "-qb", "main")
        # Detached maintenance can write to .git while the temporary directory is removed.
        for key, value in (("user.name", "Flexus Test"), ("user.email", "flexus@example.invalid"),
                           ("commit.gpgsign", "false"), ("maintenance.auto", "false")):
            self.git("config", key, value)
        self.write("product.py", "NAME = 'flexus'\n\n\ndef total(values):\n    return 0\n")
        self.write(OLD_TEST, case("Name", "self.assertEqual(product.NAME, 'flexus')"))
        self.write("docs/PROGRESS.md", "estado\n")
        self.backlog("T001 | TODO | — | somar valores | total soma a lista")
        self.sessions = []
        self.overrides = {}
        self.recoveries = 0
        self.records = Telemetry()
        self.execution = Execution()
        self.metrics = {}
        self.overage = {}
        self.allow_overage = False
        self.extra_gates = []
        self.before_action = lambda: None
        self.after_commit = lambda: None

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True, check=True).stdout.strip()

    def read(self, path):
        return (self.root / path).read_text(encoding="utf-8")

    def write(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def replace(self, path, old, new):
        self.assertIn(old, self.read(path))
        self.write(path, self.read(path).replace(old, new))

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-qm", message)

    def backlog(self, *rows):
        self.write(BACKLOG, "".join(f"| {row} |\n" for row in rows))
        self.commit("docs: backlog")

    def state(self, value):
        self.write(BACKLOG, re.sub(r"^(\| T001 \|) \w+", rf"\1 {value}", self.read(BACKLOG), flags=re.M))

    def hand(self, author, **fields):
        """Write the handoff at the path that the Runner requested. None removes a default field."""
        defaults = {
            PLANNER: {"criteria": [{"id": "C1", "criterion": "total soma a lista", "verification": RED_TEST}],
                      "steps": ["testar", "implementar"], "files": PLANNED,
                      **dict.fromkeys(PLAN_LISTS, [])},
            TESTER: {"red": {"gate": "unit", "test": "test_total", "cause": CAUSE},
                     "tests": [{"path": RED_TEST, "symbols": ["Total"], "criteria": ["C1"]}], "fixtures": [],
                     "limitations": []},
            DEVELOPER: {"summary": "total soma a lista", "evidence": ["docs/evidence/T001.md"], "decisions": [],
                        "deviations": [], "components": [{"path": "product.py", "symbols": ["total"]}],
                        "tests_added": []},
            REVIEWER: {"verdict": "approved", "summary": "aceite comprovado",
                       "criteria": [{"criterion": "C1", "status": "proven", "evidence": "docs/evidence/T001.md"}]},
        }[author]
        handoff = {"version": "0.3.0", "task": "T001", "role": author, **defaults, **fields}
        self.write(self.sessions[-1]["handoff"],
                   json.dumps({key: value for key, value in handoff.items() if value is not None}))

    def plan(self, **fields):
        self.state("IN_PROGRESS")
        self.hand(PLANNER, **fields)

    def red(self, **fields):
        self.write(RED_TEST, case("Total", "self.assertEqual(product.total([1, 2]), 3)"))
        self.hand(TESTER, **fields)

    def implement(self, **fields):
        self.state("IN_PROGRESS")
        self.write("product.py", self.read("product.py").replace("return 0", "return sum(values)"))
        self.write("docs/evidence/T001.md", "total comprovado\n")
        if "[Evidências]" not in self.read(BACKLOG):
            self.replace(BACKLOG, "total soma a lista |", "total soma a lista. [Evidências](evidence/T001.md) |")
        self.hand(DEVELOPER, **fields)

    def review(self, **fields):
        if fields.get("verdict", "approved") == "approved":
            self.state("DONE")
        if "previous_findings" not in fields:
            # By default each earlier finding persists when it is repeated and is resolved otherwise.
            line = re.search(r"^Achados da revisão anterior: (.*) · ", self.sessions[-1]["prompt"], re.M)
            repeated = {item["id"] for item in fields.get("findings") or ()}
            fields["previous_findings"] = [
                {"finding": name, "status": "persists" if name in repeated else "resolved", "reason": "conferido"}
                for name in (line[1].split(", ") if line else ())] or None
        self.hand(REVIEWER, **fields)

    def request_changes(self, *names, **fields):
        self.review(verdict="changes_requested", findings=[finding(name) for name in names], **fields)

    def run_task(self, *, resume=None, selected=None, limit=1, **overrides):
        """Run the cycle, or continue the recorded one. Each override lists the actions of the sessions of a role."""
        defaults = {PLANNER: self.plan, TESTER: self.red, DEVELOPER: self.implement, REVIEWER: self.review}
        pending = {role: list(actions) for role, actions in overrides.items()}
        catalog = gates.read_catalog(
            (ROOT / gates.METHODOLOGY_CATALOG).read_text(encoding="utf-8"), "metodologia", gates.METHODOLOGY
        ).joined(gates.read_catalog(json.dumps({"version": "0.1.0", "gates": [
            {"id": "unit", "python": ["-m", "unittest", "discover", "-s", "tests", "-v"]},
            {"id": "hint", "python": ["-c", "raise SystemExit(1)"], "mode": "diagnostic"},
            *self.extra_gates]}), "projeto", gates.PROJECT))
        # A resumed cycle keeps comparing with the commit where it began.
        start = resume["cycle"]["base"] if resume else self.git("rev-parse", "HEAD")
        context = gates.Context(self.root, start, frozenset())
        verified = [start]

        def check_gates(root):
            cycle.BASELINE["check_clean_git"](root)
            head = self.git("rev-parse", "HEAD")
            if head != verified[-1]:
                gates.conclude(gates.execute(context, "task", catalog, self.records.log,
                                             lambda result: self.records.gate("task", head, result)), "task")
                verified.append(head)

        def confirm_red(red):
            head = self.git("rev-parse", "HEAD")
            gates.confirm_failure(context, "task", catalog, red["gate"], (red["test"], red["cause"]), self.records.log,
                                  lambda result, confirmed: self.records.red("task", head, result, confirmed))

        def make_prompt(task, role, details):
            return "\n".join([f"Papel: {role}", *details])

        def launch(prompt, cwd, model, report, effort):
            role = re.search(r"^Papel: (\w+)$", prompt, re.M)[1]
            self.sessions.append({"role": role, "prompt": prompt, "model": model, "before": self.git("rev-parse", "HEAD"),
                                  "handoff": re.search(r"^Handoff a gravar: (\S+)$", prompt, re.M)[1]})
            report("started", f"session-{len(self.sessions)}")
            self.before_action()
            actions = pending.get(role)
            (actions.pop(0) if actions else defaults[role])()
            self.commit(f"feat(T001): {role}")
            self.after_commit()
            number = len(self.sessions)
            return Session(f"session-{number}", self.metrics.get(number, Metrics(1.0)), self.overage.get(number))

        harness = HARNESSES["claude-code"]
        agents = {role: Agent(harness, f"model-{role}") for role in ROLES}
        with patch.object(harness, "launch", launch, create=True), patch.object(harness, "check", create=True), \
                contextlib.redirect_stdout(io.StringIO()) as output, self.records, self.execution:
            result = cycle.run(self.root, limit, False, selected, check_clean_git=check_gates, execution=self.execution,
                               resume=resume, records=self.records,
                               delivery=Delivery(self.root, agents, make_prompt, check_gates, confirm_red,
                                                 recoveries=self.recoveries, allow_overage=self.allow_overage, records=self.records,
                                                 execution=self.execution))
        return result, output.getvalue()

    def roles(self):
        return [session["role"] for session in self.sessions]

    def fields(self, name, session=-1):
        """Values of every line of a prompt that starts with the given field."""
        return re.findall(rf"^{name}: (.*)$", self.sessions[session]["prompt"], re.M)

    def change(self, path, session, kind="alteração"):
        """The line that the review receives for a test changed by the session of the given index."""
        stage, following = self.sessions[session:session + 2]
        return f"{path} · {stage['role']} · {kind} · {stage['before']}..{following['before']} · {stage['handoff']}"

    def correct(self, **fields):
        """Answer R1 with a change of the product."""
        self.replace("product.py", "sum(values)", "sum(values or ())")
        self.hand(DEVELOPER, resolutions=[{"finding": "R1", "action": "trata vazio"}], **fields)

    def assertStops(self, message, roles, **overrides):
        """The cycle stops after the given sessions and never reports the task as delivered."""
        self.sessions.clear()
        start = self.git("rev-parse", "HEAD")
        with self.assertRaisesRegex((RuntimeError, ValueError), message):
            self.run_task(**overrides)
        self.assertEqual(self.roles(), roles)
        self.git("reset", "-q", "--hard", start)


class DeliveryTests(DeliveryCase):
    def test_plan_red_green_and_review_run_in_separate_sessions(self):
        result, output = self.run_task()
        self.assertEqual((result, self.roles()), (0, FULL))
        self.assertEqual([session["model"] for session in self.sessions], [f"model-{role}" for role in ROLES])
        self.assertIn("RED confirmado", output)
        self.assertIn("T001: DONE", output)
        developer, reviewer = self.sessions[2:]
        self.assertIn(CAUSE, developer["prompt"])
        self.assertIn("docs/handoffs/T001/2-tester.json", developer["prompt"])
        self.assertIn("docs/handoffs/T001/3-developer.json", reviewer["prompt"])
        self.assertIn(self.sessions[0]["before"], reviewer["prompt"])
        self.assertEqual(self.git("ls-files", "docs/handoffs").splitlines(), [
            f"docs/handoffs/T001/{number}-{role}.json" for number, role in enumerate(FULL, 1)])

    def test_red_must_fail_for_the_declared_cause(self):
        def passing():
            self.red()
            self.write(RED_TEST, case("Total", "self.assertEqual(product.total([]), 0)"))

        def broken():
            self.red()
            self.write(RED_TEST, "import missing_module\n")

        for tester, message in (
            (passing, "passou"),
            (broken, "causa esperada.*AssertionError"),
            (lambda: self.red(red={"gate": "unit", "test": "test_other", "cause": CAUSE}), "causa esperada.*test_other"),
            *((lambda gate=gate: self.red(red={"gate": gate, "test": "test_total", "cause": CAUSE}), f"{gate} não atende")
              for gate in ("unknown", "hint", "diff-check")),
        ):
            with self.subTest(message=message):
                self.assertStops(message, FULL[:2], tester=[tester])

    def test_missing_green_or_regression_stops_before_review(self):
        def unfinished():
            self.implement()
            self.write("product.py", self.read("product.py").replace("sum(values)", "0"))

        def regression():
            self.implement()
            self.replace("product.py", "'flexus'", "'outro'")

        for developer in (unfinished, regression):
            with self.subTest(developer=developer.__name__):
                self.assertStops("Gate unit falhou", FULL[:3], developer=[developer])

    def test_directed_correction_answers_findings_and_is_reviewed_again(self):
        def correct():
            self.replace("product.py", "sum(values)", "sum(values or ())")
            self.hand(DEVELOPER, resolutions=[{"finding": "R1", "action": "trata vazio"}])

        result, output = self.run_task(reviewer=[lambda: self.request_changes("R1")],
                                       developer=[self.implement, correct])
        self.assertEqual((result, self.roles()), (0, FULL + [DEVELOPER, REVIEWER]))
        self.assertIn("Correção dirigida: docs/handoffs/T001/4-reviewer.json", self.sessions[4]["prompt"])
        self.assertEqual(output.count("PASS           unit"), 3)

    def test_correction_must_answer_every_finding_and_keep_gates(self):
        def ignore():
            self.replace("product.py", "sum(values)", "sum(values or ())")
            self.hand(DEVELOPER, resolutions=[{"finding": "R1", "action": "trata vazio"}])

        def regress():
            self.replace("product.py", "sum(values)", "1")
            self.hand(DEVELOPER, resolutions=[{"finding": "R1", "action": "trata vazio"}])

        self.assertStops("R2", FULL + [DEVELOPER], reviewer=[lambda: self.request_changes("R1", "R2")],
                         developer=[self.implement, ignore])
        self.assertStops("Gate unit falhou", FULL + [DEVELOPER], reviewer=[lambda: self.request_changes("R1")],
                         developer=[self.implement, regress])

    def test_unapproved_review_stops_after_the_correction_limit(self):
        def correct():
            self.write("product.py", self.read("product.py") + "# ajuste\n")
            self.hand(DEVELOPER, resolutions=[{"finding": "R1", "action": "ajuste"}])

        self.assertStops("não aprovada", FULL + [DEVELOPER, REVIEWER] * MAX_CORRECTIONS,
                         reviewer=[lambda: self.request_changes("R1")] * (MAX_CORRECTIONS + 1),
                         developer=[self.implement] + [correct] * MAX_CORRECTIONS)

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
                   **({"findings": [finding("R1")]} if verdict != "approved" else {}), **fields}
        return read_handoff(json.dumps(handoff), REVIEWER, "T001", "parecer")

    def test_each_finding_field_is_required_and_listed(self):
        for field in ("severity", "category", "origin", "criterion", "correction", "cause"):
            item = finding("R1")
            del item[field]
            with self.subTest(missing=field), self.assertRaisesRegex(ConfigError, f"ausente: {field}"):
                self.reviewed(findings=[item])
        with self.assertRaisesRegex(ConfigError, "ausente: basis"):
            self.reviewed(findings=[finding("R1", cause={"description": "sem base"})])
        for field, value in (("severity", "critical"), ("category", "style"), ("origin", "review"),
                             ("cause", {"description": "x", "basis": "guess"}), ("criterion", "R1")):
            with self.subTest(field=field), self.assertRaisesRegex(ConfigError, f"findings.0.{field}"):
                self.reviewed(findings=[finding("R1", **{field: value})])
        with self.assertRaisesRegex(ConfigError, "findings repete"):
            self.reviewed(findings=[finding("R1"), finding("R1")])

    def test_categories_distinguish_the_kinds_of_finding(self):
        categories = ("missing_coverage", "defective_test", "regression", "implementation_defect", "unproven_acceptance")
        schema = json.loads((ROOT / "schemas/handoff-0.2.0.schema.json").read_text(encoding="utf-8"))
        self.assertLessEqual(set(categories), set(
            schema["$defs"][REVIEWER]["properties"]["findings"]["items"]["properties"]["category"]["enum"]))
        for category in categories:
            self.assertEqual(self.reviewed(findings=[finding("R1", category=category)])["findings"][0]["category"],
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
        self.assertEqual(self.reviewed("approved", findings=[finding("R1", "note")])["verdict"], "approved")
        previous = [{"finding": "R1", "status": "persists", "reason": "segue"}]
        for fields in ({"criteria": [{**manual[0], "status": "not_proven"}]}, {"findings": [finding("R1")]},
                       {"previous_findings": previous}):
            with self.subTest(fields=fields), self.assertRaises(ConfigError):
                self.reviewed("approved", **fields)
        with self.assertRaisesRegex(ConfigError, "findings"):
            self.reviewed(findings=[finding("R1", "note")])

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
                self.assertStops("1-technical_planner.json: uma sessão nova grava o handoff na versão 0.3.0", [PLANNER],
                                 **{PLANNER: [lambda: self.plan(version=version, files=["product.py"], **earlier, criteria=[
                                     {**criterion, "criterion": "total soma a lista", "verification": RED_TEST}])]})
        self.assertStops("4-reviewer.json: uma sessão nova", FULL, reviewer=[lambda: self.review(
            version="0.1.0", criteria=None)])
        with self.assertRaisesRegex(ConfigError, r"parecer.version: versão de handoff desconhecida; use 0.3.0"):
            self.reviewed(version="0.4.0")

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

    def test_justified_exception_skips_red_and_needs_a_verdict(self):
        planner = [lambda: self.plan(exception="mudança sem comportamento testável")]
        roles = [PLANNER, DEVELOPER, REVIEWER]
        self.assertStops("exceção", roles, **{PLANNER: list(planner)})
        self.assertStops("3-reviewer.json", roles, **{PLANNER: list(planner), REVIEWER: [
            lambda: self.review(exception={"approved": False, "reason": "há comportamento"})]})
        self.assertStops("1-technical_planner.json", [PLANNER], **{PLANNER: [lambda: self.plan(exception="")]})
        self.sessions.clear()
        result, _ = self.run_task(**{PLANNER: planner, REVIEWER: [
            lambda: self.review(exception={"approved": True, "reason": "procede"})]})
        self.assertEqual((result, self.roles()), (0, roles))
        self.assertIn("mudança sem comportamento testável", self.sessions[-1]["prompt"])

    def test_trivial_task_keeps_gates_and_review_only(self):
        self.backlog("T001 | TODO | — | corrigir texto | [TRIVIAL] só texto. total soma a lista")
        accepted = {"approved": True, "reason": "procede"}
        self.assertStops("exceção", [DEVELOPER, REVIEWER])
        self.sessions.clear()
        result, output = self.run_task(reviewer=[lambda: self.review(exception=accepted)])
        self.assertEqual((result, self.roles()), (0, [DEVELOPER, REVIEWER]))
        self.assertIn("PASS           unit", output)

    def test_session_cannot_mark_a_task_as_trivial(self):
        self.backlog("T001 | TODO | — | somar | total soma a lista", "T002 | TODO | T001 | outra | aceite")

        def simplify():
            self.implement()
            self.replace(BACKLOG, "outra | aceite", "outra | [TRIVIAL] simples")

        self.assertStops("T002.*TRIVIAL", FULL, developer=[simplify])

    def test_roles_cannot_change_files_outside_their_scope(self):
        def also(action, path):
            def session():
                action()
                self.write(path, "alterado = True\n")
            return session

        plan = "docs/handoffs/T001/1-technical_planner.json"
        for role, action, path in ((PLANNER, self.plan, "product.py"), (TESTER, self.red, "product.py"), (TESTER, self.red, "docs/history/progress/T001.md"),
                                   (DEVELOPER, self.implement, plan), (REVIEWER, self.review, "product.py"),
                                   (REVIEWER, self.review, RED_TEST)):
            with self.subTest(role=role, path=path):
                self.assertStops(f"{role}.*{re.escape(path)}", FULL[:FULL.index(role) + 1], **{role: [also(action, path)]})

    def test_reviewer_archives_only_its_own_finished_section(self):
        self.write("docs/PROGRESS.md", "# Estado\n\n## T001\n\nfeito\n")
        self.commit("docs: progresso")

        def archive():
            self.write("docs/history/progress/T001.md", "## T001\n\nfeito\n")
            self.write("docs/PROGRESS.md", "# Estado\n")
            self.review()

        result, _ = self.run_task(reviewer=[archive])
        self.assertEqual((result, self.roles()), (0, FULL))
        self.assertEqual(self.git("ls-files", "docs/history").splitlines(), ["docs/history/progress/T001.md"])

    def test_reviewer_cannot_archive_another_task_or_other_history(self):
        def archive(path):
            def session():
                self.review()
                self.write(path, "## T002\n")
            return session

        for path in ("docs/history/progress/T002.md", "docs/history/outro.md"):
            with self.subTest(path=path):
                self.assertStops(f"reviewer.*{re.escape(path)}", FULL, reviewer=[archive(path)])

    def test_only_an_approving_reviewer_concludes_the_task(self):
        def early():
            self.implement()
            self.state("DONE")

        def contradictory():
            self.request_changes("R1")
            self.state("DONE")

        def unmarked():
            self.review()
            self.state("IN_PROGRESS")

        def failed():
            self.hand(DEVELOPER)
            self.state("BLOCKED")

        self.assertStops("'DONE'", FULL[:3], developer=[early])
        self.assertStops("'BLOCKED'", FULL[:3], developer=[failed])
        for reviewer, message in ((contradictory, "'DONE'"), (unmarked, "'IN_PROGRESS'")):
            self.assertStops(message, FULL, reviewer=[reviewer])

    def test_invalid_handoffs_stop_the_flow(self):
        def missing():
            self.state("IN_PROGRESS")

        def malformed():
            self.plan()
            self.write(self.sessions[-1]["handoff"], '{"version": "0.1.0", "version": "0.1.0"}')

        for planner in (missing, malformed, lambda: self.plan(task="T002"), lambda: self.plan(role=TESTER),
                        lambda: self.plan(criteria=[]), lambda: self.plan(extra=1), lambda: self.plan(version="9")):
            self.assertStops("1-technical_planner.json", [PLANNER], **{PLANNER: [planner]})
        for evidence in (["docs/evidence/ausente.md"], ["../fora.md"], []):
            self.assertStops("3-developer.json", FULL[:3], developer=[lambda: self.implement(evidence=evidence)])
        for reviewer in (lambda: self.review(verdict="changes_requested"),
                         lambda: self.review(findings=[finding("R1")])):
            self.assertStops("4-reviewer.json", FULL, reviewer=[reviewer])

    def test_handoff_of_an_earlier_attempt_is_not_reused(self):
        stale = "docs/handoffs/T001/1-technical_planner.json"
        self.sessions.append({"handoff": stale})
        self.hand(PLANNER)
        self.commit("docs: tentativa anterior")
        self.assertStops(f"não gravou {stale}", [PLANNER], **{PLANNER: [lambda: self.state("IN_PROGRESS")]})

    def test_human_wait_ends_the_flow_without_later_sessions(self):
        def wait(*_):
            self.state("BLOCKED")
            self.replace(BACKLOG, "total soma a lista", "[AGUARDA_HUMANO] autorizar captura")

        def wait_with_weaker_test():
            wait()
            self.write(OLD_TEST, case("Name", "pass"))

        self.assertStops("revisão.*" + OLD_TEST, FULL[:3], developer=[
            lambda: (wait_with_weaker_test(), (self.root / RED_TEST).unlink())])
        self.sessions.clear()
        result, output = self.run_task(**{PLANNER: [wait]})
        self.assertEqual((result, self.roles()), (2, [PLANNER]))
        self.assertIn("aguardam ação humana: T001", output)

    def test_test_files_are_recognized_across_stacks(self):
        for path in ("tests/runner/test_cycle.py", "src/sum.test.ts", "src/Sum.spec.tsx", "src/__tests__/sum.ts", "conftest.py",
                     "src/__snapshots__/sum.snap", "e2e/flow.ts", "native/Audio/Tests/AudioTests/MixerTests.swift",
                     "native/AudioTests/fixture.json", "test_sum.py"):
            self.assertTrue(TEST_FILE.search(path), path)
        for path in ("runner/delivery.py", "src/latest/index.ts", "src/contest.ts", "docs/evidence/T001.md", "src/testing.ts",
                     "src/attestation/key.ts"):
            self.assertFalse(TEST_FILE.search(path), path)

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
        self.assertEqual(HANDOFF_VERSION, "0.3.0")
        self.assertLessEqual({"findings", "criteria", "previous_findings"}, fields[REVIEWER])
        self.assertLessEqual({"files", *PLAN_LISTS}, fields[PLANNER])
        self.assertLessEqual({"tests", "fixtures", "limitations"}, fields[TESTER])
        self.assertLessEqual({"decisions", "deviations", "components", "tests_added"}, fields[DEVELOPER])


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
