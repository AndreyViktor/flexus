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
        for record in (BEFORE_EFFORT, WITH_EFFORT, WITH_CAUSE, current):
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
                         ("0.2.0", name, 3, 4, "coding", "claude-opus-5-5", None, 16))

    def test_unknown_format_is_refused(self):
        for record in ({**WITH_EFFORT, "version": "9.0.0"}, {**WITH_EFFORT, "extra": 1},
                       {**BEFORE_EFFORT, "cause": None}, [], {"version": "0.2.0"}):
            with self.subTest(record=record), self.assertRaisesRegex(ValueError, "registro de sessão"):
                telemetry.normalize(record)


if __name__ == "__main__":
    unittest.main()
