"""The comparison of agents in a stage: one line for each agent, one point for each task, read through the panel."""
from __future__ import annotations

import unittest

from panel_case import DEVELOPER, REVIEWER, event, inputs, record, row
from test_source import Case, write

from panel.__main__ import Panel
from panel.comparison import comparison
from panel.records import sessions
from panel.source import Source
from runner import report
from runner.records import telemetry

DONE = ("| T001 | DONE | — | Primeira entrega | Faz algo. |\n"
        "| T002 | DONE | — | Segunda entrega | Faz outra coisa. |\n"
        "| T003 | DONE | — | Terceira entrega | Faz mais uma coisa. |\n")


class ComparisonTest(Case):
    def developer(self, name, task, model, effort):
        """A finished cycle of one task whose only session is the developer's, with the agent given."""
        common = {"version": telemetry.EVENT_VERSION, "stage": None, "attempt": None, "cycle": name}
        start = event("task_start", 0, task=task, **{**dict.fromkeys(telemetry.EVENT_KEYS["task_start"]),
                                                     "purpose": "implementation", "task_attempt": 1, "comparable": True})
        opened = event("session", 1, task=task, role=DEVELOPER, session=1)
        end = event("cycle_end", 2, task=task, result="finished", code=0, cause=None)
        write(self.runs / f"{name}.events.ndjson", [{**item, **common} for item in (start, opened, end)])
        write(self.runs / f"{name}.jsonl", [{**record(1, DEVELOPER, cycle=name, task=task, model=model, effort=effort),
                                             "version": telemetry.VERSION}])

    def test_stage_gives_one_line_per_agent_and_one_point_per_task(self):
        self.backlog.write_text(DONE)
        self.developer("20261221T000000-1", "T001", "claude-opus-5-5", "high")
        self.developer("20261221T010000-1", "T002", "claude-sonnet-5-5", "low")
        self.developer("20261221T020000-1", "T003", "claude-opus-5-5", "low")
        found = Panel([self.project]).get("/api/projects/projeto/comparison")
        self.assertIsNotNone(found)
        view = found["roles"][DEVELOPER]["views"]["all"]
        # Each agent is model and effort, in the order of its first use, and each task is one point.
        self.assertEqual([(agent["model"], agent["effort"], agent["tasks"]) for agent in view["agents"]],
                         [("claude-opus-5-5", "high", 1), ("claude-sonnet-5-5", "low", 1),
                          ("claude-opus-5-5", "low", 1)])
        self.assertEqual([(point["task"], point["model"], point["effort"])
                          for point in found["roles"][DEVELOPER]["points"]],
                         [("T001", "claude-opus-5-5", "high"), ("T002", "claude-sonnet-5-5", "low"),
                          ("T003", "claude-opus-5-5", "low")])

    def test_experiment_changes_no_value(self):
        self.backlog.write_text(DONE)
        self.developer("20261221T000000-1", "T001", "claude-opus-5-5", "high")
        found = Source(self.project)
        found.refresh()
        before = found.comparison()
        self.cycle("20261224T000000-1", "experiment")
        found.refresh()
        self.assertEqual(found.comparison(), before)
        self.assertEqual(list(before["roles"]), [DEVELOPER])


def session(task, model="a", role=DEVELOPER, **extra):
    return row(role, task=task, model=model, **{"max_context_tokens": 1000, **extra})


def compared(rows, order=None, workflows=None, quality=None, states=None):
    """The comparison of sessions of finished tasks, without review unless the quality says one."""
    order = order or list(dict.fromkeys(item["task"] for item in rows))
    tasks = [{"id": name, "state": (states or {}).get(name, "DONE"),
              "workflow": {"name": (workflows or {}).get(name, "standard")}} for name in order]
    known = {name: {"first_review_approved": None, "corrections": 0, **(quality or {}).get(name, {})}
             for name in order}
    return comparison(rows, tasks, known, order)


def view(found, name="all", role=DEVELOPER):
    return found["roles"][role]["views"][name]


NAMES = [f"T{number:03}" for number in range(1, 13)]


class ValuesTest(unittest.TestCase):
    def test_medians_and_the_difference_need_the_minimum_sample(self):
        rows = [session(name, "a", cost=2.0) for name in NAMES[:5]]
        rows += [session(name, "b", cost=1.0, duration_seconds=90.0) for name in NAMES[5:9]]
        found = view(compared(rows))
        self.assertEqual([(line["tasks"], line["medians"]["cost"]) for line in found["agents"]], [(5, 2.0), (4, None)])
        self.assertIsNone(found["compared"])
        self.assertEqual(len(compared(rows)["roles"][DEVELOPER]["points"]), 9)
        found = view(compared([*rows, session(NAMES[9], "b", cost=1.0, duration_seconds=90.0)]))
        self.assertEqual(found["compared"], {"agent": {"model": "b", "effort": "low"},
                                             "against": {"model": "a", "effort": "low"},
                                             "cost": -0.5, "seconds": 0.5})

    def test_each_measure_has_its_own_minimum_and_a_partial_sum_is_not_measured(self):
        rows = [session(name, cost=1.0) for name in NAMES[:5]]
        rows.append(session(NAMES[4], cost=None, duration_seconds=30.0, max_context_tokens=3000))
        found = compared(rows)
        point = found["roles"][DEVELOPER]["points"][4]
        self.assertEqual((point["cost"], point["seconds"], point["max_context_tokens"]), (None, 90.0, 3000))
        self.assertEqual(view(found)["missing"], {"cost": [NAMES[4]], "seconds": [], "max_context_tokens": []})
        self.assertEqual(view(found)["agents"][0]["medians"], {"cost": None, "seconds": 60.0,
                                                               "max_context_tokens": 1000})

    def test_a_task_of_two_agents_is_mixed_only_in_that_step(self):
        rows = [session("T001", "a"), session("T001", "c", REVIEWER), session("T001", "b")]
        found = compared(rows)
        self.assertEqual(found["roles"][DEVELOPER]["points"], [])
        self.assertEqual(view(found)["agents"], [])
        self.assertEqual(view(found)["mixed"], [{"task": "T001", "agents": [
            {"model": "a", "effort": "low"}, {"model": "b", "effort": "low"}]}])
        self.assertEqual(view(found, role=REVIEWER)["agents"][0]["tasks"], 1)

    def test_approval_and_corrections_are_the_ones_of_the_report(self):
        records = [{**record(1, cycle=f"2026122{number}T000000-1", task=name), "version": telemetry.VERSION}
                   for number, name in enumerate(NAMES[:3])]
        review = lambda name, verdict, minute: event("review", minute, task=name, round=1, verdict=verdict,
                                                     handoff_version="0.4.0")
        events = [review("T001", "approved", 5), review("T002", "changes_requested", 5),
                  event("correction", 6, task="T002", round=1), review("T002", "approved", 7)]
        document = report.build(inputs(records, events))
        line = view(compared(sessions(document, records, report.prices.load_table()), quality={
            name: found["quality"] for name, found in document["tasks"].items()}))["agents"][0]
        group = document["groups"]["configuration"][f"{DEVELOPER}/claude-opus-5-5/high"]
        self.assertEqual((line["tasks"], line["approved"], line["reviewed"], line["corrections"]),
                         (3, group["first_review"]["approved"], group["first_review"]["tasks"], group["corrections"]))
        self.assertEqual((line["approved"], line["reviewed"], line["corrections"]), (1, 2, 1))

    def test_evolution_follows_the_order_of_the_runs_and_the_workflow(self):
        order = ["T007", "T001", "T006", "T002", "T005", "T003", "T004"]
        rows = [session(name, cost=float(index)) for index, name in enumerate(order)]
        rows[2]["cost"] = None
        found = compared(rows, workflows={"T007": "critical"})
        self.assertEqual([(item["task"], item["median"]) for item in view(found)["evolution"]["cost"]],
                         [("T007", None), ("T001", None), ("T002", None), ("T005", None), ("T003", 3.0),
                          ("T004", 4.0)])
        self.assertEqual([item["median"] for item in view(found, "standard")["evolution"]["cost"]],
                         [None, None, None, None, 4.0])
        self.assertEqual(list(found["roles"][DEVELOPER]["views"]), ["all", "standard", "critical"])
        self.assertEqual(view(found, "critical")["agents"][0]["tasks"], 1)

    def test_an_open_task_stays_out_and_one_without_backlog_line_stays_in(self):
        rows = [session("T001"), session("T002")]
        found = comparison(rows, [{"id": "T001", "state": "IN_PROGRESS", "workflow": {"name": "standard"}}],
                           {name: {"first_review_approved": None, "corrections": 0} for name in ("T001", "T002")},
                           ["T001", "T002"])
        self.assertEqual(found["unfinished"], ["T001"])
        self.assertEqual([(point["task"], point["workflow"]) for point in found["roles"][DEVELOPER]["points"]],
                         [("T002", None)])
        self.assertEqual(list(found["roles"][DEVELOPER]["views"]), ["all"])
