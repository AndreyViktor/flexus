"""O diagnóstico de Linux e do WSL, um caso por falta. A plataforma é toda simulada."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from providers import HARNESSES
from runner.machine import linux
from runner.machine.scheduler import FAILURE, OK, WARNING

WSL1, WSL2, PLAIN = "4.4.0-19041-Microsoft", "5.15.153.1-microsoft-standard-WSL2", "6.8.0-45-generic"
PROJECT = Path("/home/x/projetos/app")


class FindingTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="flexus-linux-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.proc = self.root / "proc"
        self.bin = self.root / "bin"
        for directory in (self.proc / "sys/kernel", self.proc / "7", self.bin):
            directory.mkdir(parents=True)
        for name in ("claude", "codex", "bwrap", "socat", "crontab"):
            self.tool(name)
        (self.proc / "7/comm").write_text("cron\n")
        # A process that ended during the reading has no comm.
        (self.proc / "8").mkdir()
        patcher = patch.dict(os.environ, {"PATH": str(self.bin)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def tool(self, name):
        (self.bin / name).write_text("#!/bin/sh\n")
        (self.bin / name).chmod(0o700)

    def found(self, release=WSL2, root=PROJECT, harnesses=("claude-code",)):
        (self.proc / "sys/kernel/osrelease").write_text(release + "\n")
        return linux.findings([HARNESSES[name] for name in harnesses], root, self.proc)

    def missing(self, **options):
        return {item: status for status, item, _ in self.found(**options) if status != OK}

    def test_complete_environment_has_no_failure(self):
        for release in (WSL2, PLAIN):
            with self.subTest(release):
                self.assertEqual(self.missing(release=release), {})

    def test_wsl1(self):
        self.assertEqual(self.missing(release=WSL1), {"WSL": FAILURE})

    def test_each_absent_sandbox_program_says_how_to_install_it(self):
        for program, package in (("bwrap", "bubblewrap"), ("socat", "socat")):
            with self.subTest(program):
                (self.bin / program).unlink()
                self.assertEqual(self.missing(), {package: FAILURE})
                self.assertTrue(any(f"apt-get install {package}" in detail for *_, detail in self.found()))
                self.tool(program)

    def test_harness_without_sandbox_programs_requires_none(self):
        (self.bin / "bwrap").unlink()
        (self.bin / "socat").unlink()
        self.assertEqual(self.missing(harnesses=("codex",)), {})

    def test_two_harnesses_report_each_program_once(self):
        items = [item for _, item, _ in self.found(harnesses=("claude-code", "claude-code", "codex"))]
        self.assertEqual((items.count("bubblewrap"), items.count("socat")), (1, 1))

    def test_project_on_a_drive_of_windows(self):
        self.assertEqual(self.missing(root=Path("/mnt/c/Users/x/app")), {"Projeto": FAILURE})
        for release, root in ((PLAIN, "/mnt/c/app"), (WSL2, "/mnt/cache/app")):
            with self.subTest(root=root, release=release):
                self.assertEqual(self.missing(release=release, root=Path(root)), {})

    def test_harness_of_windows_inherited_in_the_path(self):
        def which(name):
            return "/mnt/c/npm/claude" if name == "claude" else str(self.bin / name)

        with patch.object(linux.shutil, "which", which):
            self.assertEqual(self.missing(), {"Claude Code no WSL": FAILURE})
            self.assertEqual(self.missing(release=PLAIN), {})

    def test_cron_absent_or_stopped_is_a_warning(self):
        (self.proc / "7/comm").write_text("init\n")
        self.assertEqual(self.missing(), {"Cron": WARNING})
        (self.bin / "crontab").unlink()
        self.assertEqual(self.missing(), {"Cron": WARNING})
        self.assertIn("não está instalado", self.found()[-1][2])


if __name__ == "__main__":
    unittest.main()
