"""Data folder of the user: refused destinations and a migration interrupted at each step, with real Git worktrees."""
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from runner import home
from runner.install import data_folder
from runner.machine import limits
from runner.machine.locks import Busy


class Installed:
    """What the migration asks of Worktrees."""

    def __init__(self, development, runtime, common):
        self.development, self.runtime, self.common = development, runtime, common

    def active(self):
        return git(self.runtime, "rev-parse", "HEAD")


def git(root, *args):
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True).stdout.strip()


class HomeTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="flexus-home-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        patcher = patch("builtins.print")
        patcher.start()
        self.addCleanup(patcher.stop)

    def install(self, name):
        """An installation of the earlier layout, with one version of its own and a configured limit."""
        base = self.root / name
        development = base / "flexus dev"
        development.mkdir(parents=True)
        git(development, "init", "-q", "-b", "main")
        for key, value in (("user.name", "x"), ("user.email", "x@example.invalid"), ("commit.gpgsign", "false"),
                           ("maintenance.auto", "false")):
            git(development, "config", key, value)
        (development / "runner").mkdir()
        (development / "runner/home.py").write_text("")
        git(development, "add", ".")
        git(development, "commit", "-qm", "x")
        common = development / ".git"
        old = data_folder.previous(development)
        revision = git(development, "rev-parse", "HEAD")
        for path in (old, old.with_name(f"{old.name}-{revision[:12]}")):
            git(development, "worktree", "add", "-q", "--detach", str(path), revision)
        limits.configure(common, executions=3)
        return Installed(development, old, common), base / "dados"

    def migrated(self, installed, folder):
        """The final state, the same whatever the interruption."""
        development, common = installed.development, installed.common
        listed = {Path(line.split(" ", 1)[1]) for line in git(development, "worktree", "list", "--porcelain")
                  .splitlines() if line.startswith("worktree ")}
        revision = git(development, "rev-parse", "HEAD")
        self.assertEqual(listed, {development, folder / "runtime", folder / f"runtime-{revision[:12]}"})
        self.assertNotIn("prunable", git(development, "worktree", "list", "--porcelain"))
        for path in listed:
            self.assertEqual(git(path, "rev-parse", "HEAD"), revision)
        self.assertEqual(data_folder.previous(development).resolve(), folder / "runtime")
        self.assertEqual(limits.settings(common)["executions"], 3)
        for name in ("flexus-limits", "flexus-projects", "flexus-uses", "flexus-panel"):
            self.assertEqual((common / name).resolve(), folder / name)
            self.assertEqual(stat.S_IMODE((folder / name).stat().st_mode), 0o700)
        self.assertEqual(data_folder.record(common), data_folder.Record(folder, True, True))

    def test_migration_interrupted_after_any_step_concludes_when_repeated(self):
        installed, folder = self.install("contagem")
        total = len(home.steps(installed.development, installed.common, folder))
        for done in range(total + 1):
            with self.subTest(done=done):
                installed, folder = self.install(f"passo-{done}")
                for _, run in home.steps(installed.development, installed.common, folder)[:done]:
                    run()
                home.migrate(installed, folder, True)
                self.migrated(installed, folder)

    def test_migration_concludes_after_a_rename_without_link_or_without_git(self):
        installed, folder = self.install("renomeado")
        common, old = installed.common, installed.runtime
        data_folder.save(common, data_folder.Record(folder, False, True))
        folder.mkdir()
        os.rename(common / "flexus-limits", folder / "flexus-limits")
        revision = git(installed.development, "rev-parse", "HEAD")
        os.rename(old.with_name(f"{old.name}-{revision[:12]}"), folder / f"runtime-{revision[:12]}")
        os.rename(old, folder / "runtime")
        home.migrate(installed, folder, True)
        self.migrated(installed, folder)

    def test_migration_refuses_a_taken_slot_without_a_project_record(self):
        installed, folder = self.install("ocupado")
        slot, _ = limits.occupy(installed.common, limits.EXECUTIONS)
        try:
            with self.assertRaisesRegex(Busy, "execução ativa"):
                home.migrate(installed, folder, True)
        finally:
            os.close(slot)
        self.assertIsNone(data_folder.record(installed.common))
        self.assertFalse(folder.exists())

    def test_destination_is_refused_without_writing(self):
        installed, folder = self.install("recusas")
        development, common = installed.development, installed.common
        foreign = self.root / "alheia"
        foreign.mkdir()
        (foreign / "nota").write_text("x")
        link = self.root / "link"
        link.symlink_to(foreign)
        for wanted, message in ((link, "link"), (foreign, "não está vazia"), (development / "dados", "dentro do"),
                                (common / "dados", "dentro do"), (foreign / "nota", "diretório")):
            with self.subTest(wanted=wanted), self.assertRaisesRegex(RuntimeError, message):
                data_folder.destination(development, common, wanted)
        self.assertEqual(sorted(path.name for path in foreign.iterdir()), ["nota"])
        data_folder.save(common, data_folder.Record(folder, True, True))
        with self.assertRaisesRegex(RuntimeError, "já usa a pasta"):
            data_folder.destination(development, common, self.root / "outra")

    def test_an_unreadable_record_is_never_the_earlier_layout(self):
        installed, _ = self.install("ilegível")
        (installed.common / data_folder.RECORD).write_text("{")
        with self.assertRaisesRegex(RuntimeError, "ilegível"):
            data_folder.stable(installed.development, installed.common)

    def test_projects_with_the_same_name_have_their_own_worktrees(self):
        self.assertNotEqual(data_folder.task_prefix(self.root, Path("/a/app")), data_folder.task_prefix(self.root, Path("/b/app")))


if __name__ == "__main__":
    unittest.main()
