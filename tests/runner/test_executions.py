"""Identity, task conflicts and life of the worktrees of the executions, on real Git and without any harness."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from runner import executions, state
from runner.runtimes import exclusive
from test_state import AGENTS, CYCLE

ROOT = Path(__file__).resolve().parents[2]
BACKLOG = "| T001 | TODO | — | one | evidence |\n| T002 | TODO | — | two | evidence |\n"


class ExecutionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve() / "project"
        (self.root / "docs").mkdir(parents=True)
        self.common = self.root / ".git"
        self.git("init", "-q", "-b", "main")
        for name, value in (("user.name", "Test"), ("user.email", "test@example.invalid"),
                            ("commit.gpgsign", "false")):
            self.git("config", name, value)
        (self.root / "docs/TASKS.md").write_text(BACKLOG)
        self.git("add", ".")
        self.git("commit", "-qm", "base")

    def git(self, *args, root=None):
        return subprocess.run(["git", *args], cwd=root or self.root, check=True, capture_output=True,
                              text=True).stdout.strip()

    def open_task(self, directory, own, task, queue=None):
        """Record a new attempt in an execution, as the Runner does, and return the document."""
        execution = state.Execution(directory / state.DIRECTORY, CYCLE, AGENTS,
                                    claims=executions.Claims(self.common, own))
        execution.begin(task, self.git("rev-parse", "HEAD"), "developer", selection=queue, queue=queue, limit=1,
                        started=1, corrections=2)
        return execution.load()

    def change_state(self, directory, value):
        path = directory / state.DIRECTORY / state.CURRENT
        path.write_text(json.dumps({**json.loads(path.read_text()), "state": value}))

    def commit_in(self, worktree, task=None):
        if task:
            path = worktree / "docs/TASKS.md"
            path.write_text(path.read_text().replace(f"| {task} | TODO", f"| {task} | DONE"))
        else:
            (worktree / "note.txt").write_text("work\n")
        self.git("add", ".", root=worktree)
        self.git("commit", "-qm", f"{task or 'T001'} work", root=worktree)

    def reserve(self, task="T001"):
        return executions.reserve(self.common, self.root, task)

    def test_execution_without_work_is_removed_and_its_number_is_not_reused(self):
        head = self.git("rev-parse", "HEAD")
        with self.reserve() as (record, _):
            self.assertEqual((record.id, record.base, record.source), ("T001-1", head, "main"))
            self.assertTrue(record.worktree.is_dir())
        self.assertFalse(record.worktree.exists())
        self.assertEqual(self.git("branch", "--list", "flexus/*"), "")
        self.assertEqual((self.git("status", "--porcelain"), self.git("rev-parse", "HEAD")), ("", head))
        with self.reserve() as (record, _):
            self.assertEqual(record.id, "T001-2")

    def test_work_that_is_not_integrated_or_committed_is_preserved_until_merged(self):
        with self.reserve() as (committed, _):
            self.open_task(committed.directory, committed.id, "T001")
            self.commit_in(committed.worktree, "T001")
            self.change_state(committed.directory, "finished")
        with self.reserve("T002") as (loose, _):
            (loose.worktree / "new.txt").write_text("x\n")
        self.assertTrue(committed.worktree.is_dir() and loose.worktree.is_dir())
        self.assertEqual(executions.sweep(self.common), [])
        self.assertEqual(executions.holder(self.common, "T001", None), "T001-1")
        self.git("merge", "-q", "--no-edit", committed.branch)
        self.assertEqual(executions.sweep(self.common), [committed.worktree])
        self.assertIsNone(executions.holder(self.common, "T001", None))
        self.assertEqual(self.git("branch", "--list", "flexus/*", "--format=%(refname:short)"), loose.branch)

    def test_resumable_execution_keeps_its_worktree_and_task_until_it_is_cancelled(self):
        with self.reserve() as (record, _):
            self.open_task(record.directory, record.id, "T001")
            self.change_state(record.directory, "waiting_quota")
        self.assertTrue(record.worktree.is_dir())
        with self.assertRaisesRegex(RuntimeError, "T001-1"):
            with self.reserve():
                self.fail("a tarefa está presa")
        for own in (executions.PRINCIPAL, None):
            with self.assertRaisesRegex(RuntimeError, "T001-1"):
                executions.Claims(self.common, own).require_free(["T001"])
        with self.assertRaisesRegex(RuntimeError, "T001-1"):
            self.open_task(self.common, executions.PRINCIPAL, "T001")
        self.change_state(record.directory, "cancelled")
        self.assertEqual(executions.sweep(self.common), [record.worktree])
        # The principal checkout counts the attempt of the cancelled execution.
        self.assertEqual(self.open_task(self.common, executions.PRINCIPAL, "T001")["task"]["attempt"], 2)

    def test_task_open_or_queued_on_the_principal_checkout_is_refused(self):
        self.open_task(self.common, executions.PRINCIPAL, "T001", ["T002"])
        for task in ("T001", "T002"):
            with self.assertRaisesRegex(RuntimeError, "execução principal"):
                with self.reserve(task):
                    self.fail("a tarefa está presa")
        self.assertFalse((self.common / executions.DIRECTORY).exists())
        self.change_state(self.common, "cancelled")
        with self.reserve() as (record, _):
            self.assertEqual(record.id, "T001-2")

    def test_choice_needs_the_identifier_only_with_more_than_one_open_execution(self):
        self.assertEqual(executions.choose(self.common, None), executions.PRINCIPAL)
        with self.reserve() as (record, _):
            self.assertEqual(executions.choose(self.common, None), "T001-1")
            self.open_task(self.common, executions.PRINCIPAL, "T002")
            with self.assertRaisesRegex(RuntimeError, "principal, T001-1"):
                executions.choose(self.common, None)
            self.assertEqual(executions.choose(self.common, "T001-1"), "T001-1")
            with self.assertRaisesRegex(RuntimeError, "desconhecida"):
                executions.choose(self.common, "T009-1")
            self.assertEqual(executions.home(self.common, record.worktree), record.directory)

    def test_a_running_execution_is_not_swept_and_a_dead_one_is(self):
        with self.reserve() as (record, _):
            # The reservation holds the lock, as a controller does.
            self.assertEqual(executions.sweep(self.common), [])
            self.assertTrue(record.worktree.is_dir())
        with self.reserve() as (dead, _):
            executions._write(executions.Record(**{**vars(record), "closed": True}))
            # What a controller killed before the first state leaves behind, seen by another process.
            code = ("import os, sys\nfrom pathlib import Path\nfrom runner import executions\n"
                    "with executions.reserve(Path(sys.argv[1]), Path(sys.argv[2]), 'T002'):\n    os._exit(0)\n")
            subprocess.run([sys.executable, "-c", code, str(self.common), str(self.root)], cwd=ROOT, check=True,
                           capture_output=True)
            orphan = executions.find(self.common, "T002-1")
            self.assertEqual(executions.sweep(self.common), [orphan.worktree])
            self.assertFalse(orphan.worktree.exists())
            self.assertTrue(dead.worktree.is_dir())

    def test_only_one_of_two_concurrent_reservations_of_a_task_wins(self):
        code = ("import sys, time\nfrom pathlib import Path\nfrom runner import executions\n"
                "common, root = Path(sys.argv[1]), Path(sys.argv[2])\n"
                "while not (root.parent / 'go').exists():\n    time.sleep(0.01)\n"
                "try:\n    with executions.reserve(common, root, 'T001'):\n"
                "        print('won', flush=True)\n        sys.stdin.read()\n"
                "except RuntimeError as error:\n    print(error, flush=True)\n")
        processes = [subprocess.Popen([sys.executable, "-c", code, str(self.common), str(self.root)], cwd=ROOT,
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) for _ in range(2)]
        (self.root.parent / "go").touch()
        lines = []
        for process in processes:
            line = process.stdout.readline()
            while line.startswith("Execução T001-1:"):
                line = process.stdout.readline()
            lines.append(line)
        for process in processes:
            process.communicate("", timeout=20)
        self.assertEqual(sorted("won" in line for line in lines), [False, True], lines)
        self.assertIn("já está na execução T001-1", "".join(lines))


if __name__ == "__main__":
    unittest.main()
