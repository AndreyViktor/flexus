"""The experiment report decides A against B from the records of the executions, by the criterion of ADR 0020.

The tests run the command on a temporary repository with synthetic records, so they need no transcript and no real data.
"""
import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from runner.records import telemetry

CHECKOUT = Path(__file__).resolve().parents[2]
TASKS = ("T901", "T902", "T903", "T904", "T905")
# Order of the protocol as (condition, repetition): the positions A, B, B, A of each task.
ORDER = (("A", 1), ("B", 1), ("B", 2), ("A", 2))
STARTED = datetime.datetime(2026, 12, 22, 8, tzinfo=datetime.timezone.utc)
APPROVED = {"approved": True, "findings": {"high": 0, "medium": 0, "low": 0}, "error": None}


def moment(hours):
    return (STARTED + datetime.timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


def record(task, role, session, cycle, **values):
    """A session record as the telemetry writes it, without the optional fields that the report does not read."""
    base = {key: None for key in telemetry.KEYS}
    base.update(version=telemetry.VERSION, cycle=cycle, task=task, role=role, stage=session, session=session,
                attempt=1, harness="claude-code", model="m1", effort="low", duration_seconds=10.0,
                input_tokens=100, output_tokens=10, partial=False, result="accepted")
    base.update(values)
    return base


def event(name, at, task, cycle, **values):
    """An event of the cycle, with every key that its version declares."""
    base = dict.fromkeys((*telemetry.EVENT_COMMON, *telemetry.EVENT_KEYS[name]))
    base.update(version=telemetry.EVENT_VERSION, event=name, at=at, cycle=cycle, task=task, **values)
    return base


BACKLOG = ("| ID | Estado | Depende de | Entrega | Critério |\n| --- | --- | --- | --- | --- |\n"
           + "".join(f"| {task} | DONE | — | fixture | evidência |\n" for task in TASKS))


def value_of(node):
    """A number of the report, with or without its origin."""
    return node["value"] if isinstance(node, dict) and "value" in node else node


def dicts(node):
    if isinstance(node, dict):
        yield node
        for item in node.values():
            yield from dicts(item)
    elif isinstance(node, list):
        for item in node:
            yield from dicts(item)


def entries(document, **match):
    return [item for item in dicts(document) if all(item.get(key) == value for key, value in match.items())]


class ExperimentReportTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.git("init", "-q", "-b", "main")
        (self.root / "README.md").write_text("base\n", encoding="utf-8")
        self.commit("2026-11-30T10:00:00Z", "chore: base inicial")
        self.base = self.git("rev-parse", "HEAD").strip()
        protocol = {"version": "0.1.0", "order": ["A", "B", "B", "A"], "interval_hours": 2,
                    "additional_review": True, "tasks": [{"id": task, "base": self.base} for task in TASKS]}
        self.write("experiments/contexto.json", json.dumps(protocol))
        self.write("docs/adr/0020-protocolo-do-experimento-de-contexto.md", "# 0020\n")
        self.write("docs/adr/0026-tarefas-do-experimento-de-contexto.md", "# 0026\n")
        self.commit("2026-12-01T10:00:00Z", "docs(T037): registrar o protocolo")
        self.write("docs/TASKS.md", BACKLOG)
        self.common = self.root / ".git"
        self.executions = []
        self.runs = self.common / "flexus-runs"
        self.runs.mkdir()

    def git(self, *arguments):
        result = subprocess.run(["git", "-C", str(self.root), "-c", "commit.gpgsign=false", *arguments],
                                check=True, capture_output=True, text=True)
        return result.stdout

    def commit(self, when, message):
        environment = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                       "GIT_COMMITTER_EMAIL": "t@t", "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when}
        self.git("add", "-A")
        subprocess.run(["git", "-C", str(self.root), "-c", "commit.gpgsign=false", "commit", "-q", "-m", message],
                       check=True, capture_output=True, env=environment)

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def add_execution(self, task, condition, repetition, hours, cycle, state="finished", task_state="DONE"):
        self.executions.append({
            "version": "0.1.0", "task": task, "base": self.base, "condition": condition, "repetition": repetition,
            "started_at": moment(hours), "ended_at": moment(hours + 1), "cycle": cycle, "commit": None,
            "state": state, "cause": None, "reason": None, "code": 0, "task_state": task_state,
            "effective": {"runtime": "r1", "harness": "claude-code", "agents": {}, "gates": [],
                          "base": self.base},
            "differences": [], "review": APPROVED})

    def start(self, cycle, task, purpose, hours):
        line = event("task_start", moment(hours), task, cycle, task_attempt=1, purpose=purpose, previous_attempt=None,
                     previous_state=None, reason=None, quality_failure=None)
        with (self.runs / f"{cycle}.events.ndjson").open("a", encoding="utf-8") as file:
            file.write(json.dumps(line) + "\n")

    def session(self, cycle, task, role, session, cost):
        line = record(task, role, session, cycle, cost_usd=cost)
        with (self.runs / f"{cycle}.jsonl").open("a", encoding="utf-8") as file:
            file.write(json.dumps(line) + "\n")

    def fill(self, count=20):
        """The positions of the protocol: A costs 2 USD per execution and B costs 1 USD, with no finding."""
        for index in range(count):
            task, (condition, repetition) = TASKS[index // 4], ORDER[index % 4]
            cycle = f"c{index + 1:02d}"
            self.add_execution(task, condition, repetition, 3 * index, cycle)
            self.start(cycle, task, "experiment", 3 * index)
            self.session(cycle, task, "developer", 1, 2.0 if condition == "A" else 1.0)

    def review(self, cycle, task, verdict, hours):
        line = event("review", moment(hours), task, cycle, round=1, verdict=verdict)
        with (self.runs / f"{cycle}.events.ndjson").open("a", encoding="utf-8") as file:
            file.write(json.dumps(line) + "\n")

    def run_report(self, *options):
        self.write_executions()
        result = subprocess.run(
            [sys.executable, "-B", "-m", "runner.experiment_report", "--project-dir", str(self.root), "--json",
             *options], cwd=CHECKOUT, capture_output=True)
        lines = result.stderr.decode("utf-8").strip().splitlines()
        self.assertEqual(result.returncode, 0, lines[-1].rsplit(": ", 1)[-1] if lines else "")
        return json.loads(result.stdout.decode("utf-8"))

    def write_executions(self):
        directory = self.common / "flexus-experiment"
        directory.mkdir(exist_ok=True)
        (directory / "executions.jsonl").write_text(
            "".join(json.dumps(item, sort_keys=True) + "\n" for item in self.executions), encoding="utf-8")

    def test_positions_sum_each_cycle_and_substitute_the_excluded_run(self):
        self.fill()
        self.session("c01", "T901", "reviewer", 2, 0.5)
        self.add_execution("T901", "A", 1, -2, "q01", state="waiting_quota", task_state="TODO")
        self.start("q01", "T901", "experiment", -2)
        self.session("q01", "T901", "developer", 1, 9.0)
        document = self.run_report()
        self.assertIn(2.5, [value_of(item.get("cost_usd")) for item in entries(document, cycle="c01")])
        self.assertNotIn("q01", [row["cycle"] for row in document["positions"]])
        self.assertEqual([row["cycle"] for row in document["positions"] if (row["task"], row["condition"]) == (
            "T901", "A")], ["c01", "c04"])
        [excluded] = [item for item in document["exclusions"] if item["cycle"] == "q01"]
        self.assertEqual((excluded["state"], excluded["replaced_by"]), ("waiting_quota", "c01"))
        self.assertEqual(document["decision"], "aprovada")

    def test_each_metric_of_a_position_comes_from_its_own_cycle(self):
        self.fill()
        tokens = dict(input_tokens=1000, cached_input_tokens=200, output_tokens=50, uncached_input_tokens=800,
                      cache_write_tokens=30, cache_read_tokens=200)
        line = record("T901", "reviewer", 2, "c01", cost_usd=0.5, duration_seconds=5.0, calls=7,
                      initial_context_tokens=4000, max_context_tokens=9000, reads={"a.py": ["x", "x"]},
                      read_lines={"a.py": [[[1, 2]], [[2, 3]]]}, **tokens)
        with (self.runs / "c01.jsonl").open("a", encoding="utf-8") as file:
            file.write(json.dumps(line) + "\n")
        with (self.runs / "c01.events.ndjson").open("a", encoding="utf-8") as file:
            file.write(json.dumps(event("correction", moment(0.4), "T901", "c01", round=1, findings=1,
                                        review=None)) + "\n")
            file.write(json.dumps(event("review", moment(0.5), "T901", "c01", round=1, verdict="approved",
                                        origin={"context": 1})) + "\n")
        line = event("task_start", moment(3.5), "T901", "c02", task_attempt=2, purpose="experiment",
                     previous_attempt=1, previous_state="IN_PROGRESS", reason="quality", quality_failure=None)
        with (self.runs / "c02.events.ndjson").open("a", encoding="utf-8") as file:
            file.write(json.dumps(line) + "\n")
        second = next(item for item in self.executions if item["cycle"] == "c02")
        second.update(reason="quality", review={"approved": False, "findings": {"high": 0, "medium": 1, "low": 0},
                                                "error": None})
        document = self.run_report()
        rows = {row["cycle"]: row for row in document["positions"]}
        first = rows["c01"]
        expected = {"input_tokens": 1100, "output_tokens": 60, **{key: tokens[key] for key in (
            "cached_input_tokens", "uncached_input_tokens", "cache_write_tokens", "cache_read_tokens")},
            "initial_context_tokens": 4000, "max_context_tokens": 9000, "calls": 7, "repeated_reads": 1,
            "duration_seconds": 15.0, "cost_usd": 2.5, "corrections": 1, "context_findings": 1, "restarts": 0,
            "quality_cancellation": False, "additional_review_approved": True}
        self.assertEqual({key: first[key] for key in expected}, expected)
        self.assertEqual((rows["c02"]["restarts"], rows["c02"]["quality_cancellation"],
                          rows["c02"]["additional_review_approved"], rows["c02"]["additional_findings"]["medium"],
                          rows["c02"]["corrections"], rows["c02"]["context_findings"]), (1, True, False, 1, 0, 0))
        quality = document["criterion"]["quality"]
        self.assertEqual(quality["A"], {"first_review_approved": 1, "corrections": 1, "quality_cancellations": 0,
                                        "additional_review_approved": 10, "additional_findings": 0})
        self.assertEqual(quality["B"], {"first_review_approved": 0, "corrections": 0, "quality_cancellations": 2,
                                        "additional_review_approved": 9, "additional_findings": 1})

    def test_baseline_sessions_leave_the_decision_and_only_change_the_reference(self):
        self.fill()
        without = self.run_report()
        self.start("b01", "T901", "implementation", -5)
        self.session("b01", "T901", "developer", 1, 100.0)
        with_baseline = self.run_report()
        self.assertEqual(without["decision"], with_baseline["decision"])
        self.assertNotEqual(without.get("reference"), with_baseline.get("reference"))

    def test_fewer_first_approvals_in_b_refuse_the_decision_even_if_cheaper(self):
        self.fill()
        for index in range(20):
            verdict = "approved" if ORDER[index % 4][0] == "A" else "changes_requested"
            self.review(f"c{index + 1:02d}", TASKS[index // 4], verdict, 3 * index + 0.5)
        document = self.run_report()
        self.assertEqual(document["decision"], "reprovada")
        self.assertIn("primeira revisão", json.dumps(document, ensure_ascii=False))

    def test_protocol_commit_after_the_first_execution_b_refuses_the_decision(self):
        self.fill()
        self.write("docs/adr/0026-tarefas-do-experimento-de-contexto.md", "# 0026 revisado\n")
        self.commit("2026-12-30T10:00:00Z", "docs(adr): alterar o ADR 0026 depois da execução B")
        self.assertEqual(self.run_report()["decision"], "recusada")

    def test_one_missing_execution_makes_the_decision_insufficient(self):
        self.fill(count=19)
        document = self.run_report()
        self.assertEqual(document["decision"], "insuficiente")
        missing = [item for item in entries(document, task="T905", condition="A")
                   if "cycle" not in item and 1 in [value_of(value) for value in item.values()]]
        self.assertTrue(missing)

    def test_reuse_is_not_proposed_without_transcripts(self):
        self.fill()
        self.assertIs(value_of(self.run_report()["reuse"]["proposed"]), False)


if __name__ == "__main__":
    unittest.main()
