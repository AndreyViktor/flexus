"""Plan 0.5.0 says what each new file is for, who uses it and whether a large file is split."""
import json
import unittest

from flexus_config.configuration import ConfigError
from runner.delivery.delivery import read_handoff
from runner.delivery.handoff_checks import check_division
from runner.delivery.handoffs import review_counts

from delivery_case import FULL, PLAN_LISTS, PLANNED, PLANNER, RED_TEST, REVIEWER, DeliveryCase, finding


class DivisionTests(unittest.TestCase):
    """The fields of a new file in the plan 0.5.0."""

    def plan(self, **new_file):
        """A plan 0.5.0 whose only new file is the given item."""
        handoff = {"version": "0.5.0", "task": "T001", "role": PLANNER,
                   "criteria": [{"id": "C1", "criterion": "total soma a lista", "verification": RED_TEST}],
                   "steps": ["testar"],
                   "files": [{"path": "product.py", "symbols": ["total"], "reason": "soma"},
                             {"path": "novo.py", "symbols": [], "new": True, **new_file}],
                   **dict.fromkeys(PLAN_LISTS, [])}
        return read_handoff(json.dumps(handoff), PLANNER, "T001", "1-technical_planner.json")

    def test_plan_050_new_file_needs_used_by(self):
        with self.assertRaises(ConfigError) as caught:
            self.plan(responsibility="guarda a soma da lista")
        self.assertIn("used_by", str(caught.exception))
        with self.assertRaisesRegex(ConfigError, "responsibility"):
            self.plan(used_by="product.total")

    def test_plan_050_accepts_the_new_file_and_a_reasoned_division(self):
        fields = {"responsibility": "guarda a soma", "used_by": "product.total"}
        self.assertEqual(self.plan(**fields)["files"][1]["used_by"], "product.total")
        for choice in ("split", "keep"):
            self.plan(**fields, division={"choice": choice, "reason": "outro assunto"})
        for division in ({"choice": "keep"}, {"choice": "talvez", "reason": "r"}):
            with self.subTest(division=division), self.assertRaisesRegex(ConfigError, "division"):
                self.plan(**fields, division=division)

    def review(self, version):
        handoff = {"version": version, "task": "T001", "role": REVIEWER, "verdict": "approved", "summary": "s",
                   "criteria": [{"criterion": "C1", "status": "proven", "evidence": "e"}],
                   "findings": [finding("R1", "low", category="design")]}
        return read_handoff(json.dumps(handoff), REVIEWER, "T001", "parecer")

    def test_design_is_a_category_only_since_0_5_0(self):
        self.assertEqual(review_counts(self.review("0.5.0"))["category"]["design"], 1)
        with self.assertRaisesRegex(ConfigError, "category"):
            self.review("0.4.0")


class LargeFileTests(DeliveryCase):
    """A plan that changes a code file with more than 400 lines decides whether to split it."""

    def files(self, lines, **fields):
        self.write("big.py", "\n".join(f"V{number} = 1" for number in range(lines)))
        self.commit("chore: arquivo grande")
        return [*PLANNED, {"path": "big.py", "symbols": [], "reason": "somar", **fields}]

    def test_401_lines_without_division_is_refused_with_path_and_lines(self):
        files = self.files(401)
        self.assertStops(r"falta division .* 400 linhas: big.py \(401 linhas\)", [PLANNER],
                         **{PLANNER: [lambda: self.plan(files=files)]})

    def test_401_lines_with_either_choice_is_accepted(self):
        for choice in ("split", "keep"):
            with self.subTest(choice=choice):
                start = self.git("rev-parse", "HEAD")
                files = self.files(401, division={"choice": choice, "reason": "um assunto"})
                self.sessions.clear()
                result, _ = self.run_task(**{PLANNER: [lambda: self.plan(files=files)]})
                self.assertEqual((result, self.roles()), (0, FULL))
                self.git("reset", "-q", "--hard", start)

    def test_400_lines_and_an_earlier_plan_need_no_division(self):
        for lines, version in ((400, "0.5.0"), (401, "0.4.0")):
            with self.subTest(lines=lines, version=version):
                check_division(self.root, {"version": version, "files": self.files(lines)}, "plano")
