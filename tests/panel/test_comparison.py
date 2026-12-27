"""The comparison of agents in a stage: one line for each agent, one point for each task, read through the panel."""
from __future__ import annotations

from panel_case import DEVELOPER, record, event
from test_source import Case, write

from panel.__main__ import Panel
from runner import telemetry

DONE = ("| T001 | DONE | — | Primeira entrega | Faz algo. |\n"
        "| T002 | DONE | — | Segunda entrega | Faz outra coisa. |\n"
        "| T003 | DONE | — | Terceira entrega | Faz mais uma coisa. |\n")


class ComparisonTest(Case):
    def developer(self, name, task, model, effort):
        """A finished cycle of one task whose only session is the developer's, with the agent given."""
        common = {"version": telemetry.EVENT_VERSION, "stage": None, "attempt": None, "cycle": name}
        start = event("task_start", 0, task=task, purpose="implementation", task_attempt=1, previous_attempt=None,
                      previous_state=None, reason=None, quality_failure=None, comparable=True, workflow=None)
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
