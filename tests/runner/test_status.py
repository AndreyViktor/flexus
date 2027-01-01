"""Status of a cycle: what each session shows, what it leaves out and whether its document follows the schema."""
from datetime import datetime, timedelta, timezone
import importlib
import importlib.util
import json
from pathlib import Path

from jsonschema import Draft202012Validator

from delivery_case import DEVELOPER, PLANNER, REVIEWER, TESTER, DeliveryCase
from providers.contract import Metrics
from runner.machine import state
from runner.machine.state import Execution
from runner.records import telemetry
from runner.records.telemetry import Telemetry

SCHEMA = Path(__file__).resolve().parents[2] / "schemas" / "status-0.5.0.schema.json"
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
        self.assertIsNotNone(importlib.util.find_spec("runner.records.status"), "runner.records.status não existe")
        return importlib.import_module("runner.records.status")

    def observe(self, status, now):
        return status.snapshot(status.collect(self.common), now)

    def schema(self):
        return Draft202012Validator(json.loads(SCHEMA.read_text(encoding="utf-8")))

    def started(self, status, seconds):
        """Read the inputs and a moment a fixed number of seconds after the start of the attempt."""
        inputs = status.collect(self.common)
        begun = datetime.strptime(inputs["execution"]["task"]["started_at"], state.MOMENT).replace(tzinfo=timezone.utc)
        return inputs, begun + timedelta(seconds=seconds)

    def test_each_session_shows_its_stage_agent_tokens_and_gates(self):
        status = self.module()
        self.metrics = {1: Metrics(duration_seconds=2.0, input_tokens=17, output_tokens=2)}
        snapshots = []

        def observe():
            inputs, now = self.started(status, 180)
            snapshots.append(status.snapshot(inputs, now))

        self.before_action = observe
        self.run_task()
        self.assertEqual(len(snapshots), len(ROLES))
        for index, (role, snapshot) in enumerate(zip(ROLES, snapshots)):
            execution, text = snapshot["execution"], status.text(snapshot)
            self.assertEqual((execution["role"], execution["stage"]), (role, role))
            self.assertEqual(execution["agent"]["model"], f"model-{role}")
            self.assertIn(f"Papel: {role} · claude-code · model-{role} ·", text)
            self.assertEqual(execution["stages"], {"done": list(ROLES[:index]), "remaining": list(ROLES[index:])})
            self.assertEqual(execution["recoveries"], {"used": 0, "left": 2, "limit": 2})
            self.assertIn("Recuperações: usadas 0 · restantes 2 · limite 2", text)
            self.assertEqual(execution["elapsed_seconds"], {"value": 180, "origin": "measured"})
            self.assertIn("Tempo desde o início da tentativa: 3 min", text)
        # The planner session has no agent effort configured and no session recorded yet.
        self.assertIn("esforço padrão do harness", status.text(snapshots[0]))
        # Tokens of the finished planner session count in the tester session; the unit gate passed after the developer.
        tokens = snapshots[1]["execution"]["tokens"]
        self.assertEqual(tokens["input_tokens"], {"value": 17, "origin": "harness"})
        self.assertEqual(tokens["output_tokens"], {"value": 2, "origin": "harness"})
        self.assertIn("input_tokens 17 · ", status.text(snapshots[1]))
        self.assertIn("unit PASS", status.text(snapshots[3]))

    def test_tokens_count_only_this_task_and_attempt_and_used_recoveries_show(self):
        status = self.module()
        self.metrics = {1: Metrics(duration_seconds=2.0, input_tokens=17, output_tokens=2)}
        seen = {}

        def tester_session():
            inputs, now = self.started(status, 0)
            if inputs["execution"]["task"]["stage"] == TESTER:
                seen["inputs"], seen["now"] = inputs, now

        self.before_action = tester_session
        self.run_task()
        inputs = seen["inputs"]
        record = next(record for record in inputs["records"] if record.get("input_tokens") == 17)
        # A record of another task in the same cycle and one of another attempt of this task stay out of the sum.
        start = next(event for event in inputs["events"] if event["event"] == "task_start")
        inputs["events"] += [{**start, "cycle": "outra-tentativa", "task_attempt": start["task_attempt"] + 1}]
        inputs["records"] += [{**record, "task": "T999", "input_tokens": 1000},
                              {**record, "cycle": "outra-tentativa", "input_tokens": 5000}]
        inputs["execution"]["task"]["recoveries_left"] = 1
        snapshot = status.snapshot(inputs, seen["now"])
        self.assertEqual(snapshot["execution"]["tokens"]["input_tokens"], {"value": 17, "origin": "harness"})
        self.assertEqual(snapshot["execution"]["recoveries"], {"used": 1, "left": 1, "limit": 2})
        self.assertIn("Recuperações: usadas 1 · restantes 1 · limite 2", status.text(snapshot))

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

    def test_the_initial_gates_of_the_first_task_show_the_reused_commit(self):
        # T101 C5: the gates of the initial commit have no task, and count only while its commit is the base.
        status = self.module()
        seen = {}

        def planner_session():
            if not seen:
                seen["inputs"], seen["now"] = self.started(status, 0)

        self.before_action = planner_session
        self.run_task()
        inputs = seen["inputs"]
        base = inputs["execution"]["task"]["base"]
        initial = {**inputs["events"][-1], "event": "gate", "task": None, "gate": "unit", "status": "PASS",
                   "commit": base, "reused_from": "c" * 40}
        inputs["events"] = [initial, *inputs["events"]]
        snapshot = status.snapshot(inputs, seen["now"])
        self.schema().validate(snapshot)
        self.assertEqual(snapshot["execution"]["gates"][0]["reused_from"], "c" * 40)
        self.assertIn("unit PASS reaproveitado de cccccccccccc", status.text(snapshot))
        # In the second task of the cycle, the base is another commit.
        inputs["execution"]["task"]["base"] = "d" * 40
        self.assertEqual(status.snapshot(inputs, seen["now"])["execution"]["gates"], [])

    def test_a_check_before_the_first_task_replaces_the_previous_execution(self):
        # T100 C2
        status = self.module()
        self.run_task()
        inputs = status.collect(self.common)
        updated = inputs["execution"]["updated_at"]
        inputs["events"] += [{"event": "cycle_start", "at": updated, "cycle": "z", "task": None,
                              "purpose": "implementation", "execution": "principal", "queue": None, "next": "T002",
                              "limit": 1, "runner": state.current_process()}]
        snapshot = status.snapshot(inputs, datetime.now(timezone.utc))
        self.schema().validate(snapshot)
        self.assertEqual((snapshot["execution"], snapshot["check"]["state"], snapshot["check"]["next"]),
                         (None, "running", "T002"))
        self.assertIn("Próxima tarefa: T002", status.text(snapshot))
        self.assertFalse(status.ended(snapshot))
        inputs["events"] += [{"event": "cycle_end", "at": updated, "cycle": "z", "task": None, "result": "stopped",
                              "code": None, "cause": "configuration"}]
        snapshot = status.snapshot(inputs, datetime.now(timezone.utc))
        self.schema().validate(snapshot)
        self.assertIn("nenhuma tarefa começou", status.text(snapshot))
        self.assertTrue(status.ended(snapshot))

    def test_an_open_round_shows_what_is_missing_until_another_event(self):
        # T072 C3
        status = self.module()
        seen = {}

        def planner_session():
            if not seen:
                seen["inputs"], seen["now"] = self.started(status, 0)

        self.before_action = planner_session
        self.run_task()
        inputs = seen["inputs"]
        last = inputs["events"][-1]
        opening = {**last, "event": "gates_open", "at": seen["now"].strftime(state.MOMENT), "gate_stage": "task",
                   "commit": "a" * 40, "red": False, "gates": ["unit", "lint"]}
        done = {**opening, "event": "gate_provisional", "gate": "lint", "status": "FAIL"}
        inputs["events"] += [opening, done]
        inputs["active"] = True
        now = seen["now"] + timedelta(seconds=130)
        snapshot = status.snapshot(inputs, now)
        self.schema().validate(snapshot)
        self.assertEqual(snapshot["execution"]["round"], {
            "stage": "task", "commit": "a" * 40, "red": False, "opened_at": opening["at"], "open_seconds": 130,
            "pending": ["unit"], "provisional": [{"gate": "lint", "status": "FAIL"}]})
        self.assertIn("Rodada de gates task em aaaaaaaaaaaa, aberta há 2 min · faltam: unit · provisórios: lint FAIL",
                      status.text(snapshot))
        self.assertEqual(snapshot["execution"]["gates"], [])
        # A Runner that is gone and a later event both leave no round.
        self.assertIsNone(status.snapshot({**inputs, "active": False}, now)["execution"]["round"])
        inputs["events"].append(last)
        self.assertIsNone(status.snapshot(inputs, now)["execution"]["round"])
