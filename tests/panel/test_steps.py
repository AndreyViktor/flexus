"""Each step of a task in the cost view: its agents, kept apart by harness, model and effort, with their own cost and share."""
from __future__ import annotations

import unittest

from panel_case import CYCLE, DEVELOPER, REVIEWER, SECOND, TESTER, at, event, inputs, record, row

from panel import costs, records
from runner import report

OPUS, HAIKU = "claude-opus-5-5", "claude-haiku-5-5"


def delivery(task, workflow="standard"):
    return {"id": task, "cost": 1.0, "seconds": 60.0, "workflow": {"name": workflow}, "first_review_approved": True,
            "corrections": 0}


def step(found, task, role):
    entry = {item["task"]: item for item in found["tasks"]}[task]
    return {item["role"]: item for item in entry["steps"]}[role]


def recorded(found):
    """The sessions of raw records, as the panel reads them."""
    document = report.build(found)
    return document, records.sessions(document, found["records"], found["prices"])


class StepsTest(unittest.TestCase):
    def test_one_model_in_two_efforts_is_two_agents(self):
        rows = [row(minute=1, effort="low", cost=1.0), row(minute=2, effort="max", cost=3.0),
                row(minute=3, effort=None, cost=4.0)]
        found = step(costs.costs(rows, {}), "T001", DEVELOPER)
        self.assertEqual({item["effort"]: (item["cost"], item["share"], item["sessions"]) for item in found["agents"]},
                         {"low": (1.0, .125, 1), "max": (3.0, .375, 1), None: (4.0, .5, 1)})
        self.assertEqual((found["cost"], found["share"], found["sessions"], found["usual"]), (8.0, 1.0, 3, None))

    def compare(self, others, current=6.0, done=True, extra=()):
        tasks = [f"T{number:03d}" for number in range(2, 2 + len(others))]
        rows = [row(task=task, cost=cost) for task, cost in zip(tasks, others)]
        rows += [row(task="T001", cost=current), *extra]
        finished = [delivery(task) for task in (*tasks, *(["T001"] if done else []), "T090", "T091")]
        names = {**dict.fromkeys((*tasks, "T001", "T091"), "standard"), "T090": "critical"}
        rows += [row(task="T090", cost=100.0), row(task="T091", cost=100.0), row(task="T091", cost=None)]
        return step(costs.costs(rows, {}, finished, names), "T001", DEVELOPER)["usual"]

    def test_step_is_compared_only_with_enough_other_deliveries_of_the_workflow(self):
        # The task itself, the critical delivery and the step with a session without cost stay out.
        self.assertEqual(self.compare([1.0, 2.0, 3.0, 4.0]), {"cost": None, "of": 4, "change": None})
        self.assertEqual(self.compare([1.0, 2.0, 3.0, 4.0, 5.0]), {"cost": 3.0, "of": 5, "change": 1.0})

    def test_step_that_may_still_grow_or_is_not_whole_has_no_change(self):
        others = [1.0, 2.0, 3.0, 4.0, 5.0]
        self.assertEqual(self.compare(others, done=False), {"cost": 3.0, "of": 5, "change": None})
        self.assertEqual(self.compare(others, extra=[row(task="T001", cost=None)]),
                         {"cost": 3.0, "of": 5, "change": None})

    def test_repeated_work_has_its_reason(self):
        again = "20261224T000000-1"
        def session(number, role, cost, **extra):
            return record(number, role, cost_usd=cost, **extra)
        def start(cycle, task_attempt):
            return event("task_start", 0, cycle=cycle, task_attempt=task_attempt, purpose="implementation",
                         previous_attempt=None, reason=None, comparable=True)
        made = [session(1, DEVELOPER, 1.0), session(2, REVIEWER, 1.0, result="changes_requested"),
                session(3, DEVELOPER, 2.0, result="failed", cause="delivery"),
                session(4, DEVELOPER, 3.0, result="failed", cause="quota"),
                session(5, DEVELOPER, 4.0), session(6, DEVELOPER, 5.0, cycle=again)]
        _, rows = recorded(inputs(made, [start(CYCLE, 1), start(again, 2)]))
        found = costs.costs(rows, {})
        developer = step(found, "T001", DEVELOPER)
        self.assertEqual(developer["passes"], {
            "correction": {"sessions": 1, "cost": 2.0}, "recovery": {"sessions": 1, "cost": 3.0},
            "resumed": {"sessions": 1, "cost": 4.0}, "restart": {"sessions": 1, "cost": 5.0}})
        self.assertEqual((developer["sessions"], developer["again"]), (5, 14.0))
        self.assertEqual((step(found, "T001", REVIEWER)["again"], found["tasks"][0]["again"]), (0, 14.0))

    def test_consumption_of_a_step_is_the_one_of_the_report(self):
        def session(number, role, read, peak):
            return record(number, role, input_tokens=1000, cache_read_tokens=read, output_tokens=10 * number,
                          calls=number, max_context_tokens=peak, duration_seconds=30.0 * number)
        made = [session(1, DEVELOPER, 500, 900), session(2, DEVELOPER, 700, 400), session(3, REVIEWER, 100, 300),
                session(4, REVIEWER, 300, 800)]
        document, rows = recorded(inputs(made))
        found = costs.costs(rows, {})
        for role in (DEVELOPER, REVIEWER):
            mine, group = step(found, "T001", role), document["groups"]["role"][role]
            for name, key in (("seconds", "duration_seconds"), ("input_tokens", "input_tokens"),
                              ("output_tokens", "output_tokens"), ("calls", "calls"),
                              ("max_context_tokens", "max_context_tokens")):
                self.assertEqual(mine[name], group[key]["value"], name)
            self.assertEqual(mine["cache_share"], group["cache_read_tokens"]["value"] / group["input_tokens"]["value"])
        self.assertEqual(step(found, "T001", DEVELOPER)["max_context_tokens"], 900)

    def test_review_has_its_verdict_and_findings(self):
        def review(session, verdict, role=REVIEWER, **severity):
            return event("review", session, role=role, session=session, verdict=verdict,
                         severity={**dict.fromkeys(("high", "medium", "low", "note"), 0), **severity})
        rows = [row(REVIEWER, number=1, result="changes_requested"), row(REVIEWER, number=2),
                row(SECOND, number=3), row(REVIEWER, number=4)]
        events = [review(1, "changes_requested", high=2), review(2, "approved", low=1, note=3),
                  review(3, "approved", SECOND),
                  # The same number of another cycle is another session.
                  {**review(4, "approved"), "cycle": "20261224T000000-1"}]
        found = costs.costs(rows, {}, events=events)
        runs = [*step(found, "T001", REVIEWER)["runs"], *step(found, "T001", SECOND)["runs"]]
        self.assertEqual({item["number"]: (item["verdict"], item["findings"]) for item in runs}, {
            1: ("changes_requested", {"high": 2, "medium": 0, "low": 0, "note": 0}),
            2: ("approved", {"high": 0, "medium": 0, "low": 1, "note": 3}),
            3: ("approved", {"high": 0, "medium": 0, "low": 0, "note": 0}),
            4: (None, None)})
        self.assertEqual({item["cycle"] for item in runs}, {CYCLE})

    def test_what_was_not_measured_is_null_and_counted(self):
        measured = {"input_tokens": 100, "cache_read_tokens": 50, "output_tokens": 7, "calls": 2,
                    "max_context_tokens": 90}
        rows = [row(minute=1, cost=2.0, **measured), row(minute=2, cost=None, seconds=30.0, **{"pass": "correction"}),
                row(TESTER, minute=3, cost=None, duration_seconds=None),
                row(REVIEWER, minute=4, cost=1.0, started_at=at(4))]
        entry = costs.costs(rows, {})["tasks"][0]
        steps = {item["role"]: item for item in entry["steps"]}
        self.assertEqual((entry["cost"], sum(item["cost"] or 0 for item in entry["steps"])), (3.0, 3.0))
        self.assertEqual(sum(agent["cost"] or 0 for item in entry["steps"] for agent in item["agents"]), 3.0)
        developer, tester = steps[DEVELOPER], steps[TESTER]
        self.assertEqual((developer["cost"], developer["output_tokens"], developer["cache_share"], developer["seconds"]),
                         (2.0, 7, .5, 90.0))
        self.assertEqual(developer["missing"], dict.fromkeys(
            ("cost", "input_tokens", "output_tokens", "cache_share", "calls", "max_context_tokens"), 1))
        self.assertEqual({tester[name] for name in ("cost", "share", "seconds", "input_tokens", "output_tokens",
                                                    "cache_share", "calls", "max_context_tokens")}, {None})
        # A repetition without any known cost is not free.
        self.assertIsNone(developer["again"])
        self.assertIsNone(entry["again"])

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
