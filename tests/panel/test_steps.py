"""Each step of a task in the cost view: its agents, kept apart by harness, model and effort, with their own cost and share."""
from __future__ import annotations

import unittest

from panel_case import DEVELOPER, TESTER, row

from panel import costs

OPUS, HAIKU = "claude-opus-5-5", "claude-haiku-5-5"


class StepsTest(unittest.TestCase):
    def test_two_models_in_one_step_are_two_agents_with_their_own_cost(self):
        rows = [row(TESTER, task="T001", minute=1, cost=1.0),
                row(DEVELOPER, task="T001", minute=5, cost=2.0, model=OPUS),
                row(DEVELOPER, task="T001", minute=15, cost=6.0, model=HAIKU, **{"pass": "correction"})]
        task = {item["task"]: item for item in costs.costs(rows, {})["tasks"]}["T001"]
        steps = {step.get("role"): step for step in task.get("steps", [])}
        self.assertIn(DEVELOPER, steps)
        agents = {agent.get("model"): agent for agent in steps[DEVELOPER].get("agents", [])}
        self.assertEqual(set(agents), {OPUS, HAIKU})
        self.assertEqual((agents[OPUS]["cost"], agents[HAIKU]["cost"]), (2.0, 6.0))
        self.assertEqual((agents[OPUS]["sessions"], agents[HAIKU]["sessions"]), (1, 1))
        # The share is of the task: 2 of 9, 6 of 9. Together with the tester's 1 of 9, the parts add up to 1.
        self.assertAlmostEqual(agents[OPUS]["share"], 2 / 9)
        self.assertAlmostEqual(agents[HAIKU]["share"], 6 / 9)
        self.assertAlmostEqual(sum(agent["share"] for step in steps.values() for agent in step.get("agents", [])), 1)
