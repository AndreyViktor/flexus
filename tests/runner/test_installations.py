"""Edge cases of the record of the versions in use, without opening any cycle."""
import json
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest

from runner import executions, installations
from runner.machine import projects, state
from test_state import AGENTS, CYCLE

REVISION = "a" * 40


class InstallationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        self.worktrees = SimpleNamespace(development=root / "dev", common=root / "dev/.git")
        self.worktrees.common.mkdir(parents=True)
        self.project = root / "consumer"
        subprocess.run(["git", "init", "-q", str(self.project)], check=True)

    def using(self):
        return installations.using(self.worktrees.common, self.project, self.project / ".git", REVISION)

    def records(self):
        return list((self.worktrees.common / installations.DIRECTORY).glob("*.json"))

    def test_panel_remembers_projects_until_a_person_hides_them(self):
        common = self.worktrees.common
        for command in (projects.hide, projects.show):
            with self.assertRaisesRegex(RuntimeError, "não conhece"):
                command(common, self.project)
        self.assertEqual(projects.visible(common), [])
        projects.remember(common, self.project)
        self.assertEqual(projects.visible(common), [self.project])
        projects.hide(common, self.project)
        projects.remember(common, self.project)
        self.assertEqual(projects.visible(common), [])
        projects.show(common, self.project)
        self.assertEqual(projects.visible(common), [self.project])
        self.project.rename(self.project.with_name("outro"))
        self.assertEqual(projects.visible(common), [])

    def test_record_lasts_as_long_as_the_use(self):
        with self.using():
            self.assertEqual(installations.usage(self.worktrees),
                             ([installations.Use(self.project, REVISION)], []))
        self.assertEqual(self.records(), [])

    def test_unreadable_execution_keeps_the_record_without_the_process(self):
        directory = self.project / ".git" / state.DIRECTORY
        directory.mkdir(mode=0o700)
        (directory / state.CURRENT).write_text("{")
        with self.using():
            pass
        record, = self.records()
        self.assertIsNone(json.loads(record.read_text())["process"])
        uses, problems = installations.usage(self.worktrees)
        self.assertEqual(uses, [])
        self.assertIn(str(record), problems[0])

    def test_dead_controller_is_not_running(self):
        with self.using():
            record, = self.records()
            data = json.loads(record.read_text())
            data["process"]["identity"] = "outra"
            record.write_text(json.dumps(data))
            self.assertEqual(installations.usage(self.worktrees), ([], []))

    def test_a_resumable_execution_in_a_worktree_keeps_its_version_in_use(self):
        for name, value in (("user.name", "Test"), ("user.email", "test@example.invalid"), ("commit.gpgsign", "false")):
            subprocess.run(["git", "config", name, value], cwd=self.project, check=True)
        subprocess.run(["git", "commit", "-qm", "base", "--allow-empty"], cwd=self.project, check=True)
        common = self.project / ".git"
        with executions.reserve(common, self.project, "T001") as (record, _):
            execution = state.Execution(record.directory / state.DIRECTORY, {**CYCLE, "runtime": REVISION}, AGENTS)
            with self.assertRaises(RuntimeError), execution:
                execution.begin("T001", record.base, "developer", selection=None, queue=None, limit=1, started=1,
                                corrections=2)
                raise RuntimeError("parada")
            with installations.using(self.worktrees.common, record.worktree, record.directory, REVISION):
                pass
        # The worktree was preserved, and its own state keeps the version, although the project has no execution.
        self.assertEqual(installations.usage(self.worktrees),
                         ([installations.Use(record.worktree, REVISION, "stopped")], []))

    def test_unreadable_record_and_missing_project_are_reported_with_the_record(self):
        directory = self.worktrees.common / installations.DIRECTORY
        directory.mkdir()
        (directory / "broken.json").write_text("{")
        (directory / "gone.json").write_text(json.dumps(
            {"version": installations.VERSION, "project": str(self.project / "gone"), "runtime": REVISION,
             "process": None}))
        uses, problems = installations.usage(self.worktrees)
        self.assertEqual(uses, [])
        self.assertEqual(len(problems), 2)
        for name in ("broken.json", "gone.json"):
            self.assertTrue(any(str(directory / name) in problem for problem in problems), name)


if __name__ == "__main__":
    unittest.main()
