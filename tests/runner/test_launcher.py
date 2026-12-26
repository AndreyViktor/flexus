"""O comando flexus nomeia o projeto da pasta atual."""
import os
from pathlib import Path
import sys
import unittest
from unittest import mock

from test_runtime_files import ROOT, RepositoryCase, git

sys.path.append(str(ROOT / "launcher"))
import flexus_launcher  # noqa: E402


class ArgumentTests(RepositoryCase):
    def setUp(self):
        super().setUp()
        self.declared_layout()
        self.folder = self.root.parent / f"{self.root.name}-data"
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.root / "runner")

    def arguments(self, *given):
        return flexus_launcher.arguments(self.folder, list(given))

    def test_project_of_the_current_folder_is_named_once(self):
        for command in ("run", "status", "pause", "cancel", "schedule"):
            self.assertEqual(self.arguments(command), [command, "--project-dir", str(self.root)])
        for given in (("run", "--project-dir", "/x"), ("run", "--project-dir=/x"), ("run", "--help"), ("tick",),
                      ("limits",), ("--version",), ()):
            with self.subTest(given=given):
                self.assertEqual(self.arguments(*given), list(given))

    def test_checkout_of_the_installation_does_not_take_the_option(self):
        git(self.root, "worktree", "add", "-q", "--detach", str(self.folder / "runtime"))
        self.addCleanup(git, self.root, "worktree", "remove", "--force", str(self.folder / "runtime"))
        self.assertEqual(self.arguments("run"), ["run"])

    def test_outside_a_repository_only_queries_go_on(self):
        with mock.patch.object(flexus_launcher, "_git", return_value=None):
            for command in ("run", "pause", "cancel", "schedule"):
                with self.subTest(command=command), self.assertRaisesRegex(RuntimeError, "--project-dir"):
                    self.arguments(command)
            self.assertEqual(self.arguments("status"), ["status"])

    def test_outside_a_repository_the_command_fails_without_running(self):
        os.chdir(Path(self.root.anchor))
        with mock.patch.object(flexus_launcher, "install", return_value=0), mock.patch.object(os, "execv") as execv, \
                mock.patch.object(sys, "argv", ["flexus", "run"]), mock.patch.object(sys, "stderr"):
            self.assertEqual(flexus_launcher.main(), 1)
        execv.assert_not_called()


if __name__ == "__main__":
    unittest.main()
