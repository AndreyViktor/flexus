"""Check the printed launchd and cron jobs and the environment check, with simulated tools and temporary keys."""
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from providers import HARNESSES
from runner.machine import linux, scheduler

ROOT = Path("/tmp/meu projeto/it's 100% R&D")
DECLARED = {"PATH": "/opt/git bin:/usr/bin", "HOME": "/Users/x"}
TICK = ["/venv/bin/python", "/tmp/meu projeto/run time/entry.py", "tick", "--project-dir", str(ROOT)]
SCRIPT = (
    """d='/tmp/meu projeto/it'"'"'s 100% R&D/.git/flexus-runs'; l="$d/tick.log"; """
    """[ ! -L "$d" ] && { [ -d "$d" ] || mkdir -m 700 "$d"; } && chmod 700 "$d" && """
    """[ ! -L "$l" ] && { [ -f "$l" ] || [ ! -e "$l" ]; } && (umask 077; : >>"$l") && chmod 600 "$l" && """
    """exec /venv/bin/python '/tmp/meu projeto/run time/entry.py' tick --project-dir """
    """'/tmp/meu projeto/it'"'"'s 100% R&D' >>"$l" 2>&1""")


class DefinitionTests(unittest.TestCase):
    def setUp(self):
        self.script = scheduler.script(TICK, ROOT / ".git")

    def test_launchd_definition_is_exact(self):
        text = scheduler.launchd(ROOT, DECLARED, self.script)
        self.assertEqual(plistlib.loads(text.encode()), {
            "Label": scheduler.label(ROOT), "ProgramArguments": ["/bin/sh", "-c", SCRIPT],
            "EnvironmentVariables": DECLARED, "WorkingDirectory": str(ROOT),
            "StartCalendarInterval": [{"Minute": 0}, {"Minute": 15}, {"Minute": 30}, {"Minute": 45}]})
        if shutil.which("plutil"):
            subprocess.run(["plutil", "-lint", "-"], input=text.encode(), check=True, capture_output=True)

    def test_label_tells_projects_with_the_same_name_apart(self):
        self.assertRegex(scheduler.label(ROOT), r"^flexus\.tick\.it-s-100-R-D\.[0-9a-f]{8}$")
        self.assertNotEqual(scheduler.label(Path("/a/app")), scheduler.label(Path("/b/app")))

    def test_cron_line_is_exact(self):
        expected = ("export PATH='/opt/git bin:/usr/bin' HOME=/Users/x; "
                    """cd '/tmp/meu projeto/it'"'"'s 100% R&D' && { """ + SCRIPT + "; }")
        self.assertEqual(scheduler.cron(ROOT, DECLARED, self.script), "*/15 * * * * " + expected.replace("%", "\\%"))

    def test_cron_refuses_what_it_would_cut_or_misread(self):
        def command(size):
            return len(scheduler.cron(Path("/p"), DECLARED, "x" * size)) - len("*/15 * * * * ")

        fits = scheduler.CRON_COMMAND - command(0)
        self.assertEqual(command(fits), scheduler.CRON_COMMAND)
        for name, root, size in (("limite", "/p", fits + 1), ("barra", "/p\\q", 1), ("linha", "/p\nq", 1)):
            with self.subTest(name), self.assertRaisesRegex(RuntimeError, "Use launchd"):
                scheduler.cron(Path(root), DECLARED, "x" * size)


class InstalledTests(unittest.TestCase):
    """The queries of the schedulers, answered by simulated tools."""
    development = Path("/tmp/meu projeto/100% flexus")
    entry = Path("/tmp/meu projeto/100% flexus-runtime/scripts/flexus-worktree.py")
    NONE = "echo 'crontab: no crontab for x' >&2; exit 1"

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="flexus-jobs-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        patcher = patch.dict(os.environ, {"PATH": str(self.root)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def tools(self, launchctl=None, crontab=None):
        for name, body in (("launchctl", launchctl), ("crontab", crontab)):
            path = self.root / name
            path.unlink(missing_ok=True)
            if body is not None:
                path.write_text(f"#!/bin/sh\n{body}\n")
                path.chmod(0o700)

    def found(self):
        return scheduler.installed(self.development, self.entry)

    def listing(self, line):
        (self.root / "lines").write_text(line + "\n")
        return f"exec /bin/cat '{self.root / 'lines'}'"

    def job(self, *options):
        command = scheduler.script(["/venv/python", str(self.entry), "tick", *options], self.development / ".git")
        return scheduler.cron(self.development, DECLARED, command)

    def test_launchd_job_is_found_by_the_label_of_the_development(self):
        label = scheduler.label(self.development)
        self.tools(launchctl=f'[ "$1 $2" = "print gui/{os.getuid()}/{label}" ] || exit 113', crontab=self.NONE)
        self.assertEqual(self.found(), scheduler.PRESENT)
        self.tools(launchctl="exit 113", crontab=self.NONE)
        self.assertEqual(self.found(), scheduler.ABSENT)
        self.tools()
        self.assertEqual(self.found(), scheduler.ABSENT)

    def test_only_an_active_cron_line_of_every_project_counts(self):
        for name, line, expected in (("tick de todos", self.job(), scheduler.PRESENT),
                                     ("comentada", "# " + self.job(), scheduler.ABSENT),
                                     ("de um consumidor", self.job("--project-dir", "/outro"), scheduler.ABSENT),
                                     ("outra", "* * * * * true", scheduler.ABSENT)):
            with self.subTest(name):
                self.tools(launchctl="exit 113", crontab=self.listing(line))
                self.assertEqual(self.found(), expected)

    def test_a_cron_line_with_the_path_of_the_previous_layout_counts(self):
        self.tools(launchctl="exit 113", crontab=self.listing(self.job()))
        moved = Path("/home/x/.flexus/runtime/scripts/flexus-worktree.py")
        self.assertEqual(scheduler.installed(self.development, moved), scheduler.PRESENT)

    def test_a_query_without_answer_is_not_taken_as_absence(self):
        for name, tools in (("launchctl", ("exit 5", self.NONE)),
                            ("crontab", ("exit 113", "echo 'not allowed' >&2; exit 1")),
                            ("não inicia", ("exit 113", None))):
            with self.subTest(name):
                self.tools(*tools)
                if name == "não inicia":
                    (self.root / "crontab").write_text("#!/ausente\n")
                    (self.root / "crontab").chmod(0o700)
                self.assertEqual(self.found(), scheduler.UNKNOWN)
                lines = scheduler.advice(self.development, self.entry, "codex")
                self.assertEqual(len(lines), 1)
                self.assertIn("não foi possível verificar", lines[0])
        self.tools("exec /bin/sleep 30", self.NONE)
        with patch.object(scheduler, "QUERY_TIMEOUT", 1):
            self.assertEqual(self.found(), scheduler.UNKNOWN)
        # One recognized job prevails over the failure of the other query.
        self.tools("exit 5", self.listing(self.job()))
        self.assertEqual(self.found(), scheduler.PRESENT)

    def test_advice_prints_the_installation_of_the_scheduler_of_the_machine(self):
        self.tools("exit 113", self.NONE)
        text = "\n".join(scheduler.advice(self.development, self.entry, "codex"))
        self.assertIn("schedule launchd --harness codex > ~/Library/LaunchAgents/", text)
        self.assertIn("launchctl bootstrap", text)
        self.tools(crontab=self.NONE)
        text = "\n".join(scheduler.advice(self.development, self.entry, None))
        self.assertIn("schedule cron --harness NOME", text)
        self.assertNotIn("launchctl", text)

    def linux(self, running):
        """Simulate Linux, with cron among the processes or not."""
        proc = self.root / f"proc {running}"
        (proc / "1").mkdir(parents=True, exist_ok=True)
        (proc / "1/comm").write_text("cron\n" if running else "init\n")
        for patcher in (patch.object(scheduler.sys, "platform", "linux"), patch.object(linux, "PROC", proc)):
            patcher.start()
            self.addCleanup(patcher.stop)
        return "\n".join(scheduler.advice(self.development, self.entry, "codex"))

    def test_linux_line_with_cron_running_says_nothing(self):
        self.tools(crontab=self.listing(self.job()))
        self.assertEqual(self.linux(running=True), "")

    def test_linux_line_with_cron_stopped_warns(self):
        self.tools(crontab=self.listing(self.job()))
        text = self.linux(running=False)
        self.assertIn("retomada automática está desligada", text)
        self.assertIn("sudo service cron start", text)
        self.assertNotIn("schedule cron", text)

    def test_linux_without_the_line_prints_its_installation(self):
        self.tools(crontab=self.NONE)
        text = self.linux(running=True)
        self.assertIn("schedule cron --harness codex", text)
        self.assertNotIn("sudo", text)

    def test_linux_without_crontab_starts_by_installing_cron(self):
        self.tools()
        text = self.linux(running=False)
        self.assertIn("retomada automática está desligada", text)
        self.assertLess(text.index("apt-get install cron"), text.index("schedule cron"))


class EnvironmentTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="flexus-scheduler-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.project = self.root / "projeto"
        self.project.mkdir()
        self.home = self.root / "home"
        self.home.mkdir()
        self.bin = {}
        real = shutil.which("git")
        self.tool("git", f'exec "{real}" "$@"')
        self.tool("node", "echo v26.0.0")
        # The help must carry the capabilities, and the arguments and variables received are recorded.
        self.tool("claude", f"""echo "$*" >> '{self.root}/calls'; env > '{self.root}/received'
echo '{" ".join(HARNESSES["claude-code"].capabilities)}'""")
        # check() replaces the environment of its process. The patch restores it.
        path = os.pathsep.join((str(self.root / "sem nada"), *map(str, self.bin.values()), "/usr/bin", "/bin"))
        values = {"PATH": path, "HOME": str(self.home), "SO_NO_TERMINAL": "1"}
        patcher = patch.dict(os.environ, values, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        # Only the simulated tools exist, so an absent one is not found in the system.
        patcher = patch.object(scheduler, "SYSTEM_PATH", (str(self.system()),))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.git("init", "-q", "-b", "main")
        for name, value in (("user.name", "Teste"), ("user.email", "teste@example.invalid"),
                            ("commit.gpgsign", "false"), ("gpg.format", "ssh")):
            self.git("config", name, value)
        self.git("commit", "-q", "--allow-empty", "-m", "base")

    def tool(self, name, body):
        directory = self.root / f"bin {name}"
        directory.mkdir(exist_ok=True)
        self.bin[name] = directory
        (directory / name).write_text(f"#!/bin/sh\n{body}\n")
        (directory / name).chmod(0o700)

    def system(self):
        directory = self.root / "system"
        directory.mkdir()
        for name in ("sh", "env", "ssh-keygen", "sleep"):
            (directory / name).symlink_to(shutil.which(name))
        return directory

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.project, check=True, capture_output=True, text=True).stdout

    def check(self):
        with patch.dict(os.environ):
            # Without the system directories, as in the simulated definition.
            os.environ["PATH"] = os.pathsep.join(map(str, self.bin.values()))
            declared = scheduler.environment(["claude"])
            found = scheduler.check(declared, [HARNESSES["claude-code"]], self.project, self.project / ".git")
        return {item: (status, detail) for status, item, detail in found}

    def statuses(self):
        return {item: status for item, (status, _) in self.check().items()}

    def test_declared_path_has_only_the_directories_in_use(self):
        os.environ["PATH"] = os.pathsep.join(("/nada", str(self.bin["node"]), str(self.bin["claude"]),
                                              str(self.bin["git"]), str(self.bin["git"])))
        self.assertEqual(scheduler.environment(["claude"]), {"HOME": str(self.home), "PATH": os.pathsep.join(
            map(str, (self.bin["node"], self.bin["claude"], self.bin["git"], self.root / "system")))})

    def test_all_present_asks_the_harness_only_for_help(self):
        found = self.check()
        self.assertEqual({status for status, _ in found.values()}, {scheduler.OK}, found)
        self.assertIn("v26.0.0", found["Node"][1])
        self.assertIn("desligado", found["Assinatura"][1])
        self.assertEqual((self.root / "calls").read_text(), "--help\n")
        self.assertNotIn("SO_NO_TERMINAL", (self.root / "received").read_text())

    def test_each_absent_tool_is_the_only_one_reported(self):
        for name, item, status in (("claude", "Claude Code", scheduler.FAILURE), ("node", "Node", scheduler.WARNING)):
            with self.subTest(name):
                directory = self.bin.pop(name)
                self.assertEqual({key: value for key, value in self.statuses().items() if value != scheduler.OK},
                                 {item: status})
                self.bin[name] = directory
        del self.bin["git"]
        self.assertEqual({key: value for key, value in self.statuses().items() if value != scheduler.OK},
                         {"Git": scheduler.FAILURE, "Assinatura": scheduler.WARNING})

    def test_linux_items_appear_only_on_linux(self):
        self.assertNotIn("Cron", self.statuses())
        # In a system directory, which the declared PATH always has.
        for name in ("bwrap", "socat", "crontab"):
            (self.root / "system" / name).symlink_to(shutil.which("true"))
        proc = self.root / "proc"
        (proc / "7").mkdir(parents=True)
        (proc / "7/comm").write_text("crond\n")
        with patch.object(scheduler.sys, "platform", "linux"), patch.object(linux, "PROC", proc):
            found = self.statuses()
            self.assertEqual({found[item] for item in ("Projeto", "bubblewrap", "socat", "Cron")}, {scheduler.OK})
            (proc / "7/comm").write_text("init\n")
            self.assertEqual(self.statuses()["Cron"], scheduler.WARNING)
            del self.bin["git"]
            status, detail = self.check()["Git"]
        self.assertEqual(status, scheduler.FAILURE)
        self.assertIn("apt-get install git", detail)

    def test_generation_refuses_an_absent_tool(self):
        declared = {"PATH": str(self.bin["git"])}
        scheduler.require_tools(declared, [])
        with self.assertRaisesRegex(RuntimeError, "no PATH: claude"):
            scheduler.require_tools(declared, ["claude"])

    def test_harness_that_needs_the_absent_node_fails(self):
        (self.bin["claude"] / "claude").write_text("#!/usr/bin/env node\n")
        del self.bin["node"]
        found = self.statuses()
        self.assertEqual((found["Node"], found["Claude Code"]), (scheduler.WARNING, scheduler.FAILURE))

    def test_python_without_the_dependencies_fails(self):
        self.assertEqual(scheduler.check_python()[0], scheduler.OK)
        self.tool("python", "exit 1")
        with patch.object(scheduler.sys, "executable", str(self.bin["python"] / "python")):
            self.assertEqual(scheduler.check_python()[0], scheduler.FAILURE)

    def key(self, passphrase=""):
        path = self.root / "chave"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", passphrase, "-f", str(path)], check=True,
                       stdin=subprocess.DEVNULL)
        self.git("config", "commit.gpgsign", "true")
        self.git("config", "user.signingkey", str(path))
        return path

    def repository(self):
        return {path.relative_to(self.project): path.read_bytes()
                for path in self.project.rglob("*") if path.is_file()}

    def test_key_without_passphrase_signs_and_writes_nothing(self):
        self.key()
        before = self.repository()
        status, detail = self.check()["Assinatura"]
        self.assertEqual((status, self.repository()), (scheduler.OK, before), detail)

    def test_key_with_passphrase_fails(self):
        self.key("senha-de-teste")
        before = self.repository()
        self.assertEqual((self.statuses()["Assinatura"], self.repository()), (scheduler.FAILURE, before))

    def test_key_available_only_in_the_agent_is_reported(self):
        # The program stands for ssh-keygen with an agent, because a real one would need a socket.
        self.tool("assina", '[ -n "$SSH_AUTH_SOCK" ] || exit 1\nfor last; do :; done\n'
                  'echo "-----BEGIN SSH SIGNATURE-----" > "$last.sig"')
        self.key()
        self.git("config", "gpg.ssh.program", str(self.bin.pop("assina") / "assina"))
        self.assertEqual(self.statuses()["Assinatura"], scheduler.FAILURE)
        os.environ["SSH_AUTH_SOCK"] = "/simulado"
        status, detail = self.check()["Assinatura"]
        self.assertEqual(status, scheduler.WARNING, detail)
        self.assertIn("O cron não tem acesso", detail)

    def test_signing_program_that_waits_is_ended(self):
        self.tool("espera", "sleep 60")
        self.key()
        self.git("config", "gpg.ssh.program", str(self.bin.pop("espera") / "espera"))
        started = time.monotonic()
        with patch.object(scheduler, "SIGN_TIMEOUT", 1):
            status, detail = self.check()["Assinatura"]
        self.assertEqual(status, scheduler.FAILURE)
        self.assertIn("sem resposta", detail)
        self.assertLess(time.monotonic() - started, 30)


if __name__ == "__main__":
    unittest.main()
