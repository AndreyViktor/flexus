"""Status of a cycle: what each session shows, what it leaves out and whether its document follows the schema."""
from datetime import datetime, timedelta, timezone
import importlib
import importlib.util
import json
from pathlib import Path

from jsonschema import Draft202012Validator

from delivery_case import DEVELOPER, PLANNER, REVIEWER, TESTER, DeliveryCase
from providers.contract import Metrics
from runner import state, telemetry
from runner.state import Execution
from runner.telemetry import Telemetry

SCHEMA = Path(__file__).resolve().parents[2] / "schemas" / "status-0.1.0.schema.json"
ROLES = (PLANNER, TESTER, DEVELOPER, REVIEWER)
MARKER = "marcador-do-agente-123"
# The recorded state needs the facts of the cycle and the agent of each role, as in test_state.
AGENTS = {role: {"harness": "claude-code", "model": f"model-{role}", "effort": None} for role in ROLES}
CYCLE = {"project": "/projeto", "branch": "main", "base": "a" * 40, "runtime": "b" * 40, "harness": "claude-code",
         "authorizations": {"recoveries": 2, "logs": False, "overage": False}}


class StatusTests(DeliveryCase):
    """Status read in the sessions of a simulated cycle, through the module of the planned behavior."""

    def setUp(self):
        super().setUp()
        self.common = self.root / ".git"
        self.records = Telemetry(self.common / telemetry.DIRECTORY)
        self.execution = Execution(self.common / state.DIRECTORY, CYCLE, AGENTS)

    def module(self):
        """A missing module fails the test by its name, before any cycle starts."""
        self.assertIsNotNone(importlib.util.find_spec("runner.status"), "runner.status não existe")
        return importlib.import_module("runner.status")

    def observe(self, status, now):
        return status.snapshot(status.collect(self.common), now)

    def schema(self):
        return Draft202012Validator(json.loads(SCHEMA.read_text(encoding="utf-8")))

    def test_each_session_shows_its_stage_agent_tokens_and_gates(self):
        status = self.module()
        self.metrics = {1: Metrics(duration_seconds=2.0, input_tokens=17, output_tokens=2)}
        snapshots = []
        self.before_action = lambda: snapshots.append(self.observe(status, datetime.now(timezone.utc)))
        self.run_task()
        self.assertEqual(len(snapshots), len(ROLES))
        for role, snapshot in zip(ROLES, snapshots):
            text = status.text(snapshot)
            for value in (role, f"model-{role}", "claude-code"):
                self.assertIn(value, text)
                self.assertIn(value, json.dumps(snapshot))
        # The planner session has no agent effort configured and no session recorded yet.
        self.assertIn("padrão do harness", status.text(snapshots[0]))
        # Tokens of the finished planner session count in the tester session; the unit gate passed after the developer.
        self.assertIn("17", status.text(snapshots[1]))
        self.assertIn("unit", status.text(snapshots[3]))
        self.assertIn("PASS", status.text(snapshots[3]))

    def test_idle_cycle_warns_after_ten_minutes_and_never_shows_agent_text(self):
        status = self.module()
        self.records = Telemetry(self.common / telemetry.DIRECTORY, logs=True)
        seen = {}

        def planner_session():
            if "idle" in seen:
                return
            self.records.log("agente", MARKER)
            moment = datetime.now(timezone.utc)
            seen["quiet"] = self.observe(status, moment + timedelta(minutes=2))
            # Ten seconds over fifteen minutes keeps the rounding of the minutes unambiguous.
            seen["idle"] = self.observe(status, moment + timedelta(minutes=15, seconds=10))

        self.before_action = planner_session
        self.run_task()
        self.assertIn("sem atividade há 15 min", status.text(seen["idle"]))
        self.assertEqual(seen["idle"]["idle_minutes"], 15)
        self.assertNotIn("sem atividade", status.text(seen["quiet"]))
        for snapshot in seen.values():
            self.assertNotIn(MARKER, status.text(snapshot))
            self.assertNotIn(MARKER, json.dumps(snapshot))
        # The marker reached the log, so the check above is not empty.
        self.assertTrue(any(MARKER in path.read_text(encoding="utf-8")
                            for path in (self.common / telemetry.DIRECTORY).glob("*.log")))

    def test_missing_values_read_as_not_informed_and_default_effort_as_the_harness(self):
        status = self.module()
        seen = {}
        self.before_action = lambda: seen.setdefault("planner", self.observe(status, datetime.now(timezone.utc)))
        self.run_task()
        text = status.text(seen["planner"])
        self.assertIn("não informado", text)
        self.assertIn("padrão do harness", text)
        self.assertIn('"absent"', json.dumps(seen["planner"]))

    def test_every_snapshot_validates_against_the_schema(self):
        status = self.module()
        schema = self.schema()
        # Without any execution recorded, the document still follows the schema.
        schema.validate(status.snapshot(status.collect(self.root / "sem-execucao"), datetime.now(timezone.utc)))
        self.before_action = lambda: schema.validate(self.observe(status, datetime.now(timezone.utc)))
        self.run_task()

    def test_stopped_cycle_shows_its_cause(self):
        status = self.module()
        with self.assertRaises((RuntimeError, KeyboardInterrupt)):
            self.run_task(**{PLANNER: [lambda: self.state("IN_PROGRESS")]})
        self.assertIn("Causa: delivery", status.text(self.observe(status, datetime.now(timezone.utc))))

