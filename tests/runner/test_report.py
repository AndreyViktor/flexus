"""The baseline report gives the same bytes for the same records, in Markdown and JSON."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from runner import ledger, report
from runner.cycle.backlog import parse_tasks
from runner.records import prices, report_sections, telemetry

CHECKOUT = Path(__file__).resolve().parents[2]
# A session record without version, so the test needs no other fixture.
RECORD = {"task": "T900", "role": "developer", "attempt": 1, "harness": "codex", "model": "gpt-6.2-sol",
          "duration_seconds": 2.0, "input_tokens": 17, "cached_input_tokens": 4, "output_tokens": 2,
          "cost_usd": None, "denials": None, "result": "accepted"}


class ReportTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.root)], check=True)
        runs = self.root / ".git" / "flexus-runs"
        runs.mkdir()
        (runs / "c1.jsonl").write_text(json.dumps(RECORD) + "\n")

    def generate(self, *options):
        result = subprocess.run(
            [sys.executable, "-B", "-m", "runner.report", "--project-dir", str(self.root), *options],
            cwd=CHECKOUT, capture_output=True)
        self.assertEqual(result.returncode, 0)
        return result.stdout

    def test_the_same_records_give_the_same_bytes(self):
        for options in ((), ("--json",)):
            with self.subTest(options=options):
                self.assertEqual(self.generate(*options), self.generate(*options))

    def test_generation_uses_no_network_nor_home(self):
        def refuse(*arguments, **options):
            raise AssertionError("o relatório abriu um socket")
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, {"HOME": home}), \
                mock.patch("socket.socket", refuse):
            document = report.build(report.collect(self.root))
        self.assertEqual(document["sessions"][0]["task"], "T900")
        self.assertEqual(document["sessions"][0]["cycle"], "c1")

    def test_collect_reads_the_correction_marker_of_the_backlog(self):
        (self.root / "docs").mkdir()
        (self.root / "docs" / "TASKS.md").write_text(BACKLOG, encoding="utf-8")
        self.assertEqual(report.collect(self.root)["corrections"], {"T901": ["T900"]})

    def test_overlapping_cycles_report_the_time_gained_the_waits_and_the_refused_integrations(self):
        # T081 C7: c1 runs from 0 to 100 s, c2 from 40 to 160 s with 30 s of wait for files, and c3 alone.
        def at(cycle, second, name="session", **fields):
            return {"event": name, "cycle": cycle, "task": f"T90{cycle[1]}",
                    "at": f"2026-12-12T00:{second // 60:02}:{second % 60:02}Z", **fields}

        events = [at("c1", 0), at("c1", 100), at("c2", 40),
                  at("c2", 90, "files_wait", holders=["T901-1"], files=["x"], duration_seconds=30.0),
                  at("c2", 150, "integration", result="conflict", conflicts=["y"], shared=[]),
                  at("c2", 160, "integration", result="entered", conflicts=[], shared=[]),
                  at("c3", 500), at("c3", 510)]
        costs = [{"cycle": cycle, "estimated_cost_usd": cost} for cycle, cost in (("c1", 1.5), ("c2", 2.0), ("c3", 9.0))]
        found = report_sections.parallelism(events, costs)
        group, = found["groups"]
        self.assertEqual((group["cycles"], group["tasks"]), (["c1", "c2"], ["T901", "T902"]))
        keys = ("elapsed_seconds", "serial_seconds", "gained_seconds", "estimated_cost_usd")
        self.assertEqual([group[key]["value"] for key in keys], [160.0, 190.0, 30.0, 3.5])
        self.assertEqual([(row["task"], row["duration_seconds"]) for row in found["files_waits"]], [("T902", 30.0)])
        self.assertEqual([(row["result"], row["conflicts"]) for row in found["refused_integrations"]],
                         [("conflict", ["y"])])
        markdown = "\n".join(report._simultaneity(found))
        for text in ("Execuções simultâneas", "c1, c2", "T901-1", "conflict"):
            self.assertIn(text, markdown)

    def test_new_sections_give_the_same_bytes_in_any_run(self):
        (self.root / "docs").mkdir()
        (self.root / "docs" / "TASKS.md").write_text(BACKLOG, encoding="utf-8")
        (self.root / ".git" / "flexus-runs" / "c2.jsonl").write_text(json.dumps({**RECORD, "task": "T901"}) + "\n")
        lines = [supervised("T900", "2026-12-12T00:10:00Z", "2026-12-12T00:00:00Z", "2026-12-12T01:00:00Z")]
        supervision = self.root / ".git" / "flexus-runs" / ledger.SUPERVISION
        supervision.write_text("".join(json.dumps(line) + "\n" for line in lines))
        for options in ((), ("--json",)):
            with self.subTest(options=options):
                self.assertEqual(self.generate(*options), self.generate(*options))
        text = self.generate().decode("utf-8")
        for section in ("T901 (corrige T900)", "Supervisão importada", "Esperas e intervenções"):
            self.assertIn(section, text)


BACKLOG = ("| ID | Estado | Depende de | Entrega | Critério |\n| --- | --- | --- | --- | --- |\n"
           "| T900 | DONE | — | base | evidência |\n"
           "| T901 | DONE | — | fix | [CORRIGE:T900] evidência |\n")


def supervised(task, at, start, end, model="claude-opus-5-5", uncached=1000, output=100):
    """A line of supervision.ndjson as ledger.import_supervision writes it: one response, no cache write."""
    values = dict.fromkeys(ledger.SUPERVISION_KEYS)
    values.update(version=ledger.VERSION, task=task, to=end, response=f"msg-{at}", at=at, model=model,
                  uncached_input_tokens=uncached, cache_write_tokens=0, cache_read_tokens=0, output_tokens=output,
                  cache_write_5m_tokens=0, cache_write_1h_tokens=0)
    values["from"] = start
    return values


def estimated(at, uncached, output, model="claude-opus-5-5"):
    """The price of one response, from the table, as prices.estimate gives it to the report."""
    tokens = {"uncached_input_tokens": uncached, "cache_write_tokens": 0, "cache_read_tokens": 0,
              "output_tokens": output}
    return prices.estimate({"started_at": at, "models": {model: tokens}, "cache_write_5m_tokens": 0,
                            "cache_write_1h_tokens": 0, "responses": [[model, uncached, 0, 0, output]]}, TABLE)["usd"]


def git(root, *arguments):
    subprocess.run(["git", "-C", str(root), "-c", "commit.gpgsign=false", "-c", "user.name=t", "-c",
                    "user.email=t@t", *arguments], check=True, capture_output=True)


class CommitsTests(unittest.TestCase):
    """The task commits are read from the local Git, with each line counted once and a rename counting none."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        git(self.root, "init", "-q", "-b", "main")

    def commit(self, title, files):
        for name, lines in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("".join(f"{line}\n" for line in lines))
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", title)
        return subprocess.run(["git", "-C", str(self.root), "rev-parse", "HEAD"], check=True, capture_output=True,
                              text=True).stdout.strip()

    def test_lists_the_task_commits_by_category(self):
        hashes = [self.commit("docs(T900): planejar", {"docs/TASKS.md": range(3)}),
                  self.commit("test(T900): RED", {"tests/x.py": range(4)}),
                  self.commit("feat(T900): implementar", {"runner/x.py": range(6), "tests/x.py": range(2)}),
                  self.commit("docs(T900): aprovar", {"docs/TASKS.md": range(1)})]
        self.commit("feat(T901): outra", {"runner/y.py": range(9)})
        self.commit("chore(config): sem tarefa", {"runner/z.py": range(9)})
        size = report.build(inputs([record("T900", "developer", 1)],
                                   commits=report.commits(self.root)))["tasks"]["T900"]["size"]
        self.assertEqual(size["commits"], sorted(hashes))
        # numstat of each commit: tests 4 + (2 kept of 4, 2 removed), product 6, docs 3 + (1 kept, 2 removed).
        self.assertEqual({category: size[category] for category in ("product", "tests", "documentation")},
                         {"product": {"added": 6, "removed": 0}, "tests": {"added": 4, "removed": 2},
                          "documentation": {"added": 3, "removed": 2}})

    def test_a_pure_rename_counts_no_line(self):
        self.commit("feat(T900): criar", {"other/a.py": range(30)})
        (self.root / "runner").mkdir()
        git(self.root, "mv", "other/a.py", "runner/b.py")
        git(self.root, "commit", "-q", "-m", "feat(T901): renomear")
        found = {commit["subject"]: commit["files"] for commit in report.commits(self.root)}
        self.assertEqual(found["feat(T901): renomear"], [["0", "0", "runner/b.py"]])
        document = report.build(inputs([record("T901", "developer", 1)], commits=report.commits(self.root)))
        self.assertEqual(document["tasks"]["T901"]["size"]["product"], {"added": 0, "removed": 0})
        self.assertEqual(document["tasks"]["T901"]["per_thousand_lines"], report.INSUFFICIENT)

    def test_the_old_title_counts_and_a_mention_of_the_id_does_not(self):
        # T053 C4: "T900 Implementa x" is the old title and counts; "docs(specs): especificar T900" only cites T900.
        first = self.commit("docs(T900): planejar", {"docs/TASKS.md": range(3)})
        old = self.commit("T900 Implementa x", {"runner/x.py": range(5)})
        self.commit("docs(specs): especificar T900", {"docs/specs.md": range(7)})
        size = report.build(inputs([record("T900", "developer", 1)],
                                   commits=report.commits(self.root)))["tasks"]["T900"]["size"]
        self.assertEqual(size["commits"], sorted([first, old]))
        self.assertEqual((size["product"]["added"], size["documentation"]["added"]), (5, 3))


TABLE = prices.load_table()
PATHS = report.load_paths()


def record(task, role, session, cycle="c1", **values):
    base = {key: None for key in telemetry.KEYS}
    base.update(version=telemetry.VERSION, cycle=cycle, task=task, role=role, stage=session, session=session,
                attempt=1, harness="claude-code", model="m1", effort="low", duration_seconds=10.0,
                input_tokens=100, output_tokens=10, partial=False, result="accepted")
    base.update(values)
    return base


def event(name, at, task="T900", cycle="c1", **values):
    base = dict.fromkeys((*telemetry.EVENT_COMMON, *telemetry.EVENT_KEYS[name]))
    base.update(version=telemetry.EVENT_VERSION, event=name, at=at, cycle=cycle, task=task, **values)
    return base


def inputs(records, events=(), tasks=None, commits=()):
    return {"records": list(records), "events": list(events), "tasks": tasks or {}, "prices": TABLE,
            "paths": PATHS, "commits": list(commits)}


class BuildTests(unittest.TestCase):
    def test_order_of_records_and_events_does_not_change_the_document(self):
        records = [record("T900", "developer", 1), record("T900", "reviewer", 2, model="m2")]
        events = [event("task_start", "2026-01-01T00:00:00Z", task_attempt=1, purpose="implementation"),
                  event("task_end", "2026-01-01T00:01:00Z")]
        first = report.build(inputs(records, events))
        second = report.build(inputs(records[::-1], events[::-1]))
        self.assertEqual(json.dumps(first, sort_keys=True), json.dumps(second, sort_keys=True))
        self.assertEqual(report.markdown(first), report.markdown(second))

    def test_resolved_refusals_have_their_section_without_the_denied_session(self):
        item = {"tool": "Bash", "by": "classifier", "action": "delete", "paths": ["a.txt"], "repeated": False}
        records = [record("T900", "developer", 1, refusals=[item]),
                   record("T900", "developer", 2, result="denied", refusals=[{**item, "action": "push"}]),
                   record("T900", "developer", 3, result=None, refusals=[item]), record("T900", "reviewer", 4)]
        document = report.build(inputs(records))
        self.assertEqual(document["refusals"], [{
            "task": "T900", "cycle": "c1", "session": 1, "role": "developer", "tool": "Bash", "by": "classifier",
            "action": "delete", "paths": ["a.txt"]}])
        self.assertIn("## Recusas resolvidas", report.markdown(document))
        self.assertNotIn("Recusas resolvidas", report.markdown(report.build(inputs([record("T900", "tester", 1)]))))

    def test_a_cycle_that_opened_no_task_changes_nothing(self):
        # T100 C8
        records = [record("T900", "developer", 1)]
        events = [event("task_start", "2026-01-01T00:00:00Z", task_attempt=1, purpose="implementation"),
                  event("task_end", "2026-01-01T00:01:00Z")]
        idle = [event("cycle_start", "2026-01-02T00:00:00Z", task=None, cycle="c9", purpose="implementation"),
                event("gate", "2026-01-02T00:01:00Z", task=None, cycle="c9", gate="stable", status="FAIL"),
                event("cycle_end", "2026-01-02T00:01:00Z", task=None, cycle="c9", result="stopped",
                      cause="configuration")]
        self.assertEqual(report.build(inputs(records, events + idle)), report.build(inputs(records, events)))

    def test_groups_count_records_and_missing_values(self):
        records = [record("T900", "developer", 1, cycle=None), record("T901", "tester", 1, input_tokens=None)]
        document = report.build(inputs(records))
        self.assertEqual(set(document["groups"]["role"]), {"developer", "tester"})
        self.assertEqual(document["groups"]["task_attempt"]["null"]["records"], 2)
        tokens = document["groups"]["model"]["m1"]["input_tokens"]
        self.assertEqual((tokens["value"], tokens["sessions"], tokens["of"]), (100, 1, 2))
        self.assertEqual(document["groups"]["model"]["m1"]["missing"]["input_tokens"], 1)

    def test_time_is_split_by_part_and_absent_without_events(self):
        records = [record("T900", "developer", 1, duration_seconds=20.0), record("T901", "developer", 1, cycle="c2")]
        events = [event("task_start", "2026-01-01T00:00:00Z", task_attempt=1),
                  event("gate", "2026-01-01T00:00:30Z", gate="runner", duration_seconds=5.0),
                  event("gate", "2026-01-01T00:00:40Z", gate="config", duration_seconds=3.0),
                  event("red", "2026-01-01T00:00:50Z", gate="runner", duration_seconds=2.0),
                  event("task_end", "2026-01-01T00:01:40Z")]
        rows = {row["task"]: row for row in report.build(inputs(records, events))["time"]}
        self.assertEqual((rows["T900"]["total"], rows["T900"]["sessions"], rows["T900"]["red"]), (100.0, 20.0, 2.0))
        self.assertEqual(rows["T900"]["gates"], {"config": 3.0, "runner": 5.0})
        self.assertEqual(rows["T900"]["runner"], 70.0)
        self.assertEqual(rows["T901"]["origin"], report.ABSENT)

    def test_overlapping_gates_count_once_in_the_time_of_the_runner(self):
        # C5: gates of 10-40 s and 10-50 s take 40 s of a 60 s attempt with 10 s of sessions.
        records = [record("T900", "developer", 1, duration_seconds=10.0)]
        events = [event("task_start", "2026-01-01T00:00:00Z", task_attempt=1),
                  event("gate", "2026-01-01T00:00:40Z", gate="runner", duration_seconds=30.0,
                        started_at="2026-01-01T00:00:10Z", finished_at="2026-01-01T00:00:40Z"),
                  event("gate", "2026-01-01T00:00:50Z", gate="worktrees", duration_seconds=40.0,
                        started_at="2026-01-01T00:00:10Z", finished_at="2026-01-01T00:00:50Z"),
                  event("task_end", "2026-01-01T00:01:00Z")]
        row, = report.build(inputs(records, events))["time"]
        self.assertEqual(row["gates"], {"runner": 30.0, "worktrees": 40.0})
        self.assertEqual((row["gates_elapsed"], row["runner"]), (40.0, 10.0))

    def test_quality_and_insufficient_sample(self):
        events = []
        for index in range(report.MINIMUM_TASKS):
            task = f"T9{index:02d}"
            events.append(event("review", f"2026-01-01T00:0{index}:00Z", task=task, round=1,
                                verdict="approved" if index else "changes_requested",
                                category={"regression": 1}, origin={"testing": 1}))
        events.append(event("task_start", "2026-01-01T00:00:00Z", task="T900", task_attempt=2, previous_attempt=1,
                            reason="quality"))
        events.append(event("task_start", "2026-01-01T00:09:00Z", task="T900", task_attempt=2, previous_attempt=1,
                            reason="quality"))
        records = [record(f"T9{index:02d}", "reviewer", 1) for index in range(report.MINIMUM_TASKS)]
        quality = report.build(inputs(records, events))["quality"]
        self.assertEqual(quality["first_review"]["percent"], 80.0)
        self.assertEqual(quality["restarts"], {"quality": 1})
        self.assertEqual(quality["findings"]["category"], {"regression": report.MINIMUM_TASKS})
        few = report.build(inputs(records[:1], events[:1]))["quality"]
        self.assertEqual(few["first_review"]["percent"], report.INSUFFICIENT)
        self.assertEqual(report.build(inputs(records[:1]))["quality"]["unclassified_reviews"], 1)

    def test_size_and_cost_per_thousand_lines(self):
        commits = [{"hash": "a" * 40, "subject": "feat(T900): x",
                    "files": [["15", "1", "runner/x.py"], ["5", "0", "tests/x.py"], ["50", "0", "docs/x.md"],
                              ["9", "0", "other/x"], ["-", "-", "img.png"]]},
                   {"hash": "b" * 40, "subject": "feat(T901): y", "files": [["19", "0", "runner/y.py"]]}]
        document = report.build(inputs([record("T900", "developer", 1), record("T901", "developer", 1)],
                                       commits=commits))
        size = document["tasks"]["T900"]["size"]
        self.assertEqual((size["product"]["added"], size["tests"]["added"], size["documentation"]["added"],
                          size["unclassified"]["added"], size["binary"]), (15, 5, 50, 9, 1))
        self.assertEqual(size["commits"], ["a" * 40])
        self.assertEqual(document["tasks"]["T900"]["per_thousand_lines"]["input_tokens"], 5000.0)
        self.assertEqual(document["tasks"]["T901"]["per_thousand_lines"], report.INSUFFICIENT)

    def test_path_table_classifies_and_refuses_unknown_category(self):
        expected = {"tests/x.py": "tests", "docs/x.md": "documentation", "methodology/x.md": "documentation",
                    "README.md": "documentation", "runner/x.py": "product", "schemas/x.json": "product",
                    "quality-gates/x.json": "product", "defaults/x.json": "product", "templates/x.md": "product",
                    "agents/x.md": "product", "other/x": report.UNCLASSIFIED}
        self.assertEqual({path: report.classify(path, PATHS) for path in expected}, expected)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "paths.json"
            path.write_text(json.dumps({"version": "x", "rules": [{"prefix": "a/", "category": "other"}]}))
            with self.assertRaises(ValueError):
                report.load_paths(path)

    def test_indicator_separates_states_and_reports_notices(self):
        records = [record(task, "developer", 1) for task in ("T900", "T901", "T902", "T903")]
        tasks = {"T900": ["DONE", None], "T901": ["DONE", "ACEITE_PENDENTE"], "T902": ["DONE", "ACEITO"],
                 "T903": ["TODO", None]}
        document = report.build(inputs(records, tasks=tasks))
        self.assertEqual({name: row["tasks"] for name, row in document["indicator"].items()},
                         {"DONE": ["T900"], "DONE + ACEITE_PENDENTE": ["T901"], "DONE + ACEITO": ["T902"],
                          "defeito posterior": []})
        for notice in report.NOTICES:
            self.assertIn(notice, report.markdown(document))
            self.assertIn(notice, document["notices"])


def versioned(version, session, **values):
    """A record of an earlier version, normalized as telemetry.load reads it."""
    full = record("T900", "developer", session, **values)
    kept = {key: value for key, value in full.items() if key not in telemetry.ADDED.get(version, ())}
    return telemetry.normalize({**kept, "version": version})


class CorrectionTests(unittest.TestCase):
    """Cases of the plan asked by the review of T031."""

    def test_groups_hold_the_sessions_of_each_value(self):
        records = [record("T900", "planner", 1, model="m1", effort="low"),
                   record("T900", "developer", 2, model="m2", effort="high"),
                   record("T900", "tester", 3, cycle="c2", model="m1", effort="high"),
                   record("T900", "reviewer", 4, cycle="c2", model="m2", effort=None),
                   record("T901", "developer", 1, cycle="c3", model=None, effort="low")]
        events = [event("task_start", "2026-01-01T00:00:00Z", task_attempt=1, purpose="implementation"),
                  event("task_start", "2026-01-02T00:00:00Z", cycle="c2", task_attempt=2, previous_attempt=1,
                        reason="quality", purpose="implementation"),
                  event("task_start", "2026-01-03T00:00:00Z", task="T901", cycle="c3", task_attempt=1,
                        purpose="experiment")]
        groups = report.build(inputs(records, events))["groups"]
        members = {dimension: {value: group["records"] for value, group in values.items()}
                   for dimension, values in groups.items()}
        self.assertEqual(members["task_attempt"], {"1": 3, "2": 2})
        self.assertEqual(members["purpose"], {"experiment": 1, "implementation": 4})
        self.assertEqual(members["model"], {"m1": 2, "m2": 2, "null": 1})
        self.assertEqual(members["effort"], {"high": 2, "low": 2, "null": 1})
        self.assertEqual(members["role"], {"developer": 2, "planner": 1, "reviewer": 1, "tester": 1})
        self.assertEqual(groups["model"]["null"]["missing"]["model"], 1)
        self.assertEqual(groups["effort"]["null"]["missing"]["effort"], 1)

    def test_task_not_comparable_is_shown_in_sessions_and_groups(self):
        # T036 C5: the authorization of previous attempts reaches the report; a 0.5.0 task_start shows null.
        records = [record("T900", "developer", 1), record("T901", "developer", 1, cycle="c2"),
                   record("T902", "developer", 1, cycle="c3")]
        old = {**event("task_start", "2026-01-03T00:00:00Z", task="T902", cycle="c3", task_attempt=1),
               "version": "0.5.0"}
        del old["comparable"]
        events = [event("task_start", "2026-01-01T00:00:00Z", task_attempt=2, comparable=False),
                  event("task_start", "2026-01-02T00:00:00Z", task="T901", cycle="c2", task_attempt=1,
                        comparable=True), old]
        document = report.build(inputs(records, events))
        shown = {session["task"]: session["comparable"] for session in document["sessions"]}
        self.assertEqual(shown, {"T900": False, "T901": True, "T902": None})
        self.assertEqual({value: group["records"] for value, group in document["groups"]["comparable"].items()},
                         {"false": 1, "true": 1, "null": 1})
        self.assertIn("comparable", report.markdown(document))

    def test_values_keep_their_origin_across_versions(self):
        estimated = {"usd": 1.5, "prices": "gravada", "approximate": [], "reason": None}
        records = [telemetry.normalize(RECORD),
                   versioned("0.2.0", session=2, stage=2), versioned("0.3.0", session=3, stage=3),
                   versioned("0.4.0", session=4, stage=4),
                   versioned("0.5.0", session=5, stage=5, partial=True, input_tokens=None, estimated_cost=estimated,
                             max_context_tokens=900, tool_output={"Bash": {"chars": 40}, "Read": {"chars": 2}},
                             reads={"a.py": ["x", "x"]})]
        records[0] = {**records[0], "cycle": "c1"}
        events = [event("task_start", "2026-01-01T00:00:00Z", task_attempt=1),
                  event("recovery", "2026-01-01T00:01:00Z", session=5, cause="gate"),
                  event("recovery", "2026-01-01T00:02:00Z", session=5, cause="gate")]
        document = report.build(inputs(records, events))
        last = next(s for s in document["sessions"] if s["estimated_cost_usd"]["value"] == 1.5)
        self.assertEqual(last["estimated_cost_usd"]["origin"], report.ESTIMATED)
        self.assertEqual(last["prices"], "gravada")
        self.assertEqual(last["input_tokens"], {"value": None, "origin": report.ABSENT})
        self.assertEqual(last["max_context_tokens"], {"value": 900, "origin": report.REPORTED})
        self.assertEqual(last["recoveries"], {"value": 2, "origin": report.MEASURED})
        self.assertEqual(last["repeated_reads"], {"value": None, "origin": report.ABSENT})
        self.assertEqual(last["tool_output"], {"value": {"Bash": 40, "Read": 2}, "origin": report.MEASURED})
        self.assertEqual(last["duration_seconds"]["origin"], report.MEASURED)
        # Without models nor date, prices.estimate gives no value for the other records.
        self.assertTrue(all(s["estimated_cost_usd"]["origin"] == report.ABSENT
                            for s in document["sessions"] if s is not last))
        total = document["groups"]["task"]["T900"]
        self.assertEqual((total["records"], total["partial_tokens"]), (5, 1))
        self.assertEqual((total["input_tokens"]["value"], total["input_tokens"]["sessions"]), (17 + 300, 4))
        self.assertEqual(total["estimated_cost_usd"]["value"], 1.5)
        self.assertEqual(total["recoveries"]["value"], 2)
        self.assertEqual(total["tool_output"]["value"], {"Bash": 40, "Read": 2})
        self.assertEqual(total["missing"]["input_tokens"], 1)

    def test_cost_comes_from_the_price_table_unless_recorded(self):
        models = {"claude-opus-5-5": {"uncached_input_tokens": 1000, "cache_write_tokens": 0,
                                      "cache_read_tokens": 0, "output_tokens": 100}}
        priced = record("T900", "developer", 1, model="claude-opus-5-5", models=models,
                        started_at="2026-12-12T00:00:00Z", ended_at="2026-12-12T00:01:00Z")
        expected = prices.estimate(priced, TABLE)
        self.assertIsNotNone(expected["usd"])
        session = report.build(inputs([priced]))["sessions"][0]
        self.assertEqual(session["estimated_cost_usd"], {"value": expected["usd"], "origin": report.ESTIMATED})
        self.assertEqual(session["prices"], TABLE["version"])
        recorded = {"usd": expected["usd"] + 1, "prices": "gravada", "approximate": [], "reason": None}
        session = report.build(inputs([{**priced, "estimated_cost": recorded}]))["sessions"][0]
        self.assertEqual(session["estimated_cost_usd"]["value"], expected["usd"] + 1)
        self.assertEqual(session["prices"], "gravada")

    def test_a_resumed_attempt_sums_both_cycles(self):
        records = [record("T900", "developer", 1, duration_seconds=10.0),
                   record("T900", "reviewer", 2, cycle="c2", duration_seconds=5.0)]
        events = [event("task_start", "2026-01-01T00:00:00Z", task_attempt=1),
                  event("interruption", "2026-01-01T00:00:30Z", cause="limit"),
                  event("task_start", "2026-01-02T00:00:00Z", cycle="c2", task_attempt=1),
                  event("task_end", "2026-01-02T00:00:20Z", cycle="c2")]
        rows = report.build(inputs(records, events))["time"]
        self.assertEqual([(row["task_attempt"], row["total"], row["sessions"], row["runner"]) for row in rows],
                         [(1, 50.0, 15.0, 35.0)])

    def test_indicator_sums_every_attempt_recovery_and_correction(self):
        records = [record("T900", "developer", 1, input_tokens=100, duration_seconds=1.0),
                   record("T900", "developer", 2, attempt=2, input_tokens=200, duration_seconds=2.0),
                   record("T900", "reviewer", 3, input_tokens=300, duration_seconds=3.0),
                   record("T900", "developer", 4, input_tokens=400, duration_seconds=4.0),
                   record("T900", "developer", 1, cycle="c2", input_tokens=500, duration_seconds=5.0,
                          cost_usd=0.5),
                   record("T900", "reviewer", 2, cycle="c3", input_tokens=600, duration_seconds=6.0)]
        events = [event("task_start", "2026-01-01T00:00:00Z", task_attempt=1),
                  event("recovery", "2026-01-01T00:01:00Z", session=1, cause="gate"),
                  event("correction", "2026-01-01T00:02:00Z", round=1, findings=1, review="r"),
                  event("task_start", "2026-01-02T00:00:00Z", cycle="c2", task_attempt=2, previous_attempt=1,
                        reason="cancelled"),
                  event("task_start", "2026-01-03T00:00:00Z", cycle="c3", task_attempt=2)]
        row = report.build(inputs(records, events, tasks={"T900": ["DONE", None]}))["indicator"]["DONE"]
        self.assertEqual((row["tasks"], row["records"]), (["T900"], 6))
        self.assertEqual(row["input_tokens"]["value"], 2100)
        self.assertEqual(row["duration_seconds"]["value"], 21.0)
        self.assertEqual((row["cost_usd"]["value"], row["cost_usd"]["sessions"]), (0.5, 1))
        self.assertEqual(row["recoveries"]["value"], 1)

    def test_quality_counts_rounds_restarts_and_origins(self):
        events = [event("task_start", "2026-01-01T00:00:00Z", task_attempt=2, previous_attempt=1, reason="quality"),
                  event("task_start", "2026-01-02T00:00:00Z", task="T901", task_attempt=3, previous_attempt=2,
                        reason="cancelled"),
                  event("review", "2026-01-01T00:01:00Z", round=1, verdict="changes_requested",
                        category={"missing_coverage": 2}, origin={"implementation": 2}),
                  event("correction", "2026-01-01T00:02:00Z", round=1, findings=2, review="r1"),
                  event("review", "2026-01-01T00:03:00Z", round=2, verdict="changes_requested",
                        category={"defective_test": 1}, origin={"testing": 1}),
                  event("correction", "2026-01-01T00:04:00Z", round=2, findings=1, review="r2"),
                  event("review", "2026-01-01T00:05:00Z", round=3, verdict="approved")]
        records = [record("T900", "reviewer", index) for index in (1, 2, 3)] + [record("T901", "developer", 1)]
        quality = report.build(inputs(records, events))["quality"]
        self.assertEqual(quality["corrections"], 2)
        self.assertEqual(quality["restarts"], {"cancelled": 1, "quality": 1})
        self.assertEqual(quality["findings"], {"origin": {"implementation": 2, "testing": 1},
                                               "category": {"defective_test": 1, "missing_coverage": 2}})
        self.assertEqual(quality["unclassified_reviews"], 0)

    def test_percent_needs_the_minimum_in_document_and_markdown(self):
        def approval(count):
            records = [record(f"T9{index:02d}", "reviewer", 1) for index in range(count)]
            events = [event("review", "2026-01-01T00:00:00Z", task=f"T9{index:02d}", round=1,
                            verdict="approved" if index else "changes_requested") for index in range(count)]
            document = report.build(inputs(records, events))
            return document["quality"]["first_review"]["percent"], report.markdown(document)
        for count, expected in ((1, report.INSUFFICIENT), (report.MINIMUM_TASKS, 80.0),
                                (report.MINIMUM_TASKS + 1, round(100 * report.MINIMUM_TASKS
                                                                 / (report.MINIMUM_TASKS + 1), 1))):
            with self.subTest(count=count):
                percent, text = approval(count)
                self.assertEqual(percent, expected)
                self.assertIn(f"Aprovação na primeira revisão: {{", text)
                self.assertIn(f'"percent": {json.dumps(expected, ensure_ascii=False)}', text)

    def test_model_and_effort_groups_compare_quality_and_size(self):
        records = [record("T900", "developer", 1, model="m1", effort="low"),
                   record("T900", "reviewer", 2, model="m1", effort="low"),
                   record("T901", "developer", 1, model="m2", effort="high", input_tokens=200),
                   record("T901", "developer", 2, attempt=2, model="m2", effort="high", input_tokens=200,
                          estimated_cost={"usd": 0.25, "prices": "p", "approximate": [], "reason": None}),
                   record("T901", "reviewer", 3, model="m2", effort="high"),
                   record("T901", "reviewer", 4, attempt=2, model="m2", effort="high")]
        events = [event("task_start", "2026-01-01T00:00:00Z", task="T901", task_attempt=1),
                  event("review", "2026-01-01T00:00:00Z", round=1, verdict="approved"),
                  event("review", "2026-01-01T00:00:00Z", task="T901", round=1, verdict="changes_requested"),
                  event("correction", "2026-01-01T00:01:00Z", task="T901", round=1, findings=1, review="r"),
                  event("recovery", "2026-01-01T00:02:00Z", task="T901", session=2, cause="gate"),
                  event("review", "2026-01-01T00:03:00Z", task="T901", round=2, verdict="approved")]
        commits = [{"hash": "a" * 40, "subject": "feat(T900): x", "files": [["40", "0", "runner/x.py"]]},
                   {"hash": "b" * 40, "subject": "feat(T901): y", "files": [["10", "0", "runner/y.py"]]}]
        groups = report.build(inputs(records, events, commits=commits))["groups"]
        for dimension, first, second in (("model", "m1", "m2"), ("effort", "low", "high")):
            with self.subTest(dimension=dimension):
                one, two = groups[dimension][first], groups[dimension][second]
                self.assertEqual(one["per_thousand_lines"]["input_tokens"], 5000.0)
                self.assertEqual(two["per_thousand_lines"], report.INSUFFICIENT)
                self.assertEqual((one["first_review"]["approved"], one["first_review"]["tasks"]), (1, 1))
                self.assertEqual((two["first_review"]["approved"], two["first_review"]["tasks"]), (0, 1))
                self.assertEqual((one["corrections"], two["corrections"]), (0, 1))
                self.assertEqual(one["rework"], {"sessions": 0, "estimated_cost_usd": 0.0})
                self.assertEqual(two["rework"], {"sessions": 2, "estimated_cost_usd": 0.25})
                self.assertEqual(two["recoveries"]["value"], 1)

    def test_an_attempt_without_task_end_is_in_progress(self):
        # T053 C1: the open attempt runs to the end of its partial session, 80 s, and the Runner keeps 5 s.
        records = [record("T900", "developer", 1, duration_seconds=40.0, started_at="2026-01-01T00:00:00Z",
                          ended_at="2026-01-01T00:00:40Z"),
                   record("T900", "reviewer", 2, duration_seconds=30.0, started_at="2026-01-01T00:00:50Z",
                          ended_at=None, partial=True)]
        events = [event("task_start", "2026-01-01T00:00:00Z", task_attempt=1),
                  event("gate", "2026-01-01T00:00:30Z", gate="runner", duration_seconds=5.0)]
        document = report.build(inputs(records, events))
        row, = document["time"]
        self.assertIs(row.get("in_progress"), True)
        self.assertEqual((row["total"], row["sessions"], row["runner"]), (80.0, 70.0, 5.0))
        self.assertIn("em andamento", report.markdown(document))

    def test_each_session_belongs_to_the_attempt_that_opened_it(self):
        # T053 C2: two attempts in one cycle; session 1 (50 s) belongs to attempt 1, session 2 (30 s) to attempt 2.
        records = [record("T900", "developer", 1, duration_seconds=50.0),
                   record("T900", "reviewer", 2, attempt=2, duration_seconds=30.0)]
        events = [event("task_start", "2026-01-01T00:00:00Z", task_attempt=1),
                  event("session", "2026-01-01T00:00:01Z", session=1),
                  event("task_end", "2026-01-01T00:01:40Z"),
                  event("task_start", "2026-01-01T00:03:20Z", task_attempt=2),
                  event("session", "2026-01-01T00:03:21Z", session=2),
                  event("task_end", "2026-01-01T00:04:20Z")]
        document = report.build(inputs(records, events))
        rows = [(row["task_attempt"], row["total"], row["sessions"], row["runner"]) for row in document["time"]]
        self.assertEqual(rows, [(1, 100.0, 50.0, 50.0), (2, 60.0, 30.0, 30.0)])
        self.assertEqual({s["role"]: s["task_attempt"] for s in document["sessions"]},
                         {"developer": 1, "reviewer": 2})

    def test_rework_and_configuration_count_only_their_group(self):
        # T053 C3: the Haiku tester has no rework; the second developer and the second reviewer, both Opus, do.
        records = [record("T900", "tester", 1, model="claude-haiku-5-5", effort="low"),
                   record("T900", "developer", 2, model="claude-opus-5-5", effort="high"),
                   record("T900", "reviewer", 3, model="claude-opus-5-5", effort="high"),
                   record("T900", "developer", 4, model="claude-opus-5-5", effort="high"),
                   record("T900", "reviewer", 5, model="claude-opus-5-5", effort="high")]
        events = [event("task_start", "2026-01-01T00:00:00Z", task_attempt=1),
                  event("review", "2026-01-01T00:01:00Z", round=1, verdict="changes_requested"),
                  event("correction", "2026-01-01T00:02:00Z", round=1, findings=1, review="r1"),
                  event("review", "2026-01-01T00:03:00Z", round=2, verdict="approved")]
        groups = report.build(inputs(records, events))["groups"]
        self.assertEqual(groups["model"]["claude-haiku-5-5"]["rework"]["sessions"], 0)
        self.assertEqual(groups["model"]["claude-opus-5-5"]["rework"]["sessions"], 2)
        # The configuration is papel/modelo/esforço; the tester's group holds the correction and the first review.
        configuration = {key.split("/")[0]: group for key, group in groups["configuration"].items()}
        tester = configuration["tester"]
        self.assertEqual((tester["corrections"], tester["first_review"]["approved"], tester["first_review"]["tasks"]),
                         (1, 0, 1))
        self.assertEqual(tester["rework"]["sessions"], 0)
        self.assertEqual(configuration["developer"]["rework"]["sessions"], 1)


class BacklogTests(unittest.TestCase):
    """C7 and C8: findings sent to the backlog apart from corrections and rework, and the cut of the severity rule."""

    def test_backlog_findings_and_review_rule_per_task_and_model(self):
        def review(task, at, role="reviewer", verdict="approved", number=1, medium=0, low=0, **values):
            return event("review", at, task=task, role=role, round=number, verdict=verdict,
                         severity={"high": 0, "medium": medium, "low": low, "note": 1}, **values)

        new = {"handoff_version": "0.4.0"}
        records = [record("T900", "developer", 1), record("T900", "developer", 2, attempt=2),
                   record("T901", "developer", 1, model="m2"), record("T902", "developer", 1, model="m3")]
        events = [review("T900", "2026-01-01T00:00:00Z", verdict="changes_requested", medium=4, **new),
                  event("correction", "2026-01-01T00:01:00Z", task="T900", round=1, findings=1, review="r"),
                  review("T900", "2026-01-01T00:02:00Z", number=2, **new),
                  # Each role counts its last approval once.
                  review("T901", "2026-01-01T00:00:00Z", medium=5, **new),
                  review("T901", "2026-01-01T00:01:00Z", number=2, medium=1, low=2, **new),
                  review("T901", "2026-01-01T00:02:00Z", role="second_reviewer", number=2, low=1, **new),
                  review("T902", "2026-01-01T00:00:00Z", low=3)]
        document = report.build(inputs(records, events))
        found = {task: (row["quality"]["backlog_findings"], row["quality"]["corrections"],
                        row["quality"]["review_rule"]) for task, row in document["tasks"].items()}
        self.assertEqual(found, {"T900": (0, 1, "0.4.0"), "T901": (4, 0, "0.4.0"), "T902": (0, 0, None)})
        models = {name: (row["backlog_findings"], row["corrections"], row["rework"]["sessions"])
                  for name, row in document["groups"]["model"].items()}
        self.assertEqual(models, {"m1": (0, 1, 1), "m2": (4, 0, 0), "m3": (0, 0, 0)})
        self.assertEqual(set(document["groups"]["review_rule"]), {"0.4.0", "null"})
        self.assertEqual(document["quality"]["backlog_findings"], 4)
        text = report.markdown(document)
        for expected in ("achados no backlog", "Achados enviados ao backlog: 4", "## Por review_rule",
                         "Corte da regra de severidade"):
            self.assertIn(expected, text)


class CorrectionMarkerTests(unittest.TestCase):
    """C1: a task DONE that corrects an earlier one leaves its state row for the 'defeito posterior' row."""

    def test_the_marker_names_each_corrected_task_once(self):
        markdown = ("| ID | Estado | Depende de | Entrega | Critério |\n| --- | --- | --- | --- | --- |\n"
                    "| T900 | DONE | — | base | evidência |\n"
                    "| T901 | DONE | — | fix | [CORRIGE:T900] evidência |\n"
                    "| T902 | DONE | — | fix | [CORRIGE:T900] [CORRIGE:T900] |\n")
        found = {task.id: task.corrects for task in parse_tasks(markdown)}
        self.assertEqual(found, {"T900": (), "T901": ("T900",), "T902": ("T900",)})

    def test_a_correction_leaves_its_state_row(self):
        records = [record("T900", "developer", 1), record("T901", "developer", 2, cycle="c2")]
        tasks = {"T900": ["DONE", None], "T901": ["DONE", "ACEITO"]}
        document = report.build({**inputs(records, tasks=tasks), "corrections": {"T901": ["T900"]}})
        indicator = document["indicator"]
        self.assertEqual(indicator["DONE + ACEITO"]["tasks"], [])
        self.assertEqual(indicator["DONE"]["tasks"], ["T900"])
        self.assertEqual((indicator["defeito posterior"]["tasks"], indicator["defeito posterior"]["corrects"]),
                         (["T901"], {"T901": ["T900"]}))
        row = next(line for line in report.markdown(document).splitlines() if line.startswith("| defeito posterior"))
        self.assertIn("T901 (corrige T900)", row)
        without = report.build(inputs(records, tasks=tasks))["indicator"]
        self.assertEqual(without["defeito posterior"]["tasks"], [])


class SupervisionTests(unittest.TestCase):
    """C2: the supervision is priced by window and shown apart from sessions, groups, tasks, time and indicator."""

    def test_each_window_has_its_responses_and_cost(self):
        start, end = "2026-12-12T00:00:00Z", "2026-12-12T01:00:00Z"
        lines = [supervised("T900", "2026-12-12T00:10:00Z", start, end),
                 supervised("T900", "2026-12-12T00:20:00Z", start, end, output=200),
                 supervised("T901", "2026-12-12T02:10:00Z", "2026-12-12T02:00:00Z", "2026-12-12T03:00:00Z",
                            model="modelo-fora-da-tabela")]
        records = [record("T900", "developer", 1), record("T901", "developer", 2, cycle="c2")]
        plain = report.build(inputs(records))
        document = report.build({**inputs(records), "supervision": lines})
        windows = {(window["task"], window["from"]): window for window in document["supervision"]["windows"]}
        first = windows[("T900", start)]
        self.assertEqual((first["to"], first["responses"], first["priced_responses"]), (end, 2, 2))
        expected = estimated("2026-12-12T00:10:00Z", 1000, 100) + estimated("2026-12-12T00:20:00Z", 1000, 200)
        self.assertAlmostEqual(first["estimated_cost_usd"]["value"], expected, places=6)
        self.assertEqual((first["uncached_input_tokens"]["value"], first["output_tokens"]["value"]), (2000, 300))
        total = document["supervision"]["tasks"]["T900"]
        self.assertEqual((total["responses"], total["output_tokens"]["value"]), (2, 300))
        self.assertAlmostEqual(total["estimated_cost_usd"]["value"], expected, places=6)
        self.assertEqual(windows[("T901", "2026-12-12T02:00:00Z")]["priced_responses"], 0)
        for key in ("sessions", "groups", "tasks", "time", "indicator"):
            with self.subTest(key=key):
                self.assertEqual(document[key], plain[key])


class LifecycleTests(unittest.TestCase):
    """C3: waits and interventions per task, the wait time measured and apart from the session time."""

    def test_waits_and_interventions_are_counted_per_task(self):
        records = [record("T900", "developer", 1, duration_seconds=20.0),
                   record("T900", "reviewer", 2, duration_seconds=30.0),
                   record("T901", "developer", 3, duration_seconds=5.0),
                   record("T902", "developer", 4, cycle="c4", duration_seconds=5.0)]
        events = [event("task_start", "2026-01-01T00:00:00Z", task_attempt=1),
                  event("wait", "2026-01-01T00:01:00Z", cause="limit", provider="claude-code",
                        resumes_at="2026-01-01T00:03:00Z", count=1),
                  event("wait_end", "2026-01-01T00:03:00Z", cause="limit", provider="claude-code",
                        started_at="2026-01-01T00:01:00Z", duration_seconds=120.0),
                  event("resume", "2026-01-01T00:03:00Z", previous_state="waiting", cause="limit",
                        stopped_at="2026-01-01T00:01:00Z"),
                  event("configuration", "2026-01-01T00:03:01Z", commits=[], roles=[]),
                  event("pause", "2026-01-01T00:04:00Z", previous_state="running"),
                  event("cancel", "2026-01-01T00:05:00Z", previous_state="running", reason="test"),
                  event("task_end", "2026-01-01T00:06:00Z", result=telemetry.HUMAN_WAIT, commit="a",
                        acceptance_pending=False),
                  event("task_start", "2026-01-02T00:00:00Z", cycle="c2", task_attempt=2),
                  event("task_end", "2026-01-02T00:01:00Z", cycle="c2", result=telemetry.DONE, commit="b",
                        acceptance_pending=True),
                  event("cycle_end", "2026-01-02T00:02:00Z", cycle="c2", result=telemetry.STOPPED, code=None,
                        cause="failure"),
                  event("pause", "2026-01-03T00:00:00Z", task="T901", cycle="c3", previous_state="running")]
        document = report.build(inputs(records, events))
        row = document["lifecycle"]["T900"]
        self.assertEqual(row["interventions"], {"human_wait": 1, "acceptance": 1, "pause": 1, "cancel": 1,
                                                "configuration": 1, "stop": 1})
        self.assertEqual(document["lifecycle"]["T901"]["interventions"]["pause"], 1)
        self.assertEqual(row["wait_seconds"], {"value": 120.0, "origin": report.MEASURED})
        self.assertEqual(row["session_seconds"]["value"], 50.0)
        self.assertEqual(row["events"]["wait"], 1)
        self.assertEqual(document["lifecycle"]["T902"]["wait_seconds"], {"value": None, "origin": report.ABSENT})
        without_lifecycle = [item for item in events if item["event"] not in telemetry.LIFECYCLE]
        self.assertEqual(document["time"], report.build(inputs(records, without_lifecycle))["time"])


class OrderTests(unittest.TestCase):
    """C4: the same input gives the same bytes in any order, with supervision, marker and lifecycle events."""

    def test_new_inputs_in_any_order_give_the_same_bytes(self):
        start, end = "2026-12-12T00:00:00Z", "2026-12-12T01:00:00Z"
        records = [record("T900", "developer", 1), record("T901", "reviewer", 2, cycle="c2")]
        events = [event("task_start", "2026-01-01T00:00:00Z", task_attempt=1),
                  event("wait", "2026-01-01T00:01:00Z", cause="limit", provider="claude-code",
                        resumes_at="2026-01-01T00:03:00Z", count=1),
                  event("wait_end", "2026-01-01T00:03:00Z", cause="limit", provider="claude-code",
                        started_at="2026-01-01T00:01:00Z", duration_seconds=120.0)]
        supervision = [supervised("T900", "2026-12-12T00:10:00Z", start, end),
                       supervised("T900", "2026-12-12T00:20:00Z", start, end, output=200)]
        corrections = {"T901": ["T900"]}
        first = report.build({**inputs(records, events), "supervision": supervision, "corrections": corrections})
        self.assertIn("lifecycle", first)
        second = report.build({**inputs(records[::-1], events[::-1]), "supervision": supervision[::-1],
                               "corrections": corrections})
        self.assertEqual(json.dumps(first, sort_keys=True), json.dumps(second, sort_keys=True))
        self.assertEqual(report.markdown(first), report.markdown(second))



class RoundTests(unittest.TestCase):
    def test_the_progress_of_a_round_changes_nothing(self):
        # T072 C4: with and without task_end.
        records = [record("T900", "developer", 1)]
        start = event("task_start", "2026-01-01T00:00:00Z", task_attempt=1, purpose="implementation")
        progress = [event("gates_open", "2026-01-01T00:05:00Z", gate_stage="task", gates=["unit"]),
                    event("gate_provisional", "2026-01-01T00:09:00Z", gate="unit", status="PASS")]
        for events in ([start], [start, event("task_end", "2026-01-01T00:01:00Z")]):
            with self.subTest(events=len(events)):
                self.assertEqual(report.build(inputs(records, [*events, *progress])),
                                 report.build(inputs(records, events)))

if __name__ == "__main__":
    unittest.main()
