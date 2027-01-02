"""A validação do roteiro aponta, com o número do passo e o motivo, o que impede a autorização."""
import importlib
import unittest


def plan_module():
    try:
        return importlib.import_module("runner.machine.runbook_plan")
    except ImportError as error:
        raise AssertionError(f"runbook_plan ainda não existe: {error}") from None


class PromoteFirstTests(unittest.TestCase):
    def test_promotion_before_any_cycle_is_refused_with_step_and_reason(self):
        plan = plan_module()
        problems = plan.problems(plan.parse_steps(["promote"]), {})
        self.assertEqual(len(problems), 1)
        number, reason = problems[0]
        self.assertEqual(number, 1)
        self.assertIn("ciclo", reason)


if __name__ == "__main__":
    unittest.main()
