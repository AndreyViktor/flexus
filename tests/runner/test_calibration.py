"""Calibration of the baseline report (T042): one comparison row per profile, role, alias and effort, experiments and
deliberate restarts apart, and the proposal of the defaults with the sample of each line.

The records and events are synthetic, with the helpers of test_report.py. The backlog is read from a temporary project by
report.collect, so the profile of a task without task_start comes from its marker, as in production.

Contract of document["calibration"], used here and by the developer:
- "comparison": rows with profile, role, alias, effort, sessions, models, tasks, estimated_cost_usd, cost_per_task_usd,
  first_review ({tasks, approved, percent}), rework ({sessions, estimated_cost_usd}), corrections and escalations.
- "excluded": rows with reason, sessions, tasks and estimated_cost_usd.
- "proposal": rows with profile, role, decision ("propor" or "manter"), reason, current and alternative. Current and
  alternative hold alias, effort, tasks, cost_per_task_usd and first_review.
"""
import tempfile
from pathlib import Path
import unittest

from flexus_config import workflows
from runner import report
from runner.records import calibration
from test_report import event, git, inputs, record

AT = "2026-01-01T00:00:00Z"
HEADER = "| ID | Estado | Depende de | Entrega | Critério |\n| --- | --- | --- | --- | --- |\n"


def backlog(rows):
    """A backlog of DONE tasks; a delivery with [TRIVIAL] makes the task lightweight, as in the backlog parser."""
    return HEADER + "".join(f"| {task} | DONE | — | {delivery} | evidência |\n" for task, delivery in rows)


def project_document(rows, records, events):
    """The report of the given records and events, with the backlog and the prices of a temporary project."""
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        git(root, "init", "-q", "-b", "main")
        (root / "docs").mkdir()
        (root / "docs" / "TASKS.md").write_text(backlog(rows), encoding="utf-8")
        collected = report.collect(root)
    return report.build({**collected, "records": records, "events": events})


def session(task, number, usd, alias, effort, model, cycle="c1", at="2026-01-01T00:00:10Z"):
    """A developer session whose cost is recorded, so that the price table is not needed."""
    cost = {"usd": usd, "prices": "tabela", "approximate": [], "reason": None}
    return record(task, "developer", number, cycle=cycle, alias=alias, effort=effort, model=model, started_at=at,
                  estimated_cost=cost)


def started(task, attempt=1, at=AT, cycle="c1", purpose="implementation", workflow="standard", **values):
    """A task_start of the standard profile unless another workflow is given, as the Runner records it."""
    return event("task_start", at, task=task, cycle=cycle, task_attempt=attempt, purpose=purpose,
                 workflow=workflows.record(workflow, workflows.defaults()[workflow], "default", None), **values)


def reviewed(task, verdict, number=1, at=AT):
    return event("review", at, task=task, round=number, verdict=verdict)


class CalibrationComparisonTests(unittest.TestCase):
    def section(self, document, name):
        self.assertIn("calibration", document, "o relatório não traz a calibração")
        return document["calibration"][name]

    def test_comparison_has_a_row_per_profile_role_alias_and_effort(self):
        # Standard by task_start.workflow (coding/high): T900 has a correction and a second developer session,
        # T902 an escalated session. Standard by the backlog (efficient/low). Lightweight by [TRIVIAL] (one task).
        rows = [("T900", "entrega"), ("T901", "entrega"), ("T902", "entrega"), ("T903", "entrega"),
                ("T904", "entrega"), ("T910", "entrega"), ("T911", "entrega"), ("T912", "entrega"),
                ("T913", "entrega"), ("T914", "entrega"), ("T920", "[TRIVIAL] ajuste de texto")]
        records = [session("T900", 1, 1.0, "coding", "high", "modelo-a"),
                   session("T900", 11, 2.0, "coding", "high", "modelo-a", at="2026-01-01T00:10:00Z"),
                   *[session(f"T90{index}", 1, 1.0, "coding", "high", "modelo-a") for index in range(1, 5)],
                   *[session(f"T91{index}", 1, 0.5, "efficient", "low", "modelo-b") for index in range(5)],
                   session("T920", 1, 0.2, "efficient", "low", "modelo-c")]
        events = [started(task) for task in ("T900", "T901", "T902", "T903", "T904")]
        events += [event("correction", "2026-01-01T00:03:00Z", task="T900", round=1, findings=1, review="r1"),
                   reviewed("T900", "changes_requested", at="2026-01-01T00:02:00Z"),
                   reviewed("T900", "approved", number=2, at="2026-01-01T00:12:00Z"),
                   event("escalation", "2026-01-01T00:01:00Z", task="T902", session=1, role="developer",
                         original={"harness": "claude", "model": "coding", "effort": "high"},
                         used={"harness": "claude", "model": "reasoning", "effort": "high"}, reason="delivery", count=1)]
        events += [reviewed(task, "approved") for task in ("T901", "T902", "T903", "T904", "T910", "T911", "T912",
                                                           "T913", "T914", "T920")]
        document = project_document(rows, records, events)
        comparison = {(row["profile"], row["role"], row["alias"], row["effort"]): row
                      for row in self.section(document, "comparison")}
        self.assertEqual(set(comparison), {("standard", "developer", "coding", "high"),
                                           ("standard", "developer", "efficient", "low"),
                                           ("lightweight", "developer", "efficient", "low")})
        row = comparison[("standard", "developer", "coding", "high")]
        self.assertEqual((row["sessions"], row["models"], row["tasks"]), (6, ["modelo-a"], 5))
        self.assertAlmostEqual(row["estimated_cost_usd"], 7.0)
        self.assertAlmostEqual(row["cost_per_task_usd"], 1.4)
        self.assertEqual(row["first_review"], {"tasks": 5, "approved": 4, "percent": 80.0})
        self.assertEqual(row["rework"]["sessions"], 1)
        self.assertAlmostEqual(row["rework"]["estimated_cost_usd"], 2.0)
        self.assertEqual((row["corrections"], row["escalations"]), (1, 1))
        row = comparison[("standard", "developer", "efficient", "low")]
        self.assertEqual((row["sessions"], row["models"], row["tasks"]), (5, ["modelo-b"], 5))
        self.assertAlmostEqual(row["estimated_cost_usd"], 2.5)
        self.assertAlmostEqual(row["cost_per_task_usd"], 0.5)
        self.assertEqual(row["first_review"], {"tasks": 5, "approved": 5, "percent": 100.0})
        self.assertEqual((row["rework"]["sessions"], row["corrections"], row["escalations"]), (0, 0, 0))
        row = comparison[("lightweight", "developer", "efficient", "low")]
        self.assertEqual((row["sessions"], row["models"], row["tasks"]), (1, ["modelo-c"], 1))
        self.assertEqual(row["first_review"]["tasks"], 1)
        self.assertEqual(row["first_review"]["percent"], report.INSUFFICIENT)
        text = report.markdown(document)
        self.assertIn("Calibração por perfil", text)
        for profile, alias in (("standard", "coding"), ("standard", "efficient"), ("lightweight", "efficient")):
            self.assertTrue(any(profile in line and alias in line for line in text.splitlines()), (profile, alias))

    def test_exact_versions_have_a_row_each_and_records_without_the_field_stay_apart(self):
        # An exact version is recorded with a null alias. T920 predates the field, so nothing says what was configured.
        rows = [(f"T9{group}{index}", "entrega") for group in (0, 1) for index in range(5)] + [("T920", "entrega")]
        records = [*[session(f"T90{index}", 1, 1.0, None, "low", "claude-opus-5-6") for index in range(5)],
                   *[session(f"T91{index}", 1, 0.1, None, "low", "claude-haiku-5-5") for index in range(5)]]
        old = {**session("T920", 1, 1.0, None, "low", "claude-opus-5-6"), "version": None}
        events = [value for task, _ in rows for value in (started(task), reviewed(task, "approved"))]
        document = project_document(rows, [*records, old], events)
        self.assertEqual({(row["alias"], row["tasks"]) for row in self.section(document, "comparison")},
                         {("claude-opus-5-6", 5), ("claude-haiku-5-5", 5), (None, 1)})
        agents = {"developer": {"model": "claude-opus-5-6", "effort": "low"}}
        proposal = calibration.propose(self.section(document, "comparison"),
                                       {"standard": {"roles": ["developer"], "agents": agents}},
                                       report.MINIMUM_TASKS, report.INSUFFICIENT)[0]
        self.assertEqual((proposal["decision"], proposal["current"]["tasks"], proposal["alternative"]["alias"]),
                         ("propor", 5, "claude-haiku-5-5"))

    def test_experiments_and_deliberate_restarts_stay_out_of_the_comparison(self):
        # T900 has an experiment session in cycle c2. T901 restarts with configuration, so its session is out.
        # T902 restarts with quality, so both of its sessions count. T903 has no task_start, so it counts as
        # implementation of the backlog profile. T904 is a preparation.
        rows = [(task, "entrega") for task in ("T900", "T901", "T902", "T903", "T904")]
        records = [session("T900", 1, 1.0, "coding", "high", "modelo-a"),
                   session("T900", 2, 3.0, "coding", "high", "modelo-a", cycle="c2", at="2026-01-02T00:00:10Z"),
                   session("T901", 3, 4.0, "coding", "high", "modelo-a"),
                   session("T901", 8, 1.0, "coding", "high", "modelo-a", at="2026-01-01T00:06:00Z"),
                   session("T902", 4, 2.0, "coding", "high", "modelo-a"),
                   session("T902", 5, 5.0, "coding", "high", "modelo-a", at="2026-01-01T00:06:00Z"),
                   session("T903", 6, 1.0, "coding", "high", "modelo-a", at="2026-01-01T00:20:00Z"),
                   session("T904", 7, 0.25, "coding", "high", "modelo-a")]
        events = [started("T900"), started("T900", cycle="c2", purpose="experiment", at="2026-01-02T00:00:00Z"),
                  started("T901"),
                  started("T901", attempt=2, at="2026-01-01T00:05:00Z", previous_attempt=1, reason="configuration"),
                  started("T902"),
                  started("T902", attempt=2, at="2026-01-01T00:05:00Z", previous_attempt=1, reason="quality"),
                  started("T904", purpose="preparation")]
        # Reviews and corrections of the separated attempts stay out of the quality of the row.
        events += [event("review", "2026-01-02T00:01:00Z", task="T900", cycle="c2", round=1,
                         verdict="changes_requested"),
                   event("correction", "2026-01-02T00:02:00Z", task="T900", cycle="c2", round=1, findings=1,
                         review="r1"),
                   reviewed("T901", "changes_requested", at="2026-01-01T00:02:00Z"),
                   event("correction", "2026-01-01T00:03:00Z", task="T901", round=1, findings=1, review="r1"),
                   reviewed("T901", "approved", number=2, at="2026-01-01T00:10:00Z"),
                   reviewed("T902", "approved", at="2026-01-01T00:10:00Z")]
        document = project_document(rows, records, events)
        comparison = self.section(document, "comparison")
        self.assertEqual([(row["profile"], row["alias"]) for row in comparison], [("standard", "coding")])
        row, = comparison
        self.assertEqual((row["sessions"], row["tasks"]), (5, 4))
        self.assertAlmostEqual(row["estimated_cost_usd"], 10.0)
        self.assertAlmostEqual(row["cost_per_task_usd"], 2.5)
        self.assertEqual((row["first_review"]["tasks"], row["first_review"]["approved"]), (2, 2))
        self.assertEqual((row["corrections"], row["rework"]["sessions"]), (0, 1))
        excluded = {row["reason"]: (row["sessions"], row["tasks"], row["estimated_cost_usd"])
                    for row in self.section(document, "excluded")}
        self.assertEqual(excluded, {"experiment": (1, 1, 3.0), "preparation": (1, 1, 0.25),
                                    "configuration": (1, 1, 4.0)})
        self.assertIn("Fora da calibração", report.markdown(document))


class CalibrationProposalTests(unittest.TestCase):
    def proposal(self, document):
        self.assertIn("calibration", document, "o relatório não traz a calibração")
        return {(row["profile"], row["role"]): row for row in document["calibration"]["proposal"]}

    def combo(self, base, alias, effort, tasks, usd, approved):
        """Standard developer sessions of `tasks` accepted tasks, `approved` of them approved at the first review."""
        names = [f"T{base + index}" for index in range(tasks)]
        records = [session(name, 1, usd, alias, effort, f"modelo-{alias}") for name in names]
        events = [started(name) for name in names]
        events += [reviewed(name, "approved" if index < approved else "changes_requested")
                   for index, name in enumerate(names)]
        return records, events

    def document(self, *combos):
        records = [item for records, _ in combos for item in records]
        events = [item for _, events in combos for item in events]
        tasks = {item["task"]: ["DONE", None] for item in records}
        return report.build(inputs(records, events, tasks=tasks))

    def test_proposal_names_the_cheapest_alternative_with_sample_and_equal_approval(self):
        agent = workflows.defaults()["standard"]["agents"]["developer"]
        current, effort = agent["model"], agent.get("effort")
        document = self.document(self.combo(100, current, effort, 5, 1.0, 5),
                                 self.combo(200, "efficient", effort, 5, 0.5, 5),
                                 self.combo(300, "reasoning", effort, 5, 0.7, 5))
        proposal = self.proposal(document)
        expected = {(name, role) for name in workflows.NAMES for role in workflows.defaults()[name]["roles"]}
        self.assertEqual(set(proposal), expected)
        row = proposal[("standard", "developer")]
        self.assertEqual(row["decision"], "propor")
        self.assertEqual((row["current"]["alias"], row["current"]["effort"], row["current"]["tasks"]),
                         (current, effort, 5))
        self.assertAlmostEqual(row["current"]["cost_per_task_usd"], 1.0)
        self.assertEqual(row["current"]["first_review"]["percent"], 100.0)
        self.assertEqual((row["alternative"]["alias"], row["alternative"]["effort"], row["alternative"]["tasks"]),
                         ("efficient", effort, 5))
        self.assertAlmostEqual(row["alternative"]["cost_per_task_usd"], 0.5)
        self.assertEqual(row["alternative"]["first_review"]["percent"], 100.0)
        self.assertIn("Proposta de padrão", report.markdown(document))

    def test_proposal_keeps_the_default_with_small_sample_or_less_approval(self):
        agent = workflows.defaults()["standard"]["agents"]["developer"]
        current, effort = agent["model"], agent.get("effort")
        current_combo = self.combo(100, current, effort, 5, 1.0, 5)
        small = self.proposal(self.document(current_combo, self.combo(200, "efficient", effort, 4, 0.5, 4)))
        self.assertEqual(small[("standard", "developer")]["decision"], "manter")
        self.assertEqual(small[("standard", "developer")]["reason"], report.INSUFFICIENT)
        less = self.proposal(self.document(current_combo, self.combo(200, "efficient", effort, 5, 0.5, 3)))
        self.assertEqual(less[("standard", "developer")]["decision"], "manter")
        self.assertEqual(less[("standard", "developer")]["reason"], "sem alternativa melhor")

    def test_each_review_rule_has_its_row_and_the_proposal_uses_the_latest(self):
        # C8
        agent = workflows.defaults()["standard"]["agents"]["developer"]
        current, effort = agent["model"], agent.get("effort")

        def new(combo):
            records, events = combo
            return records, [{**item, "handoff_version": "0.4.0"} if item["event"] == "review" else item
                             for item in events]

        cheaper = self.combo(200, "efficient", effort, 5, 0.5, 5)
        document = self.document(self.combo(100, current, effort, 5, 1.0, 5), cheaper,
                                 new(self.combo(300, current, effort, 1, 1.0, 1)))
        rules = sorted(str(row["review_rule"]) for row in document["calibration"]["comparison"]
                       if row["alias"] == current)
        self.assertEqual(rules, ["0.4.0", "None"])
        row = self.proposal(document)[("standard", "developer")]
        self.assertEqual((row["decision"], row["current"]["tasks"], row["alternative"]), ("manter", 1, None))

    def test_critical_without_records_keeps_every_role_of_the_profile(self):
        proposal = self.proposal(report.build(inputs([], [])))
        roles = set(workflows.defaults()["critical"]["roles"])
        self.assertIn("second_reviewer", roles)
        critical = {role: row for (profile, role), row in proposal.items() if profile == "critical"}
        self.assertEqual(set(critical), roles)
        defaults = workflows.defaults()["critical"]["agents"]
        for role, row in critical.items():
            with self.subTest(role=role):
                self.assertEqual(row["decision"], "manter")
                self.assertEqual(row["current"]["alias"], defaults[role]["model"])


if __name__ == "__main__":
    unittest.main()
