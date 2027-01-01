"""Guards of the installation that a move must keep: the lock of the versions, the lock of the project, the data folder
chosen during a command, and an installation written by the earlier layout, with its names written out in full."""
import fcntl
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from runner import home, installations, runtimes
from runner.install import data_folder
from runner.machine import locks

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "flexus-worktree.py"
_script = None


def load_script():
    """The script of the Worktrees command, loaded once as runtime_compat loads it."""
    global _script
    if _script is None:
        spec = importlib.util.spec_from_file_location("flexus_worktree_guards", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        _script = module
    return _script


def git(root, *args):
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True).stdout.strip()


def repository(path):
    path.mkdir(parents=True)
    git(path, "init", "-q", "-b", "main")
    for key, value in (("user.name", "x"), ("user.email", "x@example.invalid"), ("commit.gpgsign", "false")):
        git(path, "config", key, value)
    return path


def commit(root, text):
    """A version of the runtime: it has the files that home and installations look for."""
    (root / "runner").mkdir(exist_ok=True)
    (root / "runner/home.py").write_text("")
    (root / "runner/installations.py").write_text("")
    (root / "VERSION").write_text(text)
    git(root, "add", ".")
    git(root, "commit", "-qm", text)
    return git(root, "rev-parse", "HEAD")


class Worktrees:
    """What installations, runtimes and home ask of the Worktrees of the script."""

    def __init__(self, development, runtime, common):
        self.development, self.runtime, self.common = development, runtime, common

    def active(self):
        return git(self.runtime, "rev-parse", "HEAD")

    def require_active(self, expected):
        if self.active() != expected:
            raise RuntimeError("O commit do runtime mudou durante a operação.")


class VersionsProbe:
    """Replaces git in one module. Each worktree command tries the versions lock from another open file."""

    def __init__(self, common, real):
        self.lock, self.real, self.seen = common / "flexus-versions.lock", real, []

    def __call__(self, root, *args):
        if args[:1] == ("worktree",) and args[1] in ("add", "remove", "move"):
            with open(self.lock, "a") as other:
                try:
                    fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    self.seen.append((args[1], True))
                else:
                    self.seen.append((args[1], False))
        return self.real(root, *args)


class InstallationGuardTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="flexus-guards-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.development = repository(self.root / "flexus dev")
        self.common = self.development / ".git"
        self.active = commit(self.development, "1\n")
        self.other = commit(self.development, "2\n")
        self.runtime = data_folder.previous(self.development)
        git(self.development, "worktree", "add", "-q", "--detach", str(self.runtime), self.active)
        self.worktrees = Worktrees(self.development, self.runtime, self.common)

    def probe(self, module):
        probe = VersionsProbe(self.common, module.git)
        patcher = mock.patch.object(module, "git", probe)
        patcher.start()
        self.addCleanup(patcher.stop)
        return probe

    def hold(self, name):
        """Another open file that holds the lock, as a running command does."""
        handle = open(self.common / name, "a")
        self.addCleanup(handle.close)
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return handle

    def test_install_holds_the_versions_lock_while_it_adds_the_worktree(self):
        probe = self.probe(runtimes)
        path = runtimes.install(self.worktrees, self.other)
        self.assertEqual(probe.seen, [("add", True)])
        self.assertEqual(git(path, "rev-parse", "HEAD"), self.other)

    def test_remove_holds_the_versions_lock_while_it_removes_the_worktree(self):
        runtimes.install(self.worktrees, self.other)
        probe = self.probe(installations)
        installations.remove(self.worktrees, self.other, confirm_unknown=True)
        self.assertEqual(probe.seen, [("remove", True)])

    def test_migrate_holds_the_versions_lock_while_it_moves_the_worktrees(self):
        runtimes.install(self.worktrees, self.other)
        probe = self.probe(home)
        folder = self.root / "dados"
        with mock.patch("builtins.print"):
            home.migrate(self.worktrees, folder, True)
        self.assertTrue(probe.seen)
        self.assertTrue(all(held for _, held in probe.seen), probe.seen)

    def test_install_refuses_when_the_data_folder_changed_during_the_command(self):
        data_folder.save(self.common, data_folder.Record(self.root / "dados", True, True))
        with self.assertRaisesRegex(RuntimeError, "A pasta de dados mudou durante o comando"):
            runtimes.install(self.worktrees, self.other)
        self.assertFalse(data_folder.previous(self.development).with_name(
            f"{self.runtime.name}-{self.other[:12]}").exists())


class EarlierInstallationTests(unittest.TestCase):
    """An installation written by the earlier layout, spelled out here: the names do not come from the code."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="flexus-earlier-")
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        self.development = repository(root / "flexus dev")
        self.common = self.development / ".git"
        self.active = commit(self.development, "1\n")
        self.other = commit(self.development, "2\n")
        self.folder = root / "dados"
        self.folder.mkdir()
        self.runtime = self.folder / "runtime"
        git(self.development, "worktree", "add", "-q", "--detach", str(self.runtime), self.active)
        git(self.development, "worktree", "add", "-q", "--detach", str(self.folder / f"runtime-{self.other[:12]}"),
            self.other)
        (self.common / "flexus-home.json").write_text(json.dumps(
            {"version": "0.1.0", "home": str(self.folder), "complete": True, "migrated": True}))
        self.worktrees = Worktrees(self.development, self.runtime, self.common)

    def test_the_command_finds_the_installation_and_reuses_the_worktree(self):
        probe = VersionsProbe(self.common, runtimes.git)
        with mock.patch.object(runtimes, "git", probe):
            path = runtimes.install(self.worktrees, self.other)
        self.assertEqual(path, self.folder / f"runtime-{self.other[:12]}")
        self.assertEqual(probe.seen, [])
        self.assertEqual(data_folder.stable(self.development, self.common), self.runtime)

    def test_the_lock_of_the_project_written_by_the_earlier_version_still_refuses_the_command(self):
        script = load_script()
        handle = open(self.common / "flexus-runtime.lock", "a")
        self.addCleanup(handle.close)
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        arguments = SimpleNamespace(command="promote", ref="x")
        with self.assertRaisesRegex(locks.Busy, "ocupado"):
            script.version_command(self.worktrees, self.development, arguments)
        handle.close()
        # Released, the same command takes the lock and goes on: it stops at the check of the source.
        with self.assertRaisesRegex(RuntimeError, "Use a CLI fixada"):
            script.version_command(self.worktrees, self.folder.parent, arguments)


if __name__ == "__main__":
    unittest.main()
