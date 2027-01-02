"""Reading a project: the same inputs of the report, nothing written, and only what changed read again."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from panel_case import CYCLE, REVIEWER, ROOT, SECOND, at, event, gate, record, repository

from panel import context
from panel.source import Reader, Source
from runner import report
from runner.records import telemetry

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

    def cycle(self, name, purpose, sessions=2, task="T001", builder=False):
        """A finished cycle in the current formats, written by the constants of the Runner."""
        common = {"version": telemetry.EVENT_VERSION, "stage": None, "attempt": None, "cycle": name}
        start = event("task_start", 0, **{**dict.fromkeys(telemetry.EVENT_KEYS["task_start"]), "purpose": purpose,
                                          "task_attempt": 1, "comparable": True, "context_builder": builder})
        review = event("review", 29, round=1, verdict="approved", handoff_version="0.4.0", irreversible=[], **dict.fromkeys(
            ("criteria", "severity", "category", "origin", "basis", "previous"), {})) if purpose == "experiment" else None
        end = event("cycle_end", 30, result="finished", code=0, cause=None)
        opened = [event("session", number, role=REVIEWER, session=number) for number in range(1, sessions + 1)]
        write(self.runs / f"{name}.events.ndjson", [{**item, **common, "task": task}
                                                    for item in (start, *opened, review, end) if item])
        write(self.runs / f"{name}.jsonl",
              [{**record(number, REVIEWER, cycle=name, task=task), "version": telemetry.VERSION}
               for number in range(1, sessions + 1)])


VIEWS = ("costs", "performance", "quality", "comparison", "comparison/tasks")


def counted(view, found):
    """The tasks that a tab of Statistics counts."""
    if view == "costs":
        items = found["delivery"]["tasks"] if found["delivery"] else []
    elif view == "performance":
        items = found["attempts"]
    elif view == "quality":
        items = found["tasks"]
    elif view == "comparison":
        items = [point for role in found["roles"].values() for point in role["points"]]
    else:
        items = found["tasks"]
    return {item.get("task", item.get("id")) for item in items}


class PackageFilterTest(Case):
    def statistics(self, view, condition):
        found = Source(self.project)
        found.refresh()
        return found.statistics(view, condition)

    def two_groups(self):
        self.backlog.write_text("| T001 | DONE | — | Primeira | Faz algo. |\n| T002 | DONE | — | Segunda | Faz. |\n")
        self.cycle(CYCLE, "implementation", builder=True)
        self.cycle("20261224T000000-1", "implementation", task="T002")

    def test_each_tab_counts_only_the_tasks_of_the_condition(self):
        # T123 C3.
        self.two_groups()
        for view in VIEWS:
            for condition, tasks in (("all", {"T001", "T002"}), ("with", {"T001"}), ("without", {"T002"})):
                with self.subTest(view=view, condition=condition):
                    found = self.statistics(view, condition)
                    self.assertEqual(counted(view, found), tasks)
                    self.assertEqual(found["package"]["condition"], condition)

    def test_an_empty_group_answers_every_tab(self):
        self.cycle(CYCLE, "implementation", builder=True)
        for view in VIEWS:
            with self.subTest(view=view):
                self.assertEqual(counted(view, self.statistics(view, "without")), set())

    def test_mixed_and_unknown_tasks_only_count_in_the_whole(self):
        # T123 C2 and C6.
        self.two_groups()
        self.cycle("20261225T000000-1", "implementation", builder=False)
        self.cycle("20261226T000000-1", "implementation", task="T003", builder=None)
        for condition, tasks in (("all", {"T001", "T002", "T003"}), ("with", set()), ("without", {"T002"})):
            with self.subTest(condition=condition):
                found = self.statistics("costs", condition)
                self.assertEqual(counted("costs", found), tasks)
                self.assertEqual((found["package"]["mixed"], found["package"]["unknown"]), (["T001"], ["T003"]))

    def test_the_experiment_belongs_to_no_group(self):
        # T123 C7.
        self.backlog.write_text("| T001 | DONE | — | Primeira | Faz algo. |\n")
        self.cycle(CYCLE, "implementation")
        self.cycle("20261224T000000-1", "experiment", builder=True)
        found = self.statistics("costs", "without")
        self.assertEqual((found["delivery"]["sessions"], found["experiment"], found["all"]), (2, None, None))
        compared = found["package"]["compared"]
        self.assertEqual((compared["without"]["cost"]["of"], compared["with"]["cost"]["of"]), (1, 0))
        self.assertEqual(self.statistics("costs", "with")["delivery"], None)
        self.assertEqual(self.statistics("costs", "all")["experiment"]["sessions"], 2)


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

    def test_invalid_configuration_leaves_the_records_readable(self):
        self.cycle(CYCLE, "implementation")
        found = Source(self.project)
        found.refresh()
        before = found.document["calibration"]["proposal"]
        # The report itself refuses this file, and the panel shows the error in the section of the configuration.
        (self.project / "flexus.yaml").write_text("workflows: { critical: { gates: [] } }\n")
        found.refresh()
        self.assertIsNone(found.reader.collect()["workflows"])
        self.assertEqual(found.document["calibration"]["proposal"], before)
        (self.project / "flexus.yaml").write_text("agents: { developer: { model: reasoning } }\n")
        found.refresh()
        self.assertNotEqual(found.document["calibration"]["proposal"], before)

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
                for name in ("status", "tasks", "costs", "performance", "quality", "workflows",
                             "configuration", "flexus", "summary"):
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

    def test_running_cycle_of_the_experiment_stays_in_the_status(self):
        # T121 C7. This process gives its number to the cycle that still runs.
        alive = f"20990101T000000-{os.getpid()}"
        self.cycle(alive, "experiment")
        path = self.runs / f"{alive}.events.ndjson"
        write(path, [json.loads(line) for line in path.read_text().splitlines()[:-1]])
        found = Source(self.project)
        found.refresh()
        self.assertEqual([(cycle["cycle"], cycle["purpose"], cycle["state"]) for cycle in found.status()["cycles"]],
                         [(alive, "experiment", "running")])

    def test_steps_have_the_reviews_and_the_usual_of_their_workflow(self):
        self.backlog.write_text("| T001 | DONE | — | A | Faz. |\n")
        self.cycle(CYCLE, "implementation")
        path = self.runs / f"{CYCLE}.events.ndjson"
        items = [json.loads(line) for line in path.read_text().splitlines()]
        review = {**items[1], "event": "review", "round": 1, "verdict": "approved", "handoff_version": "0.4.0", "irreversible": [],
                  **dict.fromkeys(("criteria", "category", "origin", "basis", "previous"), {}),
                  "severity": {"high": 0, "medium": 1, "low": 0, "note": 0}}
        write(path, [*items[:-1], review, items[-1]])
        found = Source(self.project)
        found.refresh()
        step = found.costs()["delivery"]["tasks"][0]["steps"][0]
        self.assertEqual([(run["verdict"], run["findings"] and run["findings"]["medium"]) for run in step["runs"]],
                         [("approved", 1), (None, None)])
        # A delivery of a known workflow, alone in it, has nothing to be compared with.
        self.assertEqual(step["usual"], {"cost": None, "of": 0, "change": None})

    def test_workflow_of_a_cycle_is_the_one_that_its_runtime_followed(self):
        self.backlog.write_text("| T001 | IN_PROGRESS | — | A | [FLUXO:critical] mexe em permissões. Faz. |\n")
        self.cycle(CYCLE, "implementation")
        old = Source(self.project)
        old.refresh()
        cycle = old.status()["cycles"][0]
        # The event of a runtime without workflows has none: it ran the task as an ordinary one.
        self.assertEqual((cycle["workflow"]["name"], cycle["workflow"]["roles"][-1]), ("standard", REVIEWER))
        path = self.runs / f"{CYCLE}.events.ndjson"
        items = [json.loads(line) for line in path.read_text().splitlines()]
        items[0]["workflow"] = {"name": "critical", "origin": "declared", "reason": "x", "roles": [REVIEWER, SECOND],
                                "red": True, "gates": ["task", "feature"], "corrections": 2, "recoveries": 3,
                                "human_acceptance": True}
        write(path, items)
        old.refresh()
        self.assertEqual(old.status()["cycles"][0]["workflow"], {"name": "critical", "roles": [REVIEWER, SECOND]})
        self.assertEqual(old.task("T001")["history"][0]["workflow"], "critical")
        self.assertEqual(old.ran["T001"]["name"], "critical")

    def test_typical_time_counts_every_attempt_of_a_delivery(self):
        found = Source(self.project)
        found.refresh()
        found.document["time"] = [{"task": task, "total": total, "in_progress": False}
                                  for task, total in (("T001", 3600.0), ("T001", 7200.0), ("T002", 18000.0))]
        done = [{"id": name, "workflow": {"name": "standard"}, "cost": 2.0, "seconds": 60.0, "corrections": 0,
                 "first_review_approved": True} for name in ("T001", "T002")]
        self.assertEqual(found._typical(done), {"standard": {"cost": 2.0, "of": 2, "seconds": 14400.0}})

    def test_cycle_of_before_the_events_did_not_fail(self):
        self.cycle(CYCLE, "implementation")
        (self.runs / f"{CYCLE}.events.ndjson").unlink()
        found = Source(self.project)
        found.refresh()
        self.assertEqual([cycle["state"] for cycle in found.task("T001")["history"]], [None])

    def test_change_says_what_it_does_to_the_cost(self):
        self.cycle(CYCLE, "implementation", sessions=6)
        (self.project / "flexus.yaml").write_text("agents: { reviewer: { model: claude-opus-5-5, effort: high } }\n")
        self.backlog.write_text("| T001 | DONE | — | A | Faz. |\n")
        found = Source(self.project)
        found.refresh()
        # The same tokens cost half in Sonnet, and the reviewer is all the cost of this delivery.
        made = found.propose({"base": {REVIEWER: {"model": "claude-sonnet-5-5", "effort": "high"}}})
        self.assertEqual([(item["workflow"], item["cost"], item["change"]) for item in made["effects"]],
                         [("lightweight", None, None), ("standard", 9.0, -0.5), ("critical", None, None)])

    def test_running_cycle_of_the_experiment_is_recognized(self):
        # This process gives its number to the cycle that still runs.
        alive = f"20990101T000000-{os.getpid()}"
        for name, purpose, expected in ((CYCLE, "experiment", False), (alive, "implementation", False),
                                        (alive, "experiment", True)):
            with self.subTest(name, purpose=purpose):
                self.cycle(name, purpose)
                path = self.runs / f"{name}.events.ndjson"
                write(path, [json.loads(line) for line in path.read_text().splitlines()[:-1]])
                found = Source(self.project)
                found.refresh()
                self.assertIs(found.experimenting(), expected)

    def test_session_of_the_address_is_found(self):
        self.cycle(CYCLE, "implementation")
        found = Source(self.project)
        found.refresh()
        self.assertEqual((found.session(CYCLE, "T001", 2)["number"], found.session(CYCLE, "T001", 9)), (2, None))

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
        self.assertEqual(status["cycles"][0]["title"], "Primeira entrega")
        # The page of a task that can start now has its own command. The second one waits for the first and for a person.
        self.assertTrue(found.task("T001")["run"].endswith("--tasks T001"))
        self.assertIsNone(found.task("T002")["run"])
        self.backlog.write_text(BACKLOG + "| T003 | IN_PROGRESS | — | Aberta | Trabalha. |\n")
        found.refresh()
        self.assertIsNone(found.task("T001")["run"])
        own = Source(runtime, runtime)
        own.refresh()
        self.assertEqual(own.status()["commands"]["resume"], "python scripts/flexus-worktree.py run --resume")


class OwnerTest(Case):
    """What belongs to the project and what belongs to Flexus."""

    def commit(self, *paths):
        subprocess.run(["git", "-C", str(self.project), "add", *paths], check=True)
        subprocess.run(["git", "-C", str(self.project), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c",
                        "commit.gpgsign=false", "commit", "-q", "-m", "muda"], check=True)

    def open(self, runtime=None):
        found = Source(self.project, runtime)
        found.refresh()
        return found

    def test_gate_of_flexus_is_not_an_old_gate_of_the_project(self):
        catalog = self.project / "quality-gates/project.json"
        catalog.parent.mkdir()
        catalog.write_text('{"version": "0.1.0", "gates": [{"id": "testes", "command": ["true"]}]}')
        common = {"version": telemetry.EVENT_VERSION, "stage": None, "attempt": None, "commit": "a" * 40,
                  "gate_stage": "task", "scope": "project", "required": True, "excused": False, "reused_from": None, "repeated": False,
                  "same_as": None, "waiver_expires": None, "definition": "x", "cycle": CYCLE}
        write(self.runs / f"{CYCLE}.events.ndjson",
              [{**gate(name, 1, 2), **common} for name in ("testes", "diff-check", "removido")])
        self.assertEqual({item["gate"]: item["owner"] for item in self.open().performance()["gates"]},
                         {"testes": "project", "diff-check": "flexus", "removido": None})
        catalog.unlink()
        self.assertEqual({item["gate"]: item["owner"] for item in self.open().performance()["gates"]},
                         {"testes": "project", "diff-check": "flexus", "removido": "project"})

    def test_gates_of_the_project_say_when_they_run_and_whether_they_block(self):
        catalog = self.project / "quality-gates/project.json"
        catalog.parent.mkdir()
        catalog.write_text(json.dumps({"version": "0.1.0", "gates": [
            {"id": "lint", "command": ["true"], "stages": ["task"], "profiles": ["swift"]},
            {"id": "cobertura", "command": ["true"], "mode": "diagnostic"}]}))
        self.assertEqual(self.open().configuration()["gates"], [
            {"id": "lint", "stages": ["task"], "profiles": ["swift"], "required": True},
            {"id": "cobertura", "stages": None, "profiles": [], "required": False}])

    def test_configuration_tells_who_chose_each_value(self):
        origins = lambda: {item["name"]: item["origin"] for item in self.open().configuration()["values"]}
        self.assertEqual(origins(), dict.fromkeys(
            ("workflow", "profiles", "paths.tasks", "paths.progress", "paths.architecture"), "default"))
        (self.project / "flexus.yaml").write_text(
            f"runtime: {'a' * 40}\nprofiles: [swift]\npaths: {{ progress: docs/ESTADO.md }}\n")
        found = self.open().configuration()
        self.assertEqual({item["name"]: item["value"] for item in found["values"] if item["origin"] == "project"},
                         {"runtime": "a" * 40, "profiles": ["swift"], "paths.progress": "docs/ESTADO.md"})
        self.assertTrue(found["file"])
        (self.project / "flexus.yaml").write_text("outro: 1\n")
        found = self.open().configuration()
        self.assertEqual((found["values"], bool(found["error"])), ([], True))

    def test_flexus_itself_shows_what_was_not_promoted(self):
        shutil.copytree(ROOT / "schemas", self.project / "schemas")
        self.backlog.write_text("| T001 | DONE | — | Primeira | x |\n| T002 | TODO | — | Segunda | x |\n")
        self.commit("schemas", "docs")
        runtime = self.project.parent / "runtime"
        subprocess.run(["git", "-C", str(self.project), "worktree", "add", "-q", "--detach", str(runtime)], check=True)
        self.assertEqual(self.open(runtime).flexus()["ahead"], {"commits": 0, "tasks": []})
        self.backlog.write_text(self.backlog.read_text().replace("T002 | TODO", "T002 | DONE"))
        self.commit("docs")
        found = self.open(runtime).flexus()
        self.assertEqual(found["ahead"], {"commits": 1, "tasks": [{"id": "T002", "title": "Segunda"}]})
        self.assertRegex(found["runtime"]["promoted_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")

        # The Runner reads the version of Flexus itself from the runtime, never from flexus.yaml.
        self.assertIsNone(self.open(runtime).configuration()["pin"])

    def test_another_project_has_nothing_to_promote_and_fixes_its_version(self):
        runtime = repository(self.project.parent, "runtime")
        shutil.copytree(ROOT / "schemas", runtime / "schemas")
        found = self.open(runtime).flexus()
        self.assertEqual((found["ahead"], found["gates"]), (None, ["diff-check", "task-evidence"]))
        active = subprocess.run(["git", "-C", str(runtime), "rev-parse", "HEAD"], check=True, capture_output=True,
                                text=True).stdout.strip()
        (self.project / "flexus.yaml").write_text("project: p\n")
        self.assertIsNone(self.open(runtime).configuration()["pin"])
        for wanted, accepted in (("b" * 40, False), (active, True)):
            (self.project / "flexus.yaml").write_text(f"runtime: {wanted}\n")
            self.assertEqual(self.open(runtime).configuration()["pin"],
                             {"wanted": wanted, "active": active, "accepted": accepted})
        # A validated version that is not the active one is accepted too.
        subprocess.run(["git", "-C", str(runtime), "-c", "user.name=T", "-c", "user.email=t@example.invalid",
                        "-c", "commit.gpgsign=false", "commit", "-q", "--allow-empty", "-m", "next"], check=True)
        subprocess.run(["git", "-C", str(runtime), "update-ref", f"refs/flexus/validated/{active}", active], check=True)
        (self.project / "flexus.yaml").write_text(f"runtime: {active}\n")
        self.assertTrue(self.open(runtime).configuration()["pin"]["accepted"])
        self.assertEqual((self.open().flexus()["runtime"], self.open().configuration()["pin"]), (None, None))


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
