"""The ledger keeps what a person adds beside the Runner's records: supervision responses and annotations of old cycles.

The tests run the command by subprocess in a temporary Git repository. The transcript and the records are written by the
test, so no real record is read. The modules are imported only after the first assertion of each test, so a test fails
on the behavior and not on the import.
"""
import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

from providers.refusals import ACTIONS
from runner import ledger, report
from runner.records import refusal_report, telemetry

CHECKOUT = Path(__file__).resolve().parents[2]
MARKER = "SEGREDO-T045"
UTC = datetime.timezone.utc
RUNS = Path(".git", "flexus-runs")
START, END = "2026-12-10T10:00:00+00:00", "2026-12-10T12:00:00+00:00"
# Three attempts of T008 in the earlier format, without version, and a fourth cycle with its task_start.
OLD_CYCLES = ("20261211T220358-94464", "20261211T222144-54699", "20261212T002658-67179")
STARTED_CYCLE = "20261212T111938-29575"
# A record of the earlier format: only the keys of that format.
RECORD = {"task": "T008", "role": "developer", "attempt": 1, "harness": "claude", "model": "claude-opus-5-5",
          "duration_seconds": 2.0, "input_tokens": 17, "cached_input_tokens": 4, "output_tokens": 2,
          "cost_usd": None, "denials": None, "result": "rejected"}


def assistant(identity, at, output, model="claude-opus-5-5", usage=True, content=None, **flags):
    """A line of an interactive session of Claude Code, with the marker in every field the Runner must not keep."""
    message = {"id": identity, "model": model,
               "content": content or [{"type": "text", "text": f"{MARKER} resposta"}]}
    if usage:
        message["usage"] = {"input_tokens": 10, "cache_creation_input_tokens": 5, "cache_read_input_tokens": 2,
                            "output_tokens": output,
                            "cache_creation": {"ephemeral_5m_input_tokens": 5, "ephemeral_1h_input_tokens": 0}}
    return {"type": "assistant", "timestamp": at, "sessionId": MARKER, "cwd": f"/work/{MARKER}",
            "gitBranch": MARKER, "message": message, **flags}


def transcript_lines():
    """Responses before, inside and after the window, a repeated ID, a synthetic error and a response without usage."""
    return [
        {"type": "summary", "summary": f"{MARKER} resumo"},
        assistant("msg_before", "2026-12-10T09:59:59Z", 9),
        assistant("msg_edge", "2026-12-10T10:00:00Z", 1),
        assistant("msg_a", "2026-12-10T10:01:00Z", 1),
        assistant("msg_a", "2026-12-10T10:02:00Z", 2),
        assistant("msg_a", "2026-12-10T10:03:00Z", 3),
        assistant("msg_tool", "2026-12-10T10:04:00Z", 0, usage=False,
                  content=[{"type": "tool_use", "name": "Bash", "input": {"command": MARKER}}]),
        {"type": "user", "timestamp": "2026-12-10T10:04:30Z",
         "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": MARKER}]}},
        assistant("msg_b", "2026-12-10T11:00:00Z", 4, model="claude-sonnet-5-5"),
        assistant("msg_err", "2026-12-10T10:30:00Z", 0, model="<synthetic>", is_api_error_message=True),
        assistant("msg_nousage", "2026-12-10T10:40:00Z", 0, usage=False),
        assistant("msg_exact_to", "2026-12-10T12:00:00Z", 6),
        assistant("msg_late", "2026-12-10T12:30:00Z", 5),
    ]


def moment(value):
    return datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class LedgerTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.scratch = Path(temporary.name)
        self.root = self.scratch / "repo"
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.root)], check=True)
        self.runs = self.root / RUNS

    def run_ledger(self, command, *arguments, home=None):
        options = {"capture_output": True, "text": True}
        if home is not None:
            options["env"] = {**os.environ, "HOME": home}
        return subprocess.run(
            [sys.executable, "-B", "-m", "runner.ledger", command, "--project-dir", str(self.root), *arguments],
            cwd=CHECKOUT, **options)

    def report(self):
        result = subprocess.run(
            [sys.executable, "-B", "-m", "runner.report", "--project-dir", str(self.root), "--json"],
            cwd=CHECKOUT, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def write_transcript(self, lines=None, directory=MARKER):
        """The transcript's directory name carries the marker, which must not reach the output either."""
        path = self.scratch / directory / "session.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(line) + "\n" for line in (lines or transcript_lines())))
        return path

    def supervision_arguments(self, transcript, task="T045", start=START, end=END):
        return ["--transcript", str(transcript), "--task", task, "--from", start, "--to", end]

    def write_cycles(self):
        self.runs.mkdir(parents=True, exist_ok=True)
        for attempt, cycle in enumerate(OLD_CYCLES, start=1):
            (self.runs / f"{cycle}.jsonl").write_text(json.dumps(dict(RECORD, attempt=attempt)) + "\n")
        cycle = STARTED_CYCLE
        (self.runs / f"{cycle}.jsonl").write_text(json.dumps(dict(RECORD, attempt=4)) + "\n")
        event = {"version": "0.7.0", "event": "task_start", "at": "2026-12-12T11:19:38Z", "cycle": cycle,
                 "task": "T008", "role": "developer", "stage": 1, "session": 1, "attempt": 4, "purpose": "implementation",
                 "task_attempt": 4, "previous_attempt": 3, "previous_state": "rejected", "reason": "quality",
                 "quality_failure": True, "comparable": True}
        (self.runs / f"{cycle}.events.ndjson").write_text(json.dumps(event) + "\n")

    def originals(self):
        """The bytes of the Runner's records and events, which the ledger never changes."""
        files = sorted(self.runs.glob("*.jsonl")) + sorted(self.runs.glob("*.events.ndjson"))
        return {path.name: digest(path) for path in files}

    def test_import_keeps_only_the_window_once_per_response(self):
        transcript = self.write_transcript()
        result = self.run_ledger("supervision", *self.supervision_arguments(transcript))
        self.assertEqual(result.returncode, 0, result.stderr)
        path = self.runs / "supervision.ndjson"
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        from runner import ledger
        records = ledger.load_supervision(path)
        self.assertEqual(len(records), 3)
        self.assertEqual(sorted((moment(record["at"]), record["output_tokens"]) for record in records),
                         [(moment("2026-12-10T10:00:00Z"), 1), (moment("2026-12-10T10:03:00Z"), 3),
                          (moment("2026-12-10T11:00:00Z"), 4)])
        last = next(record for record in records if moment(record["at"]) == moment("2026-12-10T10:03:00Z"))
        self.assertEqual((last["task"], last["model"]), ("T045", "claude-opus-5-5"))
        self.assertEqual((last["cache_write_5m_tokens"], last["cache_write_1h_tokens"]), (5, 0))
        self.assertEqual(sorted(record["model"] for record in records), ["claude-opus-5-5", "claude-opus-5-5",
                                                                       "claude-sonnet-5-5"])

    def test_output_has_only_usage_model_time_and_id(self):
        transcript = self.write_transcript()
        result = self.run_ledger("supervision", *self.supervision_arguments(transcript))
        self.assertEqual(result.returncode, 0, result.stderr)
        from runner import ledger
        self.assertNotIn(MARKER, result.stdout)
        self.assertNotIn(MARKER, result.stderr)
        text = (self.runs / "supervision.ndjson").read_text()
        self.assertNotIn(MARKER, text)
        for line in text.splitlines():
            self.assertEqual(set(json.loads(line)), set(ledger.SUPERVISION_KEYS))

    def test_cut_last_line_and_unhashable_id_keep_the_transcript_out_of_the_output(self):
        lines = transcript_lines() + [assistant(["lista"], "2026-12-10T10:50:00Z", 7)]
        transcript = self.write_transcript(lines)
        cut = json.dumps(assistant("msg_cut", "2026-12-10T10:55:00Z", 8))
        with transcript.open("a") as file:
            file.write(cut[:len(cut) // 2])
        result = self.run_ledger("supervision", *self.supervision_arguments(transcript))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(MARKER, result.stdout)
        self.assertNotIn(MARKER, result.stderr)
        self.assertIn("linha final incompleta", result.stderr)
        from runner import ledger
        self.assertEqual(len(ledger.load_supervision(self.runs / "supervision.ndjson")), 3)

    def test_importing_twice_adds_nothing_and_keeps_the_records(self):
        self.write_cycles()
        transcript = self.write_transcript()
        report_without = self.report()
        first = self.run_ledger("supervision", *self.supervision_arguments(transcript))
        self.assertEqual(first.returncode, 0, first.stderr)
        supervision = self.runs / "supervision.ndjson"
        first_bytes = supervision.read_bytes()
        originals = self.originals()
        report_first = self.report()
        self.assertNotEqual(report_first, report_without)

        again = self.run_ledger("supervision", *self.supervision_arguments(transcript))
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(supervision.read_bytes(), first_bytes)
        self.assertEqual(self.report(), report_first)

        overlap = self.run_ledger("supervision", *self.supervision_arguments(transcript, task="T046", end="2026-12-10T13:00:00+00:00"))
        self.assertEqual(overlap.returncode, 0, overlap.stderr)
        from runner import ledger
        records = ledger.load_supervision(supervision)
        self.assertTrue(supervision.read_bytes().startswith(first_bytes))
        self.assertEqual(sorted((record["task"], moment(record["at"])) for record in records),
                         sorted([("T045", moment("2026-12-10T10:00:00Z")), ("T045", moment("2026-12-10T10:03:00Z")),
                                 ("T045", moment("2026-12-10T11:00:00Z")), ("T046", moment("2026-12-10T12:00:00Z")),
                                 ("T046", moment("2026-12-10T12:30:00Z"))]))
        self.assertEqual(self.originals(), originals)
        self.assertNotEqual(self.report(), report_first)

    def test_without_transcript_option_nothing_is_searched_or_written(self):
        home = self.scratch / "home"
        (home / ".claude" / "projects" / "x").mkdir(parents=True)
        (home / ".claude" / "projects" / "x" / "s.jsonl").write_text(
            "".join(json.dumps(line) + "\n" for line in transcript_lines()))
        result = self.run_ledger("supervision", "--task", "T045", "--from", START, "--to", END, home=str(home))
        self.assertEqual(result.returncode, 2)
        self.assertFalse((self.runs / "supervision.ndjson").exists())

    def test_invalid_entries_are_refused_without_writing(self):
        transcript = self.write_transcript()
        control = self.run_ledger("supervision", *self.supervision_arguments(transcript))
        self.assertEqual(control.returncode, 0, control.stderr)
        missing = self.scratch / "ausente" / "missing.jsonl"
        cases = {
            "task outside Txxx": self.supervision_arguments(transcript, task="T45"),
            "lowercase task": self.supervision_arguments(transcript, task="t045"),
            "time without zone": self.supervision_arguments(transcript, start="2026-12-10T10:00:00"),
            "empty window": self.supervision_arguments(transcript, end=START),
            "inverted window": self.supervision_arguments(transcript, start=END, end=START),
            "missing transcript": self.supervision_arguments(missing),
        }
        for name, arguments in cases.items():
            with self.subTest(name):
                shutil.rmtree(self.root / ".git" / "flexus-runs", ignore_errors=True)
                result = self.run_ledger("supervision", *arguments)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn(MARKER, result.stderr)
                self.assertFalse((self.root / ".git" / "flexus-runs").exists())

    def test_annotates_each_attempt_of_an_old_cycle(self):
        self.write_cycles()
        before = self.report()
        first = self.run_ledger("annotate", "--cycle", OLD_CYCLES[0], "--task", "T008", "--attempt", "1")
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(self.report(), before)
        second = self.run_ledger("annotate", "--cycle", OLD_CYCLES[1], "--task", "T008", "--attempt", "2",
                                 "--previous-attempt", "1", "--reason", "quality")
        self.assertEqual(second.returncode, 0, second.stderr)
        third = self.run_ledger("annotate", "--cycle", OLD_CYCLES[2], "--task", "T008", "--attempt", "3",
                                "--previous-attempt", "2", "--reason", "quality")
        self.assertEqual(third.returncode, 0, third.stderr)

        from runner import ledger
        annotations = self.runs / "annotations.ndjson"
        by_cycle = {record["cycle"]: record for record in ledger.load_annotations(annotations)}
        self.assertEqual(set(by_cycle), set(OLD_CYCLES))
        self.assertEqual([by_cycle[cycle]["task_attempt"] for cycle in OLD_CYCLES], [1, 2, 3])
        self.assertEqual([by_cycle[cycle]["previous_attempt"] for cycle in OLD_CYCLES], [None, 1, 2])
        self.assertEqual({by_cycle[cycle]["purpose"] for cycle in OLD_CYCLES}, {telemetry.PURPOSE})
        for cycle in OLD_CYCLES[1:]:
            self.assertEqual(by_cycle[cycle]["reason"], "quality")
            self.assertEqual(by_cycle[cycle]["quality_failure"], telemetry.REASONS["quality"])
        self.assertEqual(self.report(), before)

    def test_repeated_annotation_is_not_written_and_a_correction_prevails(self):
        self.write_cycles()
        originals = self.originals()
        self.assertEqual(self.run_ledger("annotate", "--cycle", OLD_CYCLES[0], "--task", "T008", "--attempt", "1").returncode, 0)
        arguments = ("annotate", "--cycle", OLD_CYCLES[1], "--task", "T008", "--attempt", "2",
                     "--previous-attempt", "1", "--reason", "quality")
        self.assertEqual(self.run_ledger(*arguments).returncode, 0)
        annotations = self.runs / "annotations.ndjson"
        written = annotations.read_bytes()
        again = self.run_ledger(*arguments)
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(annotations.read_bytes(), written)

        correction = self.run_ledger("annotate", "--cycle", OLD_CYCLES[1], "--task", "T008", "--attempt", "2",
                                     "--previous-attempt", "1", "--reason", "scope")
        self.assertEqual(correction.returncode, 0, correction.stderr)
        by_cycle = {record["cycle"]: record for record in ledger.load_annotations(annotations)}
        self.assertEqual(by_cycle[OLD_CYCLES[1]]["reason"], "scope")
        self.assertEqual(by_cycle[OLD_CYCLES[1]]["quality_failure"], telemetry.REASONS["scope"])
        self.assertEqual(self.originals(), originals)

    def test_refused_annotations_write_nothing(self):
        self.write_cycles()
        control = self.run_ledger("annotate", "--cycle", OLD_CYCLES[0], "--task", "T008", "--attempt", "1")
        self.assertEqual(control.returncode, 0, control.stderr)
        annotations = self.runs / "annotations.ndjson"
        written = annotations.read_bytes()
        originals = self.originals()
        cases = {
            "unknown cycle": ("annotate", "--cycle", "20260101T000000-1", "--task", "T008", "--attempt", "2",
                              "--previous-attempt", "1", "--reason", "quality"),
            "cycle with task_start of the task": ("annotate", "--cycle", STARTED_CYCLE, "--task", "T008",
                                                  "--attempt", "4", "--previous-attempt", "3", "--reason", "quality"),
            "reason without previous attempt": ("annotate", "--cycle", OLD_CYCLES[1], "--task", "T008",
                                                "--attempt", "2", "--reason", "quality"),
            "reason outside the list": ("annotate", "--cycle", OLD_CYCLES[1], "--task", "T008", "--attempt", "2",
                                        "--previous-attempt", "1", "--reason", "unknown"),
        }
        for name, arguments in cases.items():
            with self.subTest(name):
                result = self.run_ledger(*arguments)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn(MARKER, result.stderr)
                self.assertEqual(annotations.read_bytes(), written)
                self.assertEqual(self.originals(), originals)


class SeenTests(unittest.TestCase):
    """T127 C5 and C6: what the report shows of the refused permissions, until the person marks the effect as seen."""

    def event(self, cycle, *effects, **fields):
        return {**dict.fromkeys((*telemetry.EVENT_COMMON, *telemetry.EVENT_KEYS["review"])), "task": "T008",
                "version": telemetry.EVENT_VERSION, "event": "review", "at": "2026-12-20T00:00:00Z", "cycle": cycle,
                "irreversible": [{"refusal": effect, "action": "push"} for effect in effects], **fields}

    def test_two_attempts_with_the_same_id_are_marked_by_cycle(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            runs = root / RUNS
            runs.mkdir(parents=True, mode=0o700)
            (runs / "a.events.ndjson").write_text(json.dumps(self.event("a", "3.1")) + "\n")
            self.assertEqual([row["cycle"] for row in ledger.see(root, "T008")], ["a"])
            (runs / "b.events.ndjson").write_text(json.dumps(self.event("b", "3.1", "3.2")) + "\n")
            self.assertEqual([(row["cycle"], row["refusal"]) for row in ledger.see(root, "T008")],
                             [("b", "3.1"), ("b", "3.2")])
            self.assertEqual(ledger.see(root, "T008"), [])
            with self.assertRaises((RuntimeError, ValueError)):
                ledger.see(root, "../T008")

    def test_an_earlier_event_and_a_repeated_one_add_no_notice(self):
        old = self.event("a", "3.1", version="0.19.0")
        del old["irreversible"]
        found = refusal_report.unseen([old, self.event("a", "3.1"), self.event("a", "3.1", at="2026-12-21T00:00:00Z")], [])
        self.assertEqual([(row["refusal"], row["at"]) for row in found], [("3.1", "2026-12-20T00:00:00Z")])

    def test_the_report_puts_the_five_sensitive_actions_first_and_shows_the_quantity_without_detail(self):
        item = {"tool": "Bash", "by": None, "why": None, "paths": [], "repeated": False}
        record = {"task": "T008", "cycle": "a", "session": 3, "role": "developer", "result": "accepted",
                  "denials": len(ACTIONS) + 2, "refusals": [{**item, "action": action, "why": "complex" if
                                                             action == "unknown" else None} for action in ACTIONS[::-1]]}
        rows = refusal_report.refusals([record, {**record, "session": 2, "denials": None, "refusals": None}])
        self.assertEqual({row["action"] for row in rows[:5]}, {"push", "credential", "cost", "network", "outside"})
        self.assertEqual([row["sensitive"] for row in rows], [True] * 5 + [False] * 7)
        text = "\n".join(refusal_report.markdown(rows, [], report._table))
        self.assertEqual(text.count("**sensível**"), 5)
        for expected in ("unknown (comando complexo)", "2 sem detalhe", "3.11"):
            self.assertIn(expected, text)


if __name__ == "__main__":
    unittest.main()
