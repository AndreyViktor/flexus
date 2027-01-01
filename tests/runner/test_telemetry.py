"""Read every known format of the session record with one function."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from providers.contract import Metrics
from runner.records import telemetry

# Exact keys written in 5148094, 4fd0d6c and from 8c8ef0c on.
BEFORE_EFFORT = {"task": "T001", "role": "developer", "attempt": 1, "harness": "codex", "model": "gpt-6.2-sol",
                 "duration_seconds": 2.0, "input_tokens": 17, "cached_input_tokens": 4, "output_tokens": 2,
                 "cost_usd": None, "denials": None, "result": "accepted"}
WITH_EFFORT = {**BEFORE_EFFORT, "effort": "max"}
WITH_CAUSE = {**WITH_EFFORT, "cause": None, "renews_at": None, "limit": None, "overage": None}
# Exact keys of version 0.2.0, from T023.
VERSION_020 = {**WITH_CAUSE, "version": "0.2.0", "cycle": "c", "stage": 1, "session": 1, "session_id": None,
               "alias": None, "observed_model": None, "applied_effort": None, "started_at": None, "ended_at": None,
               "uncached_input_tokens": 13, "cache_write_tokens": 0, "cache_read_tokens": 4,
               "cache_write_5m_tokens": None, "cache_write_1h_tokens": None, "models": None}
# Exact keys of version 0.3.0, from T024.
VERSION_030 = {**VERSION_020, "version": "0.3.0", "calls": 2, "initial_context_tokens": 5, "max_context_tokens": 9,
               "incremental_divergence": {}, "partial": False}
# Exact keys of version 0.4.0, from T032.
VERSION_040 = {**VERSION_030, "version": "0.4.0", "tool_output": {}, "reads": {}}
# One model at USD 1, 2, 4, 0.5 and 10 per million tokens, valid in 2026.
PRICES = {"version": "teste-1", "currency_unit": "per_million_tokens", "entries": [
    {"provider": "anthropic", "model": "claude-opus-5-5", "valid_from": "2026-01-01", "currency": "USD",
     "source": "inferred", "basis": "teste",
     "prices": {"input": 1, "cache_write_5m": 2, "cache_write_1h": 4, "cache_read": 0.5, "output": 10}}]}


class ReadTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)

    def written(self):
        metrics = Metrics(1.5, 30, 5, 9, 0.25, 0, 16, 9, 5, 8, 1, {"claude-opus-5-5": {
            "uncached_input_tokens": 16, "cache_write_tokens": 9, "cache_read_tokens": 5, "output_tokens": 9}})
        with telemetry.Telemetry(self.directory) as records:
            records.record(telemetry.Record(
                "T001", "developer", 1, "claude-code", "claude-opus-5-5", "max", metrics, "accepted", cycle="ignorado",
                stage=3, session=4, session_id="abc-1", started_at="2026-12-14T10:00:00Z",
                ended_at="2026-12-14T10:00:02Z", alias="coding", observed_model="claude-opus-5-5"))
        return next(self.directory.glob("*.jsonl")), records.name

    def test_every_format_gives_the_same_keys_without_deriving_values(self):
        path, _ = self.written()
        current = json.loads(path.read_text())
        for record in (BEFORE_EFFORT, WITH_EFFORT, WITH_CAUSE, VERSION_020, VERSION_030, VERSION_040, current):
            with self.subTest(keys=len(record)):
                read = telemetry.normalize(record)
                self.assertEqual(list(read), list(telemetry.KEYS))
                self.assertEqual({key: read[key] for key in record}, record)
        old = telemetry.normalize(BEFORE_EFFORT)
        self.assertEqual((old["version"], old["effort"], old["uncached_input_tokens"], old["observed_model"],
                          old["cache_read_tokens"]), (None, None, None, None, None))

    def test_a_file_written_by_telemetry_is_read_back(self):
        path, name = self.written()
        [record] = telemetry.load(path)
        self.assertEqual((record["version"], record["cycle"], record["stage"], record["session"], record["alias"],
                          record["observed_model"], record["applied_effort"], record["uncached_input_tokens"]),
                         (telemetry.VERSION, name, 3, 4, "coding", "claude-opus-5-5", None, 16))

    def estimated(self, metrics, model="claude-opus-5-5"):
        with telemetry.Telemetry(self.directory, prices=PRICES) as records:
            records.record(telemetry.Record("T001", "developer", 1, "claude-code", model, None, metrics, "accepted",
                                            session=1, started_at="2026-12-14T10:00:00Z"))
        [record] = telemetry.load(next(self.directory.glob("*.jsonl")))
        for path in self.directory.glob("*.jsonl"):
            path.unlink()
        return record

    def test_estimated_cost_is_written_apart_from_the_reported_cost(self):
        tokens = {"claude-opus-5-5": {"uncached_input_tokens": 1000, "cache_write_tokens": 0, "cache_read_tokens": 2000,
                                      "output_tokens": 100}}
        both = self.estimated(Metrics(cost_usd=0.5, models=tokens))
        self.assertEqual((both["version"], both["cost_usd"], both["estimated_cost"]),
                         (telemetry.VERSION, 0.5, {"usd": 0.003, "prices": "teste-1", "approximate": [], "reason": None}))
        computed = self.estimated(Metrics(models=tokens))
        self.assertEqual((computed["cost_usd"], computed["estimated_cost"]["usd"]), (None, 0.003))
        unpriced = self.estimated(Metrics(cost_usd=0.5, models={"outro-modelo": tokens["claude-opus-5-5"]}))
        self.assertEqual((unpriced["cost_usd"], unpriced["estimated_cost"]),
                         (0.5, {"usd": None, "prices": "teste-1", "approximate": [], "reason": "no_price"}))

    def test_version_040_reads_responses_and_estimated_cost_as_none(self):
        read = telemetry.normalize(VERSION_040)
        self.assertEqual((read["responses"], read["estimated_cost"]), (None, None))

    def test_versions_020_and_030_read_tool_output_and_reads_as_none(self):
        for record in (VERSION_020, VERSION_030):
            read = telemetry.normalize(record)
            self.assertEqual((read["tool_output"], read["reads"]), (None, None))

    def test_written_line_has_tool_output_and_reads(self):
        with telemetry.Telemetry(self.directory) as records:
            records.record(telemetry.Record("T001", "developer", 1, "codex", "m", None,
                                            Metrics(tool_output={"git": {"calls": 1, "chars": 3}},
                                                    reads={"a.md": ["0" * 40]}), "accepted", session=1))
        [record] = telemetry.load(next(self.directory.glob("*.jsonl")))
        self.assertEqual((record["version"], record["tool_output"], record["reads"]),
                         (telemetry.VERSION, {"git": {"calls": 1, "chars": 3}}, {"a.md": ["0" * 40]}))

    def test_repeated_reads_within_the_session_and_across_roles_of_the_task(self):
        same, other, changed = "a" * 40, "b" * 40, "c" * 40
        def line(task, role, session, reads):
            return {**dict.fromkeys(telemetry.KEYS), "task": task, "role": role, "session": session, "reads": reads}
        records = [line("T001", "developer", 2, {"a.md": [same], "b.md": [changed]}),
                   line("T001", "technical_planner", 1, {"a.md": [same, same], "b.md": [other]}),
                   line("T002", "developer", 1, {"a.md": [same, same]}),
                   line("T001", "reviewer", 3, None)]
        counts = [(item["task"], item["role"], item["session_same"], item["session_changed"], item["task_same"],
                   item["task_changed"]) for item in telemetry.repeated_reads(records)]
        self.assertEqual(counts, [("T001", "technical_planner", 1, 0, 0, 0), ("T001", "developer", 0, 0, 1, 1),
                                  ("T001", "reviewer", None, None, None, None), ("T002", "developer", 1, 0, 0, 0)])

    def test_version_020_reads_new_fields_as_none(self):
        read = telemetry.normalize(VERSION_020)
        self.assertEqual((read["version"], read["calls"], read["partial"], read["incremental_divergence"],
                          read["uncached_input_tokens"]), ("0.2.0", None, None, None, 13))

    def test_partial_lines_give_way_to_the_last_one_of_each_session(self):
        with telemetry.Telemetry(self.directory) as records:
            for session, tokens, result in ((1, 5, None), (1, 9, None), (2, 3, None), (1, 12, "accepted")):
                line = telemetry.Record("T001", "developer", 1, "claude-code", "m", None,
                                        Metrics(output_tokens=tokens, partial=result is None), result,
                                        session=session)
                (records.record if result else records.progress)(line)
            self.assertEqual(len(records.records), 1)
        path = next(self.directory.glob("*.jsonl"))
        self.assertEqual(len(path.read_text().splitlines()), 4)
        self.assertEqual([(item["session"], item["output_tokens"], item["partial"], item["result"])
                          for item in telemetry.load(path)], [(2, 3, True, None), (1, 12, False, "accepted")])

    def test_sessions_of_different_tasks_in_one_cycle_are_kept(self):
        with telemetry.Telemetry(self.directory) as records:
            for task, tokens, result in (("T001", 4, None), ("T001", 7, "accepted"),
                                         ("T002", 2, None), ("T002", 6, "accepted")):
                line = telemetry.Record(task, "developer", 1, "claude-code", "m", None,
                                        Metrics(output_tokens=tokens, partial=result is None), result, session=1)
                (records.record if result else records.progress)(line)
        path = next(self.directory.glob("*.jsonl"))
        self.assertEqual([(item["task"], item["output_tokens"], item["result"]) for item in telemetry.load(path)],
                         [("T001", 7, "accepted"), ("T002", 6, "accepted")])

    def test_a_last_line_cut_short_is_skipped_and_reported(self):
        first, second = json.dumps(BEFORE_EFFORT), json.dumps(WITH_EFFORT)
        path = self.directory / "cut.jsonl"
        for cut in range(1, len(second)):
            with self.subTest(cut=cut):
                path.write_text(first + "\n" + second[:cut])
                stderr = io.StringIO()
                with contextlib.redirect_stderr(stderr):
                    records = telemetry.load(path)
                self.assertEqual(len(records), 1)
                self.assertIn(str(path), stderr.getvalue())
        path.write_text(first + "\n" + second)
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            self.assertEqual(len(telemetry.load(path)), 2)
        self.assertEqual(stderr.getvalue(), "")

    def test_events_skip_a_cut_last_line_and_refuse_unknown_ones(self):
        records = telemetry.Telemetry(self.directory / "runs")
        with contextlib.redirect_stdout(io.StringIO()):
            with records:
                records.begin("T001")
                records.recovery("delivery", 1, 2)
                records.task_end(telemetry.DONE, "abc")
                records.finish(0)
        path, = (self.directory / "runs").glob("*.events.ndjson")
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        first, second, *_ = path.read_text().splitlines()
        for cut in range(1, len(second)):
            with self.subTest(cut=cut):
                path.write_text(first + "\n" + second[:cut])
                stderr = io.StringIO()
                with contextlib.redirect_stderr(stderr):
                    self.assertEqual(len(telemetry.load_events(path)), 1)
                self.assertIn(str(path), stderr.getvalue())
        event = json.loads(second)
        for wrong in ({**event, "version": "9.0.0"}, {**event, "event": "outro"}, {**event, "extra": 1}):
            path.write_text(first + "\n" + json.dumps(wrong) + "\n")
            with self.assertRaises(ValueError):
                telemetry.load_events(path)
        path.write_text("{\n" + first + "\n")
        with self.assertRaises(ValueError):
            telemetry.load_events(path)

    def test_unknown_format_is_refused(self):
        for record in ({**WITH_EFFORT, "version": "9.0.0"}, {**WITH_EFFORT, "extra": 1},
                       {**BEFORE_EFFORT, "cause": None}, [], {"version": "0.2.0"}):
            with self.subTest(record=record), self.assertRaisesRegex(ValueError, "registro de sessão"):
                telemetry.normalize(record)


if __name__ == "__main__":
    unittest.main()
