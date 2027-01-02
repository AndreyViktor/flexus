"""Check the cause that each stop leaves in the execution state and in the session record."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from providers import HarnessError
from providers.contract import CAUSES, Metrics, cause_of
from runner.machine import state
from runner.records import telemetry
from runner.records.telemetry import Record, Telemetry, load_events
from delivery_case import BACKLOG, DEVELOPER, FULL, PLANNER, REVIEWER, ROOT, TESTER, DeliveryCase
from test_state import CYCLE, Recorder

RENEWS = "2026-12-12T08:10:00Z"


class CauseTests(DeliveryCase):
    def setUp(self):
        super().setUp()
        self.backlog("T001 | TODO | — | somar valores | total soma a lista", "T002 | TODO | — | outra | aceite",
                     "T003 | TODO + ACEITE_PENDENTE | — | captura | aceite")
        temporary = tempfile.TemporaryDirectory(prefix="flexus-causes-")
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)

    def stop(self, *, recoveries=0, **overrides):
        """Run until the stop. Return the state, its cause and the stage, then the causes of the sessions."""
        self.sessions.clear()
        self.recoveries = recoveries
        self.records = Telemetry()
        self.execution = Recorder(self.directory / state.DIRECTORY, CYCLE)
        start = self.git("rev-parse", "HEAD")
        try:
            self.run_task(**overrides)
        except (Exception, KeyboardInterrupt):
            pass
        document = self.execution.history[-1]
        self.git("reset", "-q", "--hard", start)
        self.git("clean", "-fdq")
        return ((document["state"], document["cause"], document["task"]["stage"]),
                [record.cause for record in self.records.records])

    def failing(self, error, before=lambda: None):
        def session():
            before()
            raise error
        return session

    def edit(self, action, old, new):
        def session():
            action()
            self.replace(BACKLOG, old, new)
        return session

    def ungreen(self):
        self.implement()
        self.replace("product.py", "sum(values)", "0")

    def test_every_stop_has_a_cause_of_the_list(self):
        def outside():
            self.plan()
            self.write("product.py", "alterado = True\n")

        def undeclared():
            self.implement(evidence=["docs/evidence/ausente.md"])

        def correct():
            self.write("product.py", self.read("product.py") + "# ajuste\n")
            self.hand(DEVELOPER, resolutions=[{"finding": "R1", "action": "ajuste"}])

        idle = lambda: self.state("IN_PROGRESS")
        changes = lambda: self.request_changes("R1")
        wait = self.edit(lambda: self.state("BLOCKED"), "total soma a lista", "[AGUARDA_HUMANO] decidir")
        for name, options, stopped, causes in (
            ("recuperável", {PLANNER: [idle]}, ("delivery", PLANNER), ["delivery"]),
            ("gate reprovado", {DEVELOPER: [self.ungreen]}, ("delivery", DEVELOPER), [None, None, "delivery"]),
            ("falha repetida", {PLANNER: [lambda: self.plan(criteria=[])] * 2, "recoveries": 3}, ("no_progress", PLANNER), ["delivery"] * 2),
            ("limite de recuperações", {DEVELOPER: [undeclared, self.ungreen], "recoveries": 1},
             ("no_progress", DEVELOPER), [None, None, "delivery", "delivery"]),
            ("limite de correções", {DEVELOPER: [self.implement, correct, correct], REVIEWER: [changes] * 3},
             ("no_progress", REVIEWER), [None] * 8),
            ("escopo", {PLANNER: [outside], "recoveries": 3}, ("security", PLANNER), ["security"]),
            ("estado indevido", {PLANNER: [lambda: self.hand(PLANNER)]}, ("delivery", PLANNER), ["delivery"]),
            ("parecer inválido", {REVIEWER: [lambda: self.review(summary="")]}, ("delivery", REVIEWER),
             [None] * 3 + ["delivery"]),
            ("aceite alterado", {REVIEWER: [self.edit(self.review, "TODO + ACEITE_PENDENTE", "TODO")]},
             ("security", "verification"), [None] * 4),
            ("trivial alterado", {REVIEWER: [self.edit(self.review, "outra | aceite", "outra | [TRIVIAL] x")]},
             ("security", "verification"), [None] * 4),
            ("teclado", {PLANNER: [self.failing(KeyboardInterrupt())]}, ("interrupted", PLANNER), ["interrupted"]),
            ("espera humana", {PLANNER: [wait]}, ("human", "human_wait"), ["human"]),
        ):
            with self.subTest(name):
                (status, cause, stage), found = self.stop(**options)
                self.assertEqual(((cause, stage), found), (stopped, causes))
                self.assertEqual(status, {"interrupted": "interrupted", "human": "finished"}.get(cause, "stopped"))
        for gate, cause in (({"id": "tool", "command": ["flexus-missing-tool"]}, "configuration"),
                            ({"id": "writer", "python": ["-c", "open('product.py', 'a').write('#')"]}, "security")):
            with self.subTest(gate=gate["id"]):
                self.extra_gates = [gate]
                self.assertEqual(self.stop(recoveries=3), (("stopped", cause, DEVELOPER), [None, None, cause]))

    def ends(self, *, recoveries=0, **overrides):
        """Run until the stop and return the final events: interruption, task_end and cycle_end."""
        self.sessions.clear()
        self.recoveries = recoveries
        runs = Path(tempfile.mkdtemp(dir=self.directory))
        self.records = Telemetry(runs)
        self.execution = Recorder(self.directory / state.DIRECTORY, CYCLE)
        start = self.git("rev-parse", "HEAD")
        try:
            self.run_task(**overrides)
        except (Exception, KeyboardInterrupt):
            pass
        self.git("reset", "-q", "--hard", start)
        self.git("clean", "-fdq")
        path, = runs.glob("*.events.ndjson")
        return [(event["event"], event.get("result"), event.get("code"), event.get("cause"))
                for event in load_events(path) if event["event"] in ("interruption", "task_end", "cycle_end")]

    def test_every_end_of_task_and_cycle_is_recorded(self):
        for cause in CAUSES:
            with self.subTest(cause=cause):
                self.assertEqual(self.ends(technical_planner=[self.failing(HarnessError("x", cause))]),
                                 [("interruption", None, None, cause), ("cycle_end", "stopped", None, cause)])
        self.assertEqual(self.ends(technical_planner=[self.failing(KeyboardInterrupt())]),
                         [("interruption", None, None, "interrupted"), ("cycle_end", "stopped", None, "interrupted")])
        self.assertEqual(self.ends(technical_planner=[self.failing(RuntimeError("ERRO-DA-API"))]),
                         [("interruption", None, None, "unknown"), ("cycle_end", "stopped", None, "unknown")])
        wait = self.edit(lambda: self.state("BLOCKED"), "total soma a lista", "[AGUARDA_HUMANO] decidir")
        self.assertEqual(self.ends(technical_planner=[wait]),
                         [("task_end", "human_wait", None, None), ("cycle_end", "finished", 2, None)])
        self.assertEqual(self.ends(), [("task_end", "done", None, None), ("cycle_end", "finished", 0, None)])
        self.assertEqual(self.ends(developer=[self.ungreen]),
                         [("interruption", None, None, "delivery"), ("cycle_end", "stopped", None, "delivery")])

    def test_a_delivered_pending_acceptance_is_recorded_and_counted(self):
        # C4: the cycle itself writes acceptance_pending, read back from the events, and the summary counts it.
        def accept():
            self.review()
            self.replace(BACKLOG, "total soma a lista.", "total soma a lista. [AGUARDA_HUMANO] validar a captura.")

        for row, overrides, pending, counted in (
                ("TODO + ACEITE_PENDENTE", {REVIEWER: [accept]}, True, 1),
                ("TODO", {}, False, 0)):
            with self.subTest(row=row):
                self.backlog(f"T001 | {row} | — | somar valores | total soma a lista")
                runs = Path(tempfile.mkdtemp(dir=self.directory))
                self.sessions.clear()
                self.records = Telemetry(runs)
                self.execution = Recorder(self.directory / state.DIRECTORY, CYCLE)
                start = self.git("rev-parse", "HEAD")
                with contextlib.redirect_stdout(io.StringIO()) as output:
                    self.run_task(**overrides)
                    self.records.__exit__(None)
                self.git("reset", "-q", "--hard", start)
                path, = runs.glob("*.events.ndjson")
                ends = [(event["result"], event["acceptance_pending"])
                        for event in load_events(path) if event["event"] == "task_end"]
                self.assertEqual(ends, [("done", pending)])
                line, = [text for text in output.getvalue().splitlines() if "Paradas que exigem uma pessoa" in text]
                self.assertIn(f"Paradas que exigem uma pessoa: {counted}", line)
                self.assertEqual("acceptance" in line, pending)

    def test_interventions_count_each_kind_and_never_a_quota_or_provider_wait(self):
        # C4: a person is counted by kind, from the events. A quota or provider wait is not a stop by a person.
        def task(result, **fields):
            return {"event": "task_end", "result": result, **fields}

        def end(result, cause=None):
            return {"event": "cycle_end", "result": result, "code": None, "cause": cause}

        def interruption(cause):
            return {"event": "interruption", "cause": cause}

        pause = {"event": "pause", "previous_state": "running"}
        cases = (
            ([task("done", acceptance_pending=True), end("finished")], {"acceptance": 1}),
            ([task("human_wait"), end("finished")], {"human_wait": 1}),
            ([interruption("quota"), end("stopped", "quota")], {}),
            ([interruption("provider"), end("stopped", "provider")], {}),
            ([interruption("delivery"), end("stopped", "delivery")], {"stop": 1}),
            ([interruption("permission"), end("stopped", "permission")], {"stop": 1}),
            ([interruption("no_progress"), end("stopped", "no_progress")], {"stop": 1}),
            ([interruption("interrupted"), end("stopped", "interrupted")], {"stop": 1}),
            ([pause, interruption("interrupted"), end("stopped", "interrupted")], {"pause": 1}),
            ([{"event": "configuration", "commits": [], "roles": []}, end("finished")], {"configuration": 1}),
            ([{"event": "cancel", "previous_state": "stopped", "reason": "scope"}], {"cancel": 1}),
        )
        for index, (events, counts) in enumerate(cases):
            with self.subTest(case=index, counts=counts):
                self.assertEqual(telemetry.interventions(events),
                                 {**dict.fromkeys(telemetry.INTERVENTIONS, 0), **counts})

    def test_summary_names_the_kinds_of_the_people_who_were_asked(self):
        records = Telemetry()
        records.events = [{"event": "task_end", "result": "done", "acceptance_pending": True},
                          {"event": "cycle_end", "result": "stopped", "code": None, "cause": "delivery"}]
        records.records = [Record(task="T003", role="planner", attempt=1, harness="claude-code", model="m", effort=None,
                                  metrics=Metrics(1.0), result="done")]
        with contextlib.redirect_stdout(io.StringIO()) as output:
            records.__exit__(None)
        # The count shares its line with the recoveries, as the summary has always printed it.
        line, = [text for text in output.getvalue().splitlines() if "Paradas que exigem uma pessoa" in text]
        self.assertIn("Paradas que exigem uma pessoa: 2", line)
        self.assertIn("acceptance", line)
        self.assertIn("stop", line)

    def test_unknown_cause_stops_and_is_never_a_wait(self):
        for error in (HarnessError("x"), HarnessError("x", "nova_causa"), HarnessError("x", ["quota"]), RuntimeError("x"),
                      ValueError("x")):
            with self.subTest(error=error):
                self.assertEqual(self.stop(recoveries=3, technical_planner=[self.failing(error)]),
                                 (("stopped", "unknown", PLANNER), ["unknown"]))
                self.assertEqual(self.roles(), [PLANNER])
        for cause in CAUSES:
            (status, recorded, _), _ = self.stop(recoveries=3, technical_planner=[self.failing(HarnessError("x", cause))])
            expected = {"quota": "waiting_quota", "provider": "waiting_provider"}.get(cause, "stopped")
            self.assertEqual((status, recorded, self.roles()), (expected, cause, [PLANNER]))

    def test_quota_prevails_over_a_refused_permission_and_the_record_keeps_the_limit(self):
        error = HarnessError("cota", "quota", renews_at=RENEWS, limit="five_hour")
        error.metrics, error.overage = Metrics(1.0, denials=1), True
        self.assertEqual(self.stop(technical_planner=[self.failing(error)]),
                         (("waiting_quota", "quota", PLANNER), ["quota"]))
        record, = self.records.records
        self.assertEqual((record.result, record.renews_at, record.limit, record.overage),
                         ("failed", RENEWS, "five_hour", True))
        self.assertEqual(self.execution.history[-1]["task"]["refusals"], [
            {"role": PLANNER, "session": 1, "id": "1", "count": 1}])

    def test_paid_overage_stops_before_a_recovery_without_spending_it(self):
        idle = lambda: self.state("IN_PROGRESS")
        self.overage = {1: True}
        self.assertEqual(self.stop(recoveries=2, technical_planner=[idle]),
                         (("stopped", "permission", PLANNER), ["delivery"]))
        self.assertEqual((self.roles(), self.execution.history[-1]["task"]["recoveries_left"]), ([PLANNER], 2))
        self.allow_overage = True
        (status, cause, _), _ = self.stop(recoveries=2, technical_planner=[idle])
        self.assertEqual((status, cause, self.roles()), ("finished", None, [PLANNER, *FULL]))
        self.assertEqual([record.overage for record in self.records.records], [True, None, None, None, None])

    def test_accepted_plan_with_paid_overage_is_kept(self):
        self.overage = {1: True}
        self.assertEqual(self.stop(), (("stopped", "permission", TESTER), [None]))
        role, = self.execution.history[-1]["task"]["roles"]
        self.assertEqual(role["handoff"], "docs/handoffs/T001/1-technical_planner.json")

    def test_list_of_the_code_matches_the_schema_of_the_state(self):
        schema = json.loads(state.SCHEMA.read_text(encoding="utf-8"))
        self.assertEqual([*CAUSES, None], schema["properties"]["cause"]["enum"])
        self.assertEqual(cause_of(KeyboardInterrupt()), "interrupted")

    def test_runner_knows_no_message_or_field_of_a_provider(self):
        for path in (ROOT / "runner").rglob("*.py"):
            text = path.read_text(encoding="utf-8").lower()
            for absent in ("usage limit", "rate_limit", "resetsat", "isusingoverage", "overageinuse", "ratelimittype",
                           "five_hour", "try again at", "is_api_error_message", "at capacity"):
                self.assertNotIn(absent, text, path.name)


if __name__ == "__main__":
    unittest.main()
