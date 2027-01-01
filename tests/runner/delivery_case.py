"""Fixture of the role flow with real Git, real gates and simulated harness sessions. It holds no test."""
import contextlib
import io
import json
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from providers import HARNESSES, Agent
from providers.contract import Metrics, Session
from runner.cycle import cycle
from runner.delivery.delivery import HANDOFF_VERSION, ROLES, Delivery
from runner.gates import gates
from runner.machine.state import Execution
from runner.records.telemetry import Telemetry

ROOT = Path(__file__).resolve().parents[2]
BACKLOG = "docs/TASKS.md"
RED_TEST = "tests/test_total.py"
OLD_TEST = "tests/test_name.py"
CAUSE = "AssertionError: 0 != 3"
PLANNER, TESTER, DEVELOPER, REVIEWER = ROLES
FULL = [PLANNER, TESTER, DEVELOPER, REVIEWER]
SECOND = "second_reviewer"
PLAN_LISTS = ("patterns", "constraints", "dependencies", "decisions", "test_strategy", "edge_cases", "invariants",
              "out_of_scope")
PLANNED = [{"path": path, "symbols": [], "reason": "entrega", "new": True, "responsibility": "entrega", "used_by": "teste"}
           for path in ("product.py", RED_TEST, "docs/evidence/T001.md")]


def case(name, body):
    return (f"import unittest\nimport product\n\n\nclass {name}(unittest.TestCase):\n"
            f"    def test_{name.lower()}(self):\n        {body}\n")


def declare(*paths):
    return [{"path": path, "reason": "contrato revisto"} for path in paths]


def finding(name, severity="high", **fields):
    consequence = {"consequence": "a soma falha para o usuário"} if severity == "high" else {}
    return {"id": name, "severity": severity, "category": "implementation_defect", "origin": "implementation",
            "criterion": "C1", "file": "product.py", "problem": "caso vazio", "correction": "tratar",
            "cause": {"description": "soma ignora a lista vazia", "basis": "confirmed"}, **consequence, **fields}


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
        self.feature_check = False
        self.agents_of = None
        self.unnoticed = None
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
        handoff = {"version": HANDOFF_VERSION, "task": "T001", "role": author, **defaults, **fields}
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

    def approve_open(self):
        """The first review of a task with a second review approves and leaves the task IN_PROGRESS."""
        self.review()
        self.state("IN_PROGRESS")

    def request_changes(self, *names, **fields):
        self.review(verdict="changes_requested", findings=[finding(name) for name in names], **fields)

    def run_task(self, *, resume=None, selected=None, limit=1, agents=None, **overrides):
        """Run the cycle, or continue the recorded one. Each override lists the actions of the sessions of a role.
        agents replaces the agent of a role. The feature check is given to the Delivery only when self.feature_check is set,
        and self.agents_of, when set, gives the agents of each profile."""
        defaults = {PLANNER: self.plan, TESTER: self.red, DEVELOPER: self.implement, REVIEWER: self.review,
                    SECOND: self.review}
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

        def check_feature(root):
            head = self.git("rev-parse", "HEAD")
            gates.conclude(gates.execute(context, "feature", catalog, self.records.log,
                                         lambda result: self.records.gate("feature", head, result)), "feature")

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
        resolved = {role: Agent(harness, f"model-{role}") for role in (*ROLES, SECOND)}
        resolved.update(agents or {})
        options = {"check_feature": check_feature} if self.feature_check else {}
        if self.agents_of:
            options["agents_of"] = self.agents_of
        if self.unnoticed:
            options["unnoticed"] = self.unnoticed
        with patch.object(harness, "launch", launch, create=True), patch.object(harness, "check", create=True), \
                contextlib.redirect_stdout(io.StringIO()) as output, self.records, self.execution:
            result = cycle.run(self.root, limit, False, selected, check_clean_git=check_gates, execution=self.execution,
                               resume=resume, records=self.records,
                               delivery=Delivery(self.root, resolved, make_prompt, check_gates, confirm_red,
                                                 recoveries=self.recoveries, allow_overage=self.allow_overage, records=self.records,
                                                 execution=self.execution, **options))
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
