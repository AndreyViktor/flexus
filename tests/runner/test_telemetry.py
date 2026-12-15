"""Read every known format of the session record with one function."""
import json
from pathlib import Path
import tempfile
import unittest

from providers.contract import Metrics
from runner import telemetry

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
        for record in (BEFORE_EFFORT, WITH_EFFORT, WITH_CAUSE, VERSION_020, current):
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
                         ("0.3.0", name, 3, 4, "coding", "claude-opus-5-5", None, 16))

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

    def test_unknown_format_is_refused(self):
        for record in ({**WITH_EFFORT, "version": "9.0.0"}, {**WITH_EFFORT, "extra": 1},
                       {**BEFORE_EFFORT, "cause": None}, [], {"version": "0.2.0"}):
            with self.subTest(record=record), self.assertRaisesRegex(ValueError, "registro de sessão"):
                telemetry.normalize(record)


if __name__ == "__main__":
    unittest.main()
