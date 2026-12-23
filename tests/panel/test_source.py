"""Reading a project: the same inputs of the report, nothing written, and only what changed read again."""
from __future__ import annotations

import json
import shutil
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from panel_case import CYCLE, REVIEWER, ROOT, at, event, record, repository

from panel import context, source
from panel.source import Reader, Source
from runner import experiment, report, telemetry

BACKLOG = ("| T001 | TODO | — | Primeira entrega | Faz algo. |\n| T002 | TODO | T001 | Segunda | "
           "[AGUARDA_HUMANO] Autorizar o custo. |\n")


def write(path, items):
    path.write_text("".join(json.dumps(item) + "\n" for item in items))


class Case(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = repository(directory.name)
        (self.project / "docs").mkdir()
        self.backlog = self.project / "docs/TASKS.md"
        self.backlog.write_text(BACKLOG)
        self.runs = self.project / ".git/flexus-runs"
        self.runs.mkdir()

    def cycle(self, name, purpose, sessions=2):
        """A finished cycle in the current formats, written by the constants of the Runner."""
        common = {"version": telemetry.EVENT_VERSION, "stage": None, "attempt": None, "cycle": name}
        start = event("task_start", 0, purpose=purpose, task_attempt=1, previous_attempt=None, previous_state=None,
                      reason=None, quality_failure=None, comparable=True)
        review = event("review", 29, round=1, verdict="approved", **dict.fromkeys(
            ("criteria", "severity", "category", "origin", "basis", "previous"), {})) if purpose == "experiment" else None
        end = event("cycle_end", 30, result="finished", code=0, cause=None)
        opened = [event("session", number, role=REVIEWER, session=number) for number in range(1, sessions + 1)]
        write(self.runs / f"{name}.events.ndjson", [{**item, **common} for item in (start, *opened, review, end) if item])
        write(self.runs / f"{name}.jsonl", [{**record(number, REVIEWER, cycle=name), "version": telemetry.VERSION}
                                            for number in range(1, sessions + 1)])


class ReaderTest(Case):
    def test_inputs_equal_the_ones_of_the_report(self):
        for path in (ROOT / "tests/runner/fixtures/events").glob("*.ndjson"):
            shutil.copy(path, self.runs / f"20261201T000000-{path.stem.replace('.', '')}.events.ndjson")
        self.cycle(CYCLE, "implementation")
        reader = Reader(self.project)
        for change in (lambda: None, lambda: self.cycle("20261224T000000-1", "experiment"),
                       lambda: self.cycle(CYCLE, "implementation", 3), lambda: self.backlog.write_text("")):
            change()
            self.assertEqual(reader.collect(), report.collect(self.project))
        self.assertEqual(len(reader.collect()["records"]), 5)

    def test_only_the_changed_file_is_read_again(self):
        self.cycle(CYCLE, "implementation")
        self.cycle("20261224T000000-1", "implementation")
        reader = Reader(self.project)
        reader.collect()
        self.cycle(CYCLE, "implementation", 3)
        with mock.patch.object(telemetry, "load", wraps=telemetry.load) as load, \
                mock.patch.object(report, "commits") as commits:
            reader.collect()
        self.assertEqual([call.args[0].stem for call in load.call_args_list], [CYCLE])
        commits.assert_not_called()


class SourceTest(Case):
    def test_report_is_rebuilt_only_after_a_change_and_nothing_is_written(self):
        self.cycle(CYCLE, "implementation")
        found = Source(self.project)
        before = {path: path.stat().st_mtime_ns for path in self.project.rglob("*")}
        with mock.patch.object(found.reader, "collect", wraps=found.reader.collect) as collect:
            for _ in range(2):
                for name in ("status", "tasks", "costs", "performance", "quality", "experiment", "workflows",
                             "configuration", "summary"):
                    found.refresh()
                    getattr(found, name)()
                found.task("T001")
                found.session(CYCLE, "T001", 1)
            self.assertEqual(collect.call_count, 1)
            self.assertEqual({path: path.stat().st_mtime_ns for path in self.project.rglob("*")}, before)
            self.backlog.write_text(BACKLOG.replace("| T001 | TODO", "| T001 | DONE"))
            found.refresh()
            self.assertEqual((found.tasks()["tasks"][0]["state"], collect.call_count), ("DONE", 2))

    def test_experiment_stays_out_of_the_deliveries(self):
        self.cycle(CYCLE, "implementation")
        self.cycle("20261224T000000-1", "experiment")
        found = Source(self.project)
        found.refresh()
        costs = found.costs()
        self.assertEqual({name: view["total"] for name, view in costs.items()},
                         {"delivery": 3.0, "experiment": 3.0, "all": 6.0})
        self.assertEqual(sum(row["sessions"] for row in found.workflows()["history"]), 2)
        # The review of an execution says nothing about the first review of the delivery.
        self.assertEqual(found.quality()["first_review"], {"approved": 0, "tasks": 0})
        self.assertEqual([cycle["purpose"] for cycle in found.task("T001")["history"]], ["experiment", "implementation"])

    def test_project_without_experiment_and_with_it(self):
        found = Source(self.project)
        found.refresh()
        self.assertEqual((found.experiment(), found.status()["experiment"]), (None, None))
        experiment.append(self.project / ".git", {"task": "T001", "condition": "A", "state": "finished", "cycle": None})
        found.refresh()
        self.assertEqual((found.experiment()["done"], found.status()["experiment"]), (1, {"done": 1, "of": 1}))

    def test_session_of_the_address_is_found(self):
        self.cycle(CYCLE, "implementation")
        found = Source(self.project)
        found.refresh()
        self.assertEqual((found.session(CYCLE, "T001", 2)["number"], found.session(CYCLE, "T001", 9)), (2, None))
        self.assertEqual([other["number"] for other in found.session(CYCLE, "T001", 2)["others"]], [1, 2])

    def test_commands_reach_this_project_and_the_next_task(self):
        self.cycle(CYCLE, "implementation")
        self.assertEqual(Source(self.project, self.project / "absent")._commands("T001"), {})
        runtime = repository(self.project.parent, "runtime")
        (runtime / "scripts").mkdir()
        (runtime / "scripts/flexus-worktree.py").write_text("")
        found = Source(self.project, runtime)
        found.refresh()
        status = found.status()
        self.assertEqual(status["commands"]["run"], "python ../runtime/scripts/flexus-worktree.py run --project-dir "
                         f"{self.project} --harness claude-code --tasks T001")
        self.assertEqual((status["cycles"][0]["title"], status["cycles"][0]["trivial"]), ("Primeira entrega", False))
        # The page of a task that can start now has its own command. The second one waits for the first and for a person.
        self.assertTrue(found.task("T001")["run"].endswith("--tasks T001"))
        self.assertIsNone(found.task("T002")["run"])
        self.backlog.write_text(BACKLOG + "| T003 | IN_PROGRESS | — | Aberta | Trabalha. |\n")
        found.refresh()
        self.assertIsNone(found.task("T001")["run"])
        own = Source(runtime, runtime)
        own.refresh()
        self.assertEqual(own.status()["commands"]["resume"], "python scripts/flexus-worktree.py run --resume")


class ContextTest(Case):
    def build(self, skill, text=""):
        found = Source(self.project)
        found.refresh()
        return context.build(found, skill, text)

    def test_each_skill_receives_what_it_needs(self):
        self.cycle(CYCLE, "implementation")
        self.assertEqual(json.loads(self.build("costs"))["custo_total_usd"], 3.0)
        self.assertEqual(json.loads(self.build("plan"))["proxima"], "T001")
        self.assertEqual(json.loads(self.build("specify"))["proximo_id_livre"], "T003")
        self.assertEqual(json.loads(self.build("debug"))["ultimos_ciclos"][0]["estado"], "finished")
        self.assertEqual(self.build("explain", "Como funciona a retomada?"), "")

    def test_named_task_goes_with_any_skill(self):
        self.cycle(CYCLE, "implementation")
        found = json.loads(self.build("explain", "Por que T001 demorou? E a T999?"))
        self.assertEqual(list(found), ["T001"])
        self.assertEqual(found["T001"]["ciclos"][0]["custo_usd"], 3.0)

    def test_text_never_passes_the_limit_and_stays_valid(self):
        self.backlog.write_text("".join(f"| T{number:03d} | TODO | — | {'título longo ' * 20} | x |\n"
                                        for number in range(1, 200)))
        found = self.build("plan")
        self.assertLessEqual(len(found), context.MAXIMUM)
        self.assertEqual(json.loads(found)["proxima"], "T001")


if __name__ == "__main__":
    unittest.main()
