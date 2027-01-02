"""O comando flexus nomeia o projeto da pasta atual."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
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
        for command in ("run", "status", "pause", "cancel", "schedule", "panel", "runbook"):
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
            for command in ("run", "pause", "cancel", "schedule", "runbook"):
                with self.subTest(command=command), self.assertRaisesRegex(RuntimeError, "--project-dir"):
                    self.arguments(command)
            for command in ("status", "panel"):
                self.assertEqual(self.arguments(command), [command])

    def test_outside_a_repository_the_command_fails_without_running(self):
        os.chdir(Path(self.root.anchor))
        with mock.patch.object(flexus_launcher, "install", return_value=0), mock.patch.object(os, "execv") as execv, \
                mock.patch.object(sys, "argv", ["flexus", "run"]), mock.patch.object(sys, "stderr"):
            self.assertEqual(flexus_launcher.main(), 1)
        execv.assert_not_called()


class InstallTests(RepositoryCase):
    """What the package refuses to touch, and the installation that only promote updates."""

    def setUp(self):
        super().setUp()
        bundle = self.root / "bundle"
        bundle.mkdir()
        (bundle / "release.json").write_text('{"commit": "%s", "version": "0.12.0"}' % ("a" * 40))
        patched = mock.patch.object(flexus_launcher, "BUNDLE", bundle)
        patched.start()
        self.addCleanup(patched.stop)
        self.folder = self.root / "data"
        self.folder.mkdir()

    def test_folder_of_another_origin_is_refused_without_writing(self):
        (self.folder / "other").write_text("x\n")
        with self.assertRaisesRegex(RuntimeError, "não pertence"):
            flexus_launcher.install(self.folder)
        self.assertEqual([path.name for path in self.folder.iterdir()], ["other"])

    def test_installation_of_a_development_checkout_is_left_to_promote(self):
        self.declared_layout()
        git(self.root, "worktree", "add", "-q", "--detach", str(self.folder / "runtime"))
        self.assertEqual(flexus_launcher.install(self.folder), 0)
        self.assertEqual([path.name for path in self.folder.iterdir()], ["runtime"])

    def test_command_without_git_says_so(self):
        # Without Git the environment check cannot run, so the command itself says what is missing.
        with mock.patch.dict(os.environ, {"PATH": str(self.folder), "HOME": str(self.root)}), \
                mock.patch.object(sys, "argv", ["flexus", "status"]), mock.patch.object(sys, "stderr") as stderr:
            self.assertEqual(flexus_launcher.main(), 1)
        self.assertIn("Git não foi encontrado", "".join(call.args[0] for call in stderr.write.call_args_list))


# Sem fcntl, como no Windows nativo. Cada ponto de entrada roda como __main__ num processo próprio.
NO_FCNTL = "import runpy, sys; sys.modules['fcntl'] = None; sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name='__main__')"


class NativeWindowsTests(unittest.TestCase):
    """Fora do WSL2, o comando diz o caminho a seguir, sem erro de importação e sem gravar na pasta de dados."""

    def test_native_windows_is_told_the_way_out(self):
        for entry in ("launcher/flexus_launcher.py", "scripts/flexus-worktree.py"):
            with self.subTest(entry=entry), tempfile.TemporaryDirectory() as home:
                result = subprocess.run([sys.executable, "-c", NO_FCNTL, str(ROOT / entry), "status"],
                                        env={**os.environ, "HOME": home}, capture_output=True, text=True)
                self.assertEqual(result.returncode, 1)
                self.assertNotIn("Traceback", result.stderr)
                self.assertIn("WSL2", result.stderr)
                self.assertIn("INSTALLATION.md", result.stderr)
                # The macOS Python shim creates ~/Library in any HOME, so only the data folder is checked.
                self.assertFalse((Path(home) / ".flexus").exists())


if __name__ == "__main__":
    unittest.main()
