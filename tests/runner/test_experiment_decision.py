"""Pure functions of the experiment decision: the edge cases of ADR 0020 and the repetition by sha256."""
import unittest

from runner import experiment_report
from runner.context.context import RULE

TASKS = ["T901", "T902", "T903", "T904", "T905"]


def row(task, condition, cost, accepted=True, cycle=None):
    return {"task": task, "condition": condition, "cost_usd": cost, "accepted": accepted, "started_at": "2026-12-22T10:00:00Z",
            "cycle": cycle or f"{task}{condition}", "first_review_approved": True, "corrections": 0, "restarts": 0,
            "quality_cancellation": False, "additional_review_approved": True,
            "additional_findings": {"high": 0, "medium": 0, "low": 0}}


def inputs():
    return {"protocol": {"tasks": TASKS, "order": ["A", "B", "B", "A"]},
            "executions": [{"condition": "B", "started_at": "2026-12-22T10:00:00Z"}],
            "protocol_dates": {"docs/adr/0020.md": "2026-12-01T10:00:00+00:00"}}


def rows(**special):
    result = []
    for task in TASKS:
        for condition, cost in (("A", 2.0), ("B", 1.0)):
            accepted = special.get(task, {}).get(condition, True)
            result += [row(task, condition, cost, accepted), row(task, condition, cost, accepted)]
    return result


class DecisionTests(unittest.TestCase):
    def test_no_accepted_execution_in_b_gives_minus_infinity(self):
        decision = experiment_report.decide(rows(T901={"B": False}), inputs(), [])
        self.assertEqual(decision["tasks"]["T901"]["reduction"], "−∞")
        self.assertEqual(decision["tasks"]["T901"]["cost_per_accepted_b"], "+∞")
        self.assertEqual(decision["decision"], "aprovada")

    def test_no_accepted_execution_only_in_a_gives_full_reduction(self):
        decision = experiment_report.decide(rows(T901={"A": False}), inputs(), [])
        self.assertEqual(decision["tasks"]["T901"]["reduction"], 1.0)

    def test_two_tasks_without_accepted_execution_in_both_conditions_refuse_b(self):
        both = {"A": False, "B": False}
        decision = experiment_report.decide(rows(T901=both, T902=both), inputs(), [])
        self.assertEqual(decision["without_accepted"], ["T901", "T902"])
        self.assertEqual(decision["decision"], "reprovada")

    def test_reduction_must_exceed_the_variation(self):
        data = rows()
        for item in data:
            if item["condition"] == "B" and item is data[TASKS.index(item["task"]) * 4 + 2]:
                item["cost_usd"] = 0.1
        decision = experiment_report.decide(data, inputs(), [])
        self.assertGreater(decision["variation"], decision["reduction"])
        self.assertEqual(decision["decision"], "reprovada")


def prompt(lines):
    return "\n".join(["## Pacote", "### Manifesto", *lines, "### Avisos", "- nenhum", "### corpo",
                      f"- x · y · c · sha256 {'f' * 64} · projeto p · 1 bytes · fora do manifesto"])


def line(digest, size, suffix="arquivo do plano"):
    return f"- projeto · a.py · c · sha256 {digest * 64} · projeto p · runtime r · pacote 1 · {size} bytes · {suffix}"


class RepetitionTests(unittest.TestCase):
    def test_only_included_items_shared_by_related_tasks_count(self):
        manifests = {
            "c1#1": experiment_report.manifest(prompt([line("a", 100), line("b", 50), line("c", 70, RULE)])),
            "c2#1": experiment_report.manifest(prompt([line("a", 100), line("d", 30), line("c", 70, RULE),
                                                       line("b", 50, "arquivo do plano · referência")]))}
        data = [{"task": "T901", "condition": "B", "cycle": "c1"}, {"task": "T902", "condition": "B", "cycle": "c2"}]
        source = {"protocol": {"tasks": ["T901", "T902"]}, "manifests": manifests,
                  "related": {"T901": {"phase": "H2", "dependencies": []}, "T902": {"phase": "H2", "dependencies": []}}}
        repeated, reuse = experiment_report.repetition(data, source, approved=True)
        pair = repeated["pairs"][0]
        self.assertEqual((pair["items"], pair["bytes"], pair["related"]), (1, 100, True))
        self.assertEqual(repeated["related_share"], round(100 / 280, 6))
        self.assertTrue(reuse["proposed"])
        self.assertFalse(experiment_report.repetition(data, source, approved=False)[1]["proposed"])


if __name__ == "__main__":
    unittest.main()
