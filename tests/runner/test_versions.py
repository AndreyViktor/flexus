"""Read the events recorded in each version of the event format, as the cycle wrote them."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from runner.records import telemetry, versions

FIXTURES = Path(__file__).resolve().parent / "fixtures/events"
RECORDS = Path(__file__).resolve().parent / "fixtures/records"
VERSIONS = ("0.1.0", "0.2.0", "0.3.0", "0.4.0", "0.5.0", "0.6.0", "0.7.0", "0.8.0", "0.9.0", "0.10.0", "0.11.0",
            "0.12.0", "0.13.0", "0.14.0", "0.15.0", "0.16.0", "0.17.0", "0.18.0", "0.19.0", "0.20.0")
LIFECYCLE = ("wait", "wait_end", "resume", "pause", "cancel", "configuration")
GATE = ("commit", "gate", "gate_stage", "scope", "required", "status", "duration_seconds", "excused", "waiver_expires",
        "same_as")
TASK_START = ("purpose", "task_attempt", "previous_attempt", "previous_state", "reason", "quality_failure")
# Required keys of each event in each version, None when the event did not exist.
EXPECTED = {
    "task_start": (None, None, TASK_START, TASK_START, TASK_START, (*TASK_START, "comparable"),
                   (*TASK_START, "comparable"), *((*TASK_START, "comparable", "workflow"),) * 10,
                   *((*TASK_START, "comparable", "workflow", "context_builder", "context_version"),) * 3),
    "session": ((),) * 20,
    "gate": (GATE, GATE, GATE, (*GATE, "definition", "reused_from"),
             *((*GATE, "definition", "reused_from", "started_at", "finished_at"),) * 11,
             (*GATE, "definition", "reused_from", "started_at", "finished_at", "tests"),
             (*GATE, "definition", "reused_from", "started_at", "finished_at", "tests", "repeated"),
             *((*GATE, "definition", "reused_from", "started_at", "finished_at", "tests", "repeated"),) * 3),
    "red": (("commit", "gate", "gate_stage", "status", "confirmed", "duration_seconds"),) * 20,
    "recovery": (("cause", "used", "limit"),) * 20,
    "correction": (("round", "findings", "review"),) * 20,
    "review": (None, *(("round", "verdict", "criteria", "severity", "category", "origin", "basis", "previous"),) * 8,
               *(("round", "verdict", "criteria", "severity", "category", "origin", "basis", "previous",
                  "handoff_version"),) * 10,
               ("round", "verdict", "criteria", "severity", "category", "origin", "basis", "previous",
                "handoff_version", "irreversible")),
    "interruption": (("cause",),) * 20,
    "task_end": (*(("result", "commit"),) * 6, *(("result", "commit", "acceptance_pending"),) * 14),
    "wait": (None,) * 6 + (("cause", "provider", "resumes_at", "count"),) * 14,
    "wait_end": (None,) * 6 + (("cause", "provider", "started_at", "duration_seconds"),) * 14,
    "resume": (None,) * 6 + (("previous_state", "cause", "stopped_at"),) * 14,
    "pause": (None,) * 6 + (("previous_state",),) * 14,
    "cancel": (None,) * 6 + (("previous_state", "reason"),) * 14,
    "configuration": (None,) * 6 + (("commits", "roles"),) * 14,
    "cycle_end": (("result", "code", "cause"),) * 20,
    # The ninth value is the one of 0.9.0 and the tenth the one of 0.10.0, which changed only review.
    "escalation": (None,) * 8 + (("original", "used", "reason", "count"),) * 12,
    "gate_wait": (None,) * 10 + (("gate_stage", "commit", "started_at", "duration_seconds"),) * 10,
    "gates_open": (None,) * 11 + (("gate_stage", "commit", "red", "gates"),) * 4
                  + (("gate_stage", "commit", "red", "gates", "reused"),) * 3
                  + (("gate_stage", "commit", "red", "gates", "reused", "reused_from"),) * 2,
    "gate_provisional": (None,) * 11 + (("gate_stage", "commit", "gate", "status", "duration_seconds"),) * 4
                        + (("gate_stage", "commit", "gate", "status", "duration_seconds", "tests"),) * 5,
    "cycle_start": (None,) * 12 + (("purpose", "execution", "runner", "queue", "next", "limit"),) * 8,
    "gates_waiting": (None,) * 12 + (("gate_stage", "commit"),) * 8,
    "files_wait": (None,) * 13 + (("holders", "files", "started_at", "duration_seconds"),) * 7,
    "integration": (None,) * 13 + (("result", "conflicts", "shared"),) * 7,
    "files_waiting": (None,) * 14 + (("holders", "files"),) * 6,
    "integration_waiting": (None,) * 14 + (("reason",),) * 6,
    "integration_open": (None,) * 14 + ((),) * 6,
    "gate_start": (None,) * 15 + (("gate_stage", "commit", "gate"),) * 5,
}
# Keys of the session record that each version lacks, and the formats without version.
UNVERSIONED = ({"task", "role", "attempt", "harness", "model", "duration_seconds", "input_tokens", "cached_input_tokens",
                "output_tokens", "cost_usd", "denials", "result"},)
UNVERSIONED += (UNVERSIONED[0] | {"effort"}, UNVERSIONED[0] | {"effort", "cause", "renews_at", "limit", "overage"})
ADDED = {"0.7.0": ("read_lines",), "0.6.0": ("refusals", "read_lines"),
         "0.5.0": ("cost_difference", "refusals", "read_lines"),
         "0.4.0": ("responses", "estimated_cost", "cost_difference", "refusals", "read_lines"),
         "0.3.0": ("tool_output", "reads", "responses", "estimated_cost", "cost_difference", "refusals",
                   "read_lines"),
         "0.2.0": ("calls", "initial_context_tokens", "max_context_tokens", "incremental_divergence", "partial",
                   "tool_output", "reads", "responses", "estimated_cost", "cost_difference", "refusals",
                   "read_lines")}


def missing_fixtures() -> list[str]:
    """Fixtures expected for each version of the histories and for the current ones, that do not exist."""
    events = {*versions.event_versions(), telemetry.EVENT_VERSION}
    records = {*versions.record_versions(), telemetry.VERSION}
    paths = [FIXTURES / f"{version}.ndjson" for version in sorted(events, key=versions.order)]
    paths += [RECORDS / f"{version}.jsonl" for version in sorted(records, key=versions.order)]
    return [str(path.relative_to(FIXTURES.parent.parent)) for path in paths if not path.exists()]


def fixture_paths(directory: Path, suffix: str) -> list[Path]:
    """Every fixture in the directory, so a fixture of a new version is read without changing the test."""
    paths = sorted(directory.glob(f"*{suffix}"))
    assert paths, directory
    return paths


class EventFixtureTests(unittest.TestCase):
    def test_0_6_0_gate_and_task_start_are_read(self):
        # C5: the gate and the task_start that the 0.6.0 cycles wrote are refused by load_events today.
        events = telemetry.load_events(FIXTURES / "0.6.0.ndjson")
        self.assertEqual([event["event"] for event in events][:2], ["gate", "task_start"])

    def test_each_fixture_has_every_event_of_its_version(self):
        # C5
        for path in fixture_paths(FIXTURES, ".ndjson"):
            version = path.stem
            with self.subTest(version=version):
                events = telemetry.load_events(path)
                self.assertEqual({event["event"] for event in events},
                                 {name for name in telemetry.EVENT_KEYS
                                  if versions.event_keys(name, version, telemetry.EVENT_VERSION) is not None})
                self.assertEqual({event["version"] for event in events}, {version})

    def test_a_new_version_without_format_change_reads_every_fixture(self):
        # C2
        with patch.object(telemetry, "EVENT_VERSION", "0.21.0"):
            for path in fixture_paths(FIXTURES, ".ndjson"):
                with self.subTest(version=path.stem):
                    self.assertTrue(telemetry.load_events(path))


class HistoryTests(unittest.TestCase):
    def test_keys_of_each_event_and_version_come_from_the_history(self):
        # C1
        for name, expected in EXPECTED.items():
            for version, keys in zip(VERSIONS, expected):
                with self.subTest(name=name, version=version):
                    derived = versions.event_keys(name, version, "0.20.0")
                    self.assertEqual(None if derived is None else derived[0], keys)

    def test_public_names_keep_their_values_and_order(self):
        # C1
        self.assertEqual(list(telemetry.EVENT_KEYS), list(EXPECTED))
        self.assertEqual(telemetry.EVENT_KEYS, {name: keys[-1] for name, keys in EXPECTED.items()})
        self.assertEqual(telemetry.LIFECYCLE, LIFECYCLE)
        new = ("cycle_start", "gates_waiting")
        progress = ("gates_open", "gate_provisional")
        latest = ("files_wait", "integration")
        waits = ("files_waiting", "integration_waiting", "integration_open")
        latest += waits
        started = ("gate_start",)
        latest += started
        later = ("escalation", "gate_wait", *progress, *new, *latest)
        waited = ("gate_wait", *progress, *new, *latest)
        self.assertEqual(telemetry.EVENT_EARLIER, {"0.19.0": (), "0.18.0": (), "0.17.0": (), "0.16.0": (), "0.15.0": started, "0.14.0": (*waits, *started), "0.13.0": latest,
                                                   "0.12.0": (*new, *latest),
                                                   "0.11.0": (*progress, *new, *latest),
                                                   "0.10.0": waited, "0.9.0": waited,
                                                   "0.8.0": later, "0.7.0": later,
                                                   **dict.fromkeys(("0.6.0", "0.5.0", "0.4.0", "0.3.0"),
                                                                   (*LIFECYCLE, *later)),
                                                   "0.2.0": ("task_start", *LIFECYCLE, *later),
                                                   "0.1.0": ("review", "task_start", *LIFECYCLE, *later)})
        self.assertEqual(list(telemetry.EVENT_EARLIER),
                         ["0.19.0", "0.18.0", "0.17.0", "0.16.0", "0.15.0", "0.14.0", "0.13.0", "0.12.0", "0.11.0", "0.10.0", "0.9.0", "0.8.0", "0.7.0", "0.6.0", "0.5.0", "0.4.0", "0.3.0", "0.2.0", "0.1.0"])

    def test_versions_are_compared_by_numeric_order(self):
        # C2
        self.assertGreater(versions.order("0.10.0"), versions.order("0.9.0"))
        for malformed in ("0.6", "v0.6.0", 6, None):
            with self.subTest(version=malformed):
                self.assertIsNone(versions.order(malformed))

    def test_malformed_later_or_too_early_versions_are_refused(self):
        # C2 and the strict reading
        gate = json.loads((FIXTURES / "0.7.0.ndjson").read_text().splitlines()[2])
        review = json.loads((FIXTURES / "0.2.0.ndjson").read_text().splitlines()[5])
        cases = [{**gate, "version": value} for value in ("0.6", "v0.6.0", 6, None, "9.0.0")]
        cases += [{**review, "version": "0.1.0"}, {**gate, "unknown": None}, {**gate, "event": "other"}]
        for event in cases:
            with self.subTest(event=event), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "events.ndjson"
                path.write_text(json.dumps(event) + "\n")
                with self.assertRaisesRegex(ValueError, "Evento desconhecido em"):
                    telemetry.load_events(path)


class LaterKeyTests(unittest.TestCase):
    """C3: a key added after the version of the event may appear only empty."""

    def read(self, event: dict) -> list:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "events.ndjson"
            path.write_text(json.dumps(event) + "\n")
            return telemetry.load_events(path)

    def test_later_keys_are_read_empty_and_refused_filled(self):
        current = {json.loads(line)["event"]: json.loads(line)
                   for line in (FIXTURES / "0.20.0.ndjson").read_text().splitlines()}
        for name in ("gate", "task_start", "task_end"):
            for version in VERSIONS[:-1]:
                keys = versions.event_keys(name, version, "0.20.0")
                if keys is None or not keys[1]:
                    continue
                with self.subTest(name=name, version=version):
                    event = {**current[name], "version": version, **dict.fromkeys(keys[1])}
                    self.assertEqual(self.read(event), [event])
                    with self.assertRaisesRegex(ValueError, name):
                        self.read({**event, keys[1][0]: current[name][keys[1][0]] or True})
                    required = {key: value for key, value in event.items() if key != keys[0][-1]}
                    with self.assertRaisesRegex(ValueError, name):
                        self.read(required)


class RecordFixtureTests(unittest.TestCase):
    """C4: the session records follow the same history."""

    def check(self):
        for path in fixture_paths(RECORDS, ".jsonl"):
            with self.subTest(path=path.name):
                for raw, record in zip(telemetry.read_lines(path), telemetry.load(path)):
                    self.assertEqual(list(record), list(telemetry.KEYS))
                    self.assertEqual(record, {key: raw.get(key) for key in telemetry.KEYS})

    def test_each_record_fixture_is_read(self):
        self.assertEqual(len(telemetry.read_lines(RECORDS / "unversioned.jsonl")), 3)
        self.check()
        with patch.object(telemetry, "VERSION", "0.9.0"):
            self.check()

    def test_added_and_earlier_are_derived(self):
        self.assertEqual(telemetry.ADDED, ADDED)
        self.assertEqual(telemetry.EARLIER, UNVERSIONED)
        self.assertEqual(telemetry.EARLIER, versions.record_unversioned())
        history = set().union(*versions.RECORD_UNVERSIONED, *versions.RECORD_HISTORY.values())
        self.assertEqual(history, set(telemetry.KEYS))

    def test_unknown_versions_are_refused(self):
        record = telemetry.read_lines(RECORDS / "0.6.0.jsonl")[0]
        for version in ("0.1.0", "0.9.0", "0.6", None):
            with self.subTest(version=version):
                with self.assertRaisesRegex(ValueError, "Formato de registro de sessão desconhecido"):
                    telemetry.normalize({**record, "version": version})


class FixturePresenceTests(unittest.TestCase):
    """C6: every version of the histories and the current one have their fixture."""

    def test_every_version_has_its_fixture(self):
        self.assertEqual(missing_fixtures(), [])

    def test_a_raised_version_without_fixture_names_the_file(self):
        with patch.object(telemetry, "EVENT_VERSION", "0.21.0"), patch.object(telemetry, "VERSION", "0.9.0"):
            self.assertEqual(missing_fixtures(), ["fixtures/events/0.21.0.ndjson", "fixtures/records/0.9.0.jsonl"])


if __name__ == "__main__":
    unittest.main()
