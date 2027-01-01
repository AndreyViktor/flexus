"""Interrupted sessions are approximate, and the reported cost differs from the estimate above 5 percent.

The price table is fixed here, with the entry of claude-haiku-5-5, so that these tests do not depend on later prices.
"""
import contextlib
import io
import tempfile
from pathlib import Path
import unittest

import test_report
from providers.contract import Metrics
from runner import report
from runner.records import prices, telemetry

HAIKU = "claude-haiku-5-5"
TABLE = {"version": "teste-haiku", "currency_unit": "per_million_tokens", "entries": [{
    "provider": "anthropic", "model": HAIKU, "valid_from": "2026-12-11",
    "prices": {"input": 0.1, "cache_write_5m": 0.125, "cache_write_1h": 0.2, "cache_read": 0.01, "output": 0.5}}]}
# Sessions of the tester on Haiku: (uncached, cache write 1 h, cache read, output), the reported cost, and the
# difference that the report must show, which is None within 5 percent.
SESSIONS = {
    "T030": ((54, 95975, 2147644, 33061), 0.10687618, 86.8),
    "T034": ((46, 101747, 1920818, 36341), 0.13347856, 131.2),
    "T034 tester 3": ((38, 50225, 991208, 9037), 0.02447938, None),
}
STARTED = {"started_at": "2026-12-14T10:00:00Z", "ended_at": "2026-12-14T10:05:00Z"}


def tokens(uncached, write, read, output):
    return {"uncached_input_tokens": uncached, "cache_write_tokens": write, "cache_read_tokens": read,
            "output_tokens": output}


def haiku_record(task, cost, values, **changes):
    """A normalized record of a session on Haiku, the write being one hour long."""
    uncached, write, read, output = values
    return test_report.record(task, "tester", 2, model=HAIKU, models={HAIKU: tokens(uncached, write, read, output)},
                              cache_write_5m_tokens=0, cache_write_1h_tokens=write, cost_usd=cost, **STARTED,
                              **changes)


def haiku_metrics(values, cost, **changes):
    uncached, write, read, output = values
    return Metrics(duration_seconds=1.0, input_tokens=uncached + write + read, cached_input_tokens=read,
                   output_tokens=output, cost_usd=cost, uncached_input_tokens=uncached, cache_write_tokens=write,
                   cache_read_tokens=read, cache_write_5m_tokens=0, cache_write_1h_tokens=write,
                   models={HAIKU: tokens(uncached, write, read, output)}, **changes)


class DifferenceTests(unittest.TestCase):
    def test_difference_is_null_within_five_percent_and_rounded_to_one_decimal(self):
        self.assertIsNone(prices.difference(105, 100))
        self.assertIsNone(prices.difference(95, 100))
        self.assertEqual(prices.difference(106, 100), 6.0)
        self.assertEqual(prices.difference(94, 100), -6.0)
        self.assertEqual(prices.difference(0.10687618, 0.05720734), 86.8)

    def test_difference_is_null_without_both_costs_or_with_a_zero_estimate(self):
        self.assertIsNone(prices.difference(None, 100))
        self.assertIsNone(prices.difference(106, None))
        self.assertIsNone(prices.difference(106, 0))


class EstimateTests(unittest.TestCase):
    def test_partial_record_is_approximate_for_incremental_reason(self):
        record = haiku_record("T030", None, SESSIONS["T030"][0])
        self.assertIn("incremental", prices.estimate({**record, "partial": True}, TABLE)["approximate"])
        self.assertNotIn("incremental", prices.estimate({**record, "partial": False}, TABLE)["approximate"])

    def test_response_without_final_output_keeps_the_estimate_of_its_tokens(self):
        record = haiku_record("T030", None, SESSIONS["T030"][0])
        without = prices.estimate({**record, "responses": None}, TABLE)["usd"]
        with_null = prices.estimate({**record, "responses": [[HAIKU, 54, 95975, 2147644, None]]}, TABLE)
        self.assertIsNotNone(with_null["usd"])
        self.assertEqual(with_null["usd"], without)


class TelemetryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)

    def written(self, metrics):
        with contextlib.redirect_stdout(io.StringIO()), telemetry.Telemetry(self.directory, prices=TABLE) as records:
            records.record(telemetry.Record("T034", "tester", 2, "claude-code", HAIKU, None, metrics, "accepted",
                                            session=2, **STARTED))
        [record] = telemetry.load(next(self.directory.glob("*.jsonl")))
        for path in self.directory.glob("*.jsonl"):
            path.unlink()
        return record

    def test_progress_writes_the_difference_as_version_0_6_0(self):
        values, cost, difference = SESSIONS["T030"]
        record = self.written(haiku_metrics(values, cost))
        self.assertEqual((record["version"], record["cost_difference"]), ("0.8.0", difference))

    def test_difference_within_five_percent_is_written_as_null(self):
        values, cost, difference = SESSIONS["T034 tester 3"]
        record = self.written(haiku_metrics(values, cost))
        self.assertEqual((record["version"], record["cost_difference"]), ("0.8.0", None))

    def test_partial_session_writes_the_incremental_reason(self):
        values, cost, _ = SESSIONS["T030"]
        record = self.written(haiku_metrics(values, cost, partial=True))
        self.assertIn("incremental", record["estimated_cost"]["approximate"])

    def test_earlier_record_is_read_with_null_difference(self):
        values, cost, _ = SESSIONS["T034"]
        record = test_report.versioned("0.5.0", 2, models={HAIKU: tokens(*values)}, cost_usd=cost, **STARTED)
        self.assertEqual(record["version"], "0.5.0")
        self.assertIsNone(record["cost_difference"])


class ReportTests(unittest.TestCase):
    def sessions(self, *records):
        return report.build(dict(test_report.inputs(list(records)), prices=TABLE))["sessions"]

    def test_each_session_shows_the_difference_and_the_approximation(self):
        for task, (values, cost, difference) in SESSIONS.items():
            with self.subTest(task=task):
                [session] = self.sessions(haiku_record(task, cost, values))
                self.assertEqual((session["cost_difference"], session["approximate"]), (difference, []))

    def test_partial_session_shows_the_incremental_reason(self):
        values, cost, _ = SESSIONS["T030"]
        [session] = self.sessions(haiku_record("T030", cost, values, partial=True))
        self.assertEqual(session["approximate"], ["incremental"])

    def test_earlier_record_gets_the_difference_computed_by_the_report(self):
        values, cost, difference = SESSIONS["T034"]
        earlier = test_report.versioned("0.5.0", 2, models={HAIKU: tokens(*values)}, cost_usd=cost, **STARTED)
        [session] = self.sessions(earlier)
        self.assertEqual(session["cost_difference"], difference)

    def test_markdown_table_of_sessions_shows_the_difference(self):
        values, cost, difference = SESSIONS["T030"]
        document = report.build(dict(test_report.inputs([haiku_record("T030", cost, values)]), prices=TABLE))
        self.assertIn(str(difference), report.markdown(document))


if __name__ == "__main__":
    unittest.main()
