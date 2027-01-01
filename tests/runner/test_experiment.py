"""Pure rules of the context experiment: comparison, interval, repetition, estimate, review and record."""
from __future__ import annotations
import datetime
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from runner.records import experiment

AGENT = {"harness": "codex", "model": "m", "effort": None}
VALUES = experiment.effective("r1", "codex", {"developer": AGENT, "reviewer": AGENT}, ["runner", "progress"], "b1")


def moment(hours: float) -> datetime.datetime:
    return datetime.datetime(2026, 12, 17, 12, tzinfo=datetime.timezone.utc) + datetime.timedelta(hours=hours)


def recorded(task: str, condition: str, start: float, end: float | None = None) -> dict:
    return {"task": task, "condition": condition, "started_at": experiment.moment(moment(start)),
            "ended_at": None if end is None else experiment.moment(moment(end))}


class ComparisonTests(unittest.TestCase):
    def test_same_values_have_no_difference(self):
        self.assertEqual(experiment.differences(VALUES, json.loads(json.dumps(VALUES))), [])

    def test_each_divergent_field_is_listed_with_both_values(self):
        changed = {**VALUES, "runtime": "r2", "base": "b2",
                   "agents": {**VALUES["agents"], "developer": {**AGENT, "effort": "max"}}}
        found = experiment.differences(VALUES, changed)
        self.assertEqual([item["field"] for item in found], ["agents.developer", "base", "runtime"])
        self.assertEqual((found[0]["expected"]["effort"], found[0]["actual"]["effort"]), (None, "max"))

    def test_reference_takes_the_first_execution_with_the_base_of_the_protocol(self):
        history = [{"task": "T001", "effective": VALUES}, {"task": "T002", "effective": {**VALUES, "runtime": "x"}}]
        self.assertEqual(experiment.reference(history, "b9"), {**VALUES, "base": "b9"})
        self.assertIsNone(experiment.reference([], "b9"))


class IntervalTests(unittest.TestCase):
    def test_refuses_one_second_before_the_interval_and_accepts_the_limit(self):
        history = [recorded("T001", "A", 0, 1)]
        with self.assertRaisesRegex(experiment.ExperimentError, "Intervalo"):
            experiment.check_interval(history, "T001", 2, moment(3) - datetime.timedelta(seconds=1))
        experiment.check_interval(history, "T001", 2, moment(3))

    def test_another_task_is_not_affected(self):
        experiment.check_interval([recorded("T001", "A", 0, 1)], "T002", 2, moment(1))

    def test_without_an_end_the_start_counts(self):
        with self.assertRaises(experiment.ExperimentError):
            experiment.check_interval([recorded("T001", "A", 0)], "T001", 2, moment(2) - datetime.timedelta(seconds=1))
        experiment.check_interval([recorded("T001", "A", 0)], "T001", 2, moment(2))

    def test_repetition_counts_the_same_task_and_condition(self):
        history = [recorded("T001", "A", 0), recorded("T001", "B", 3), recorded("T002", "B", 0)]
        self.assertEqual((experiment.repetition(history, "T001", "B"), experiment.repetition(history, "T001", "A"),
                          experiment.repetition(history, "T003", "A")), (2, 2, 1))


class EstimateTests(unittest.TestCase):
    def test_sums_baseline_by_task_and_mean_review_and_ignores_experiments(self):
        sessions = [{"task": "T001", "role": "developer", "purpose": "implementation", "estimated_cost_usd": 1.0},
                    {"task": "T001", "role": "reviewer", "purpose": "implementation", "estimated_cost_usd": 0.5},
                    {"task": "T002", "role": "reviewer", "purpose": None,
                     "estimated_cost_usd": {"value": 1.5, "origin": "estimated"}},
                    {"task": "T001", "role": "developer", "purpose": "experiment", "estimated_cost_usd": 99.0}]
        cost = experiment.estimate(sessions, ["T001", "T002", "T003"], 4)
        self.assertEqual(cost["tasks"], {"T001": 6.0, "T002": 6.0, "T003": None})
        self.assertEqual(cost["review"], 1.0 * 4 * 3)
        self.assertIsNone(cost["total"])
        self.assertEqual(experiment.estimate(sessions, ["T001"], 4)["total"], 6.0 + 4.0)


class ReviewTests(unittest.TestCase):
    def review(self, **fields):
        return json.dumps({"version": "0.3.0", "task": "T001", "role": "reviewer", "verdict": "approved",
                           "summary": "ok", "criteria": [{"criterion": "C1", "status": "proven", "evidence": "e"}],
                           **fields})

    def test_counts_high_medium_and_low_and_ignores_note(self):
        findings = [{"id": f"R{number}", "severity": severity, "category": "regression", "origin": "implementation",
                     "criterion": "C1", "file": "f", "problem": "p", "correction": "c",
                     "cause": {"description": "d", "basis": "confirmed"}}
                    for number, severity in enumerate(("high", "low", "low", "note"), 1)]
        result = experiment.review_result(self.review(verdict="changes_requested", findings=findings), "T001")
        self.assertIsNone(result["error"])
        self.assertEqual((result["approved"], result["findings"]), (False, {"high": 1, "medium": 0, "low": 2}))

    def test_approved_without_findings(self):
        self.assertEqual(experiment.review_result(self.review(), "T001"),
                         {"approved": True, "findings": {"high": 0, "medium": 0, "low": 0}, "error": None})

    def test_missing_or_invalid_handoff_is_not_approved(self):
        self.assertEqual(experiment.review_result(None, "T001")["approved"], False)
        self.assertEqual(experiment.review_result("{", "T001")["error"], "handoff inválido")


class RecordTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.common = Path(temporary.name)

    def test_append_writes_a_private_file_and_reads_it_back(self):
        experiment.append(self.common, {"task": "T001"})
        experiment.append(self.common, {"task": "T002"})
        path = self.common / experiment.DIRECTORY / experiment.EXECUTIONS
        self.assertEqual(oct(path.stat().st_mode & 0o777), "0o600")
        self.assertEqual(oct(path.parent.stat().st_mode & 0o777), "0o700")
        self.assertEqual([record["task"] for record in experiment.executions(self.common)], ["T001", "T002"])

    def test_absent_empty_and_cut_records(self):
        self.assertEqual(experiment.executions(self.common), [])
        path = self.common / experiment.DIRECTORY / experiment.EXECUTIONS
        path.parent.mkdir()
        path.write_text("")
        self.assertEqual(experiment.executions(self.common), [])
        path.write_text('{"task": "T001"}\n{"task": ')
        self.assertEqual(experiment.executions(self.common), [{"task": "T001"}])
        path.write_text('{"task": \n{"task": "T001"}\n')
        with self.assertRaises(experiment.ExperimentError):
            experiment.executions(self.common)

    def test_a_link_is_refused(self):
        directory = self.common / experiment.DIRECTORY
        directory.mkdir()
        (self.common / "other").write_text("")
        os.symlink(self.common / "other", directory / experiment.EXECUTIONS)
        with self.assertRaises(experiment.ExperimentError):
            experiment.executions(self.common)
        with self.assertRaises(OSError):
            experiment.append(self.common, {"task": "T001"})


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for args in (("init", "-q", "-b", "main"), ("config", "user.name", "T"), ("config", "user.email", "t@e.invalid"),
                     ("config", "commit.gpgsign", "false"), ("commit", "-q", "--allow-empty", "-m", "x")):
            subprocess.run(["git", *args], cwd=self.root, check=True)
        self.head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.root, capture_output=True,
                                   text=True).stdout.strip()

    def write(self, **fields):
        document = {"version": "0.1.0", "tasks": [{"id": "T001", "base": self.head[:7]}], "order": ["A", "B", "B", "A"],
                    "interval_hours": 2, "additional_review": True, **fields}
        (self.root / "experiments").mkdir(exist_ok=True)
        (self.root / experiment.PROTOCOL).write_text(json.dumps(document))

    def test_resolves_each_initial_commit(self):
        self.write()
        protocol = experiment.load_protocol(self.root)
        self.assertEqual((protocol.tasks, protocol.order, protocol.interval_hours), ({"T001": self.head},
                                                                                    ("A", "B", "B", "A"), 2.0))

    def test_unknown_commit_condition_or_missing_file_is_refused(self):
        with self.assertRaisesRegex(experiment.ExperimentError, "ausente"):
            experiment.load_protocol(self.root)
        for fields in ({"tasks": [{"id": "T001", "base": "0" * 40}]}, {"order": ["A", "C"]}, {"interval_hours": -1},
                       {"version": "9"}, {"tasks": None}):
            self.write(**fields)
            with self.assertRaises(experiment.ExperimentError):
                experiment.load_protocol(self.root)

    def test_prepare_holds_only_the_initial_commit_and_discard_removes_it(self):
        development = self.root
        root = experiment.destination(development)
        self.addCleanup(experiment.discard, root)
        experiment.prepare(development, self.head, root)
        refs = subprocess.run(["git", "for-each-ref", "--format=%(refname)"], cwd=root, capture_output=True,
                              text=True).stdout.split()
        self.assertEqual(refs, ["refs/heads/experiment"])
        self.assertEqual(subprocess.run(["git", "remote"], cwd=root, capture_output=True, text=True).stdout, "")
        self.assertFalse((root / ".git/FETCH_HEAD").exists())
        experiment.discard(root)
        self.assertFalse(root.parent.exists())


if __name__ == "__main__":
    unittest.main()
