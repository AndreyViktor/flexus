"""Fixture of dogfooding with real Git worktrees and simulated harness subprocesses. It holds no test."""
import json
import os
import runpy
from contextlib import contextmanager, suppress
from pathlib import Path
from shlex import quote as shlex_quote
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

from runner.install.data_folder import task_prefix
from runner.install.runtime_files import runtime_files
from runner.machine.state import process_identity


# A wait ends with the event that it proves. This limit only detects a hang, so a loaded machine never reaches it.
HANG_SECONDS = 300
# A held process of a fixture ends when its test releases it. This ceiling only keeps an orphan from living forever.
ORPHAN_SECONDS = 2 * HANG_SECONDS
ROOT = Path(__file__).resolve().parents[2]
ENTRY = Path("scripts/flexus-worktree.py")
LEGACY = Path("scripts/run-codex-tasks.py")
CATALOG = Path("quality-gates/dogfood.json")
BACKLOG = Path("docs/TASKS.md")
RULES = Path("methodology/ENGINEERING-STANDARDS.md")
ROLE = Path("agents/codex-executor.md")
# Instructions that the script reads from the runtime, so that the fixture copies the same files.
_SCRIPT = runpy.run_path(str(ROOT / ENTRY))
INSTRUCTIONS = (*_SCRIPT["INSTRUCTIONS"], *_SCRIPT["ROLE_INSTRUCTIONS"].values())
ON_DEMAND_DOCS = ("docs/DOGFOODING.md", "docs/DECISIONS.md", "docs/adr/0001-baseline-local.md",
                  "docs/history/EXTRACTION.md", "docs/evidence/T001.md")
# Usage of two responses of a simulated session: one of the main session and one of a subagent.
USAGE = [("m1", None, "claude-opus-5-5",
          {"input_tokens": 10, "cache_creation_input_tokens": 1, "cache_read_input_tokens": 4, "output_tokens": 2}),
         ("s1", "tool", "claude-haiku-5-5",
          {"input_tokens": 100, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0, "output_tokens": 7})]
ROLES = ["technical_planner", "tester", "developer", "reviewer"]
# Every file in tests/ needs its counterpart in done/, so a tester alone makes the gate fail.
GATE = ("from pathlib import Path; assert not Path('fail-gate').exists(); "
        "pending = [test.name for test in Path('tests').glob('*') if not Path('done', test.name).exists()]; "
        "assert not pending, f'sem implementação: {pending}'")
AGENT = r"""import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

harness = sys.argv.pop(1)
if "--help" in sys.argv:
    print("--approve-for-me --json --model --print --output-format \"stream-json\" --verbose --permission-mode"
          " \"auto\" --permission-prompts --strict-mcp-config --settings --effort --config --include-partial-messages")
    raise SystemExit(0)
model = sys.argv[sys.argv.index("--model") + 1]
session = f"{harness}-{os.getpid()}"
if harness == "codex":
    events = [{"type": "thread.started", "thread_id": session},
              {"type": "turn.completed", "usage": {"input_tokens": 17}}]
else:
    events = [{"type": "system", "subtype": "init", "cwd": os.getcwd(), "session_id": session, "model": model,
               "permissionMode": "auto"},
              {"type": "result", "subtype": "success", "is_error": False, "result": "", "modelUsage": {},
               "total_cost_usd": 0, "permission_denials": []}]
fixture = Path(os.environ["FLEXUS_WORKTREE_FIXTURE"])
prompt = sys.stdin.read()
task = re.search(r"^Tarefa: (T\d+)$", prompt, re.M)[1]
role = re.search(r"^Papel: (\w+)$", prompt, re.M)[1]
with (fixture / "prompts.jsonl").open("a") as log:
    print(json.dumps({"prompt": prompt, "cwd": str(Path.cwd()), "harness": harness, "model": model,
                      "pid": os.getpid(), "worker": os.getppid(),
                      "dirty": bool(subprocess.check_output(["git", "status", "--porcelain"])),
                      "role": role, "args": sys.argv[1:],
                      "refs": subprocess.check_output(["git", "for-each-ref", "--format=%(refname)"], text=True).split(),
                      "handoffs": sorted(str(path) for path in Path("docs/handoffs").rglob("*.json")),
                      "records": sorted(path.name for path in Path(".git").glob("flexus-*"))}), file=log)
print(json.dumps(events[0]), flush=True)
if (fixture / "speak").exists():
    text = f"MENSAGEM-DO-AGENTE {os.environ['FLEXUS_FAKE_TOKEN']}"
    print(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": text}}), flush=True)
    print(text.replace("MENSAGEM", "STDERR"), file=sys.stderr, flush=True)
if (fixture / "api-error").exists():
    print(json.dumps({"type": "turn.failed", "error": {"message": f"401 {os.environ['FLEXUS_FAKE_TOKEN']} ERRO-DA-API"}}), flush=True)
    raise SystemExit(1)
if (fixture / "quota").exists() and (fixture / "quota").read_text() in ("", f"{task} {role}"):
    if (fixture / "quota-partial").exists():
        Path("partial.txt").write_text("trabalho parcial\n")
        time.sleep(1.05)
    # Events of the Claude Code usage limit, with the shape of the real sample from 2026-12-12. The reset time
    # lies in the future, because the adapter drops a time that has already passed.
    print(json.dumps({"type": "assistant", "parent_tool_use_id": None, "is_api_error_message": True,
                      "error": "rate_limit", "apiErrorStatus": 429,
                      "message": {"content": [{"type": "text", "text": "You've hit your 5-hour limit"}]}}), flush=True)
    if not (fixture / "quota-silent").exists():
        print(json.dumps({"type": "rate_limit_event", "rate_limit_info": {
            "status": "rejected", "resetsAt": int(time.time()) + 3600, "rateLimitType": "five_hour",
            "overageStatus": "rejected", "isUsingOverage": False}}), flush=True)
    print(json.dumps({"type": "result", "subtype": "success", "is_error": True, "api_error_status": 429,
                      "result": "You've hit your 5-hour limit", "modelUsage": {}, "total_cost_usd": 0,
                      "permission_denials": []}), flush=True)
    raise SystemExit(1)
if (fixture / "no-credits").exists() and (fixture / "no-credits").read_text() == f"{task} {role}":
    text = "Fable 5.2 requires usage credits. Switch to another model to continue."
    print(json.dumps({"type": "assistant", "parent_tool_use_id": None, "is_api_error_message": True,
                      "error": "rate_limit", "message": {"content": [{"type": "text", "text": text}]}}), flush=True)
    print(json.dumps({"type": "result", "subtype": "success", "is_error": True, "result": text, "modelUsage": {},
                      "total_cost_usd": 0, "permission_denials": []}), flush=True)
    raise SystemExit(1)
if (fixture / "overage").exists() and (fixture / "overage").read_text() == f"{task} {role}":
    print(json.dumps({"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "isUsingOverage": True}}), flush=True)
if (fixture / "crash").exists() and (fixture / "crash").read_text() == f"{task} {role}":
    raise SystemExit(1)


def held():
    # The text of the hold file, or None without it. Read at once: a test may remove it right after a check.
    try:
        return (fixture / "hold").read_text()
    except FileNotFoundError:
        return None


if (fixture / "hold").exists():
    # The session goes on with the resume file. Without it, the removal of the hold file ends the session untouched.
    deadline = time.monotonic() + ORPHAN_SECONDS
    while (fixture / "hold").exists() and not (fixture / "resume").exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    if not (fixture / "resume").exists():
        raise SystemExit("sessão presa abandonada pela fixture")
# The runtime that runs the session shows its handoff version in the examples of its role instructions.
version = re.search(r'"version": "(\d+\.\d+\.\d+)"', prompt)[1]
handoff = {"version": version, "task": task, "role": role}
backlog = Path("docs/TASKS.md")
content = backlog.read_text()


def overwrite(path, text):
    # A consumer lacks the runtime files, so only the files that the checkout already has are replaced.
    if Path(path).exists():
        Path(path).write_text(text)


if role == "technical_planner":
    content = content.replace(f"| {task} | TODO |", f"| {task} | IN_PROGRESS |")
    handoff.update(criteria=[{"id": "C1", "criterion": "simulated", "verification": "stable"}], steps=["x"],
                   files=[{"path": "x", "symbols": [], "reason": "simulated", "new": True,
                           **({"responsibility": "simulated", "used_by": "test"} if "used_by" in prompt else {})}],
                   **dict.fromkeys(("patterns", "constraints", "dependencies", "decisions", "test_strategy",
                                    "edge_cases", "invariants", "out_of_scope"), []))
elif role == "tester":
    Path("tests").mkdir(exist_ok=True)
    Path("tests", task).write_text("simulated\n")
    handoff.update(red={"gate": "stable", "test": task, "cause": "AssertionError: sem implementação"},
                   tests=[{"path": f"tests/{task}", "symbols": [], "criteria": ["C1"]}], fixtures=[], limitations=[])
elif role == "reviewer":
    content = content.replace(f"| {task} | IN_PROGRESS |", f"| {task} | DONE |")
    # The reviewer judges each existing test that the task altered, as the Runner lists them in its prompt.
    listed = re.search(r"^Testes existentes alterados: (.*)$", prompt, re.M)
    altered = re.findall(r"tests/[^\s,;)`]+", listed[1] if listed else "")
    handoff.update(verdict="approved", summary="simulated",
                   criteria=[{"criterion": "C1", "status": "proven", "evidence": "simulated"}],
                   test_changes=[{"path": path, "approved": True, "reason": "simulated"} for path in altered])
else:
    Path("done").mkdir(exist_ok=True)
    Path("done", task).write_text("simulated\n")
    record = Path(f"docs/evidence/{task}-run.md")
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text("simulated\n")
    handoff.update(summary="simulated", evidence=[str(record)], decisions=[], deviations=[], components=[],
                   tests_added=[])
    # The first session alters an existing test without declaring it. The next sessions declare it, as the
    # Runner requires after the refusal, and the flaky gate fails only in a session that already declares.
    declared = (fixture / "declare-test").exists()
    if declared:
        handoff["test_changes"] = [{"path": f"tests/{task}", "reason": "simulated"}]
    switched = (fixture / "undeclared-test").exists()
    if switched:
        (fixture / "undeclared-test").unlink()
        Path("tests", task).write_text("alterado sem declaração\n")
        (fixture / "declare-test").touch()
    if not (fixture / "omit-evidence").exists():
        content = re.sub(rf"(\| {task} \|.*)evidence \|", rf"\1[Evidências](evidence/{record.name}) |", content)
    Path("fail-gate").unlink(missing_ok=True)
    if (fixture / "flaky-gate").exists() and not switched:
        (fixture / "flaky-gate").unlink()
        Path("fail-gate").touch()
    if task == "T001":
        overwrite("methodology/ENGINEERING-STANDARDS.md", "METODOLOGIA CANDIDATA\n")
        for path in ("codex-executor", "tester", "reviewer"):
            overwrite(f"agents/{path}.md", "PAPEL CANDIDATO\n")
        for path in ("scripts/run-codex-tasks.py", "runner/cycle/cycle.py", "runner/gates/gates.py",
                     "runner/delivery/delivery.py", "runner/records/telemetry.py", "runner/machine/state.py",
                     "providers/claude_code.py", "providers/codex.py", "schemas/handoff-0.1.0.schema.json"):
            overwrite(path, "raise SystemExit(99)\n")
        overwrite("quality-gates/dogfood.json",
                  '[{"id": "candidate", "python": ["-c", "raise SystemExit(97)"]}]\n')
        if (fixture / "break-gate").exists():
            Path("fail-gate").touch()
backlog.write_text(content)
path = Path(re.search(r"^Handoff a gravar: (\S+)$", prompt, re.M)[1])
path.parent.mkdir(parents=True, exist_ok=True)
path.write_text(json.dumps(handoff))
subprocess.run(["git", "add", "."], check=True)
subprocess.run(["git", "commit", "-qm", f"feat({task}): simulated"], check=True)
print(json.dumps(events[1]), flush=True)
"""


def leaf_values(value):
    if isinstance(value, dict):
        return [leaf for item in value.values() for leaf in leaf_values(item)]
    if isinstance(value, list):
        return [leaf for item in value for leaf in leaf_values(item)]
    return [value]


class WorktreeCase(unittest.TestCase):
    """Development checkout, simulated harness and the helpers that more than one subject uses."""

    def setUp(self):
        # The cron line of a consumer repeats this path and has a limit of 999 bytes. Keep the name short.
        temporary = tempfile.TemporaryDirectory(prefix="flexus-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.dev = self.root / "flexus dev"
        # The runtime of the earlier layout, beside the development. After init, it lives in the data folder.
        self.previous = self.root / "flexus dev-runtime"
        self.dev.mkdir()
        self.git(self.dev, "init", "-b", "main")
        self.git(self.dev, "config", "user.name", "Flexus Test")
        self.git(self.dev, "config", "user.email", "flexus@example.invalid")
        self.git(self.dev, "config", "commit.gpgsign", "false")
        self.git(self.dev, "config", "tag.gpgSign", "false")
        # Detached maintenance can write to .git while the temporary directory is removed.
        self.git(self.dev, "config", "maintenance.auto", "false")
        for path in (ENTRY, LEGACY, *INSTRUCTIONS, *runtime_files(ROOT, "HEAD")):
            self.write(path, (ROOT / path).read_text(encoding="utf-8"))
        # The cases name this version and the next one, so the number of the real project cannot reach them.
        self.write("VERSION", "0.12.0\n")
        self.write(RULES, "METODOLOGIA ESTÁVEL\n")
        for path in ON_DEMAND_DOCS:
            self.write(path, f"Conteúdo sob demanda de {path}\n")
        self.write(BACKLOG, "| T001 | TODO | — | first | evidence |\n"
                            "| T002 | TODO | T001 | second | evidence |\n")
        self.gates("stable")
        for name in ("codex", "claude"):
            command = self.root / name
            command.write_text(f"#!/bin/sh\nexec {shlex_quote(sys.executable)} -B "
                               f"{shlex_quote(str(self.root / 'agent.py'))} {name} \"$@\"\n")
            command.chmod(0o700)
        (self.root / "agent.py").write_text(AGENT.replace("ORPHAN_SECONDS", str(ORPHAN_SECONDS)))
        # No test may ask the schedulers of the machine. By default it has none of the Flexus jobs.
        self.scheduler("launchctl", "exit 113")
        self.scheduler("crontab", "echo 'crontab: no crontab for test' >&2; exit 1")
        # The HOME of the person holds the notification policy, so no test may read or write the real one.
        self.user = self.root / "usuario"
        self.user.mkdir()
        self.home = self.user / ".flexus"
        self.runtime = self.home / "runtime"
        self.env = dict(os.environ, HOME=str(self.user), PATH=f"{self.root}{os.pathsep}{os.environ['PATH']}",
                        FLEXUS_WORKTREE_FIXTURE=str(self.root))
        self.first = self.commit("runtime inicial")
        self.git(self.dev, "tag", "stable-1")

    def scheduler(self, name, body):
        """Replace a scheduler tool by a script that records how it was called."""
        command = self.root / name
        command.write_text(f"#!/bin/sh\necho {name} \"$@\" >> {shlex_quote(str(self.root / 'queries'))}\n{body}\n")
        command.chmod(0o700)

    def git(self, path, *args):
        return subprocess.run(["git", *args], cwd=path, capture_output=True, text=True, check=True).stdout.strip()

    def write(self, path, text):
        path = self.dev / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def commit(self, message):
        self.git(self.dev, "add", ".")
        self.git(self.dev, "commit", "-qm", message)
        return self.git(self.dev, "rev-parse", "HEAD")

    def gates(self, name, code=GATE):
        self.write(CATALOG, json.dumps([{"id": name, "python": ["-c", code]}]))

    def command(self, checkout, *args):
        return [sys.executable, "-B", str(checkout / ENTRY), *args]

    def cli(self, checkout, *args, code=0):
        result = subprocess.run(self.command(checkout, *args), cwd=self.root, env=self.env,
                                capture_output=True, text=True, timeout=HANG_SECONDS)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def init(self):
        output = self.cli(self.dev, "init", "stable-1")
        self.assertIn(self.first, output)

    def install_previous(self, revision):
        """Build by hand an installation of the earlier layout, with the runtime beside the development."""
        self.git(self.dev, "update-ref", f"refs/flexus/validated/{revision}", revision)
        self.git(self.dev, "worktree", "add", "--detach", str(self.previous), revision)

    def task_worktree(self, root, execution):
        """Where an execution of the project has its worktree."""
        prefix = task_prefix(self.home, root)
        return prefix.with_name(f"{prefix.name}-{execution}")

    def prompts(self):
        return [json.loads(line) for line in (self.root / "prompts.jsonl").read_text().splitlines()]

    def state_files(self, root=None):
        return {path.name: path.read_bytes() for path in ((root or self.dev) / ".git/flexus-state").iterdir()}

    def stop_at_gate(self):
        (self.root / "break-gate").touch()
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001", "--recoveries", "0", code=1)
        (self.root / "break-gate").unlink()

    def kill_held_cycle(self, controller, state_path):
        if controller.returncode is None:
            with suppress(ProcessLookupError):
                os.killpg(controller.pid, signal.SIGKILL)
        if state_path.exists():
            process = json.loads(state_path.read_text())["task"].get("process")
            if process and process_identity(process["pid"]) == process["identity"]:
                with suppress(ProcessLookupError):
                    os.killpg(process["pid"], signal.SIGKILL)
                self.gone(process["pid"])

    def start_held_cycle(self):
        return subprocess.Popen(self.command(self.runtime, "run", "--harness", "codex", "--tasks", "T001"),
                                cwd=self.root, env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                start_new_session=True)

    def execution(self, root=None):
        return json.loads(((root or self.dev) / ".git/flexus-state/current.json").read_text(encoding="utf-8"))

    def keep(self, document, root=None):
        ((root or self.dev) / ".git/flexus-state/current.json").write_text(json.dumps(document), encoding="utf-8")

    def footprint(self):
        """Everything that a refused resumption or a dry run has to leave as it was."""
        runs = self.dev / ".git/flexus-runs"
        return (self.state_files(), {path.name: path.read_bytes() for path in runs.glob("*")},
                self.git(self.dev, "rev-parse", "HEAD"), self.git(self.dev, "status", "--porcelain"), len(self.prompts()))

    def fresh(self):
        """Return to the validated commit without any record, so the next case starts over."""
        self.git(self.dev, "reset", "-q", "--hard", self.first)
        self.git(self.dev, "clean", "-fdq")
        shutil.rmtree(self.dev / ".git/flexus-state", ignore_errors=True)
        (self.root / "prompts.jsonl").unlink(missing_ok=True)

    def interrupted_consumer(self, **options):
        """Stop a consumer at the gate of its developer."""
        root = self.consumer(**options)
        (self.root / "break-gate").touch()
        self.run_consumer(root)
        (self.root / "break-gate").unlink()
        return root

    def resume_consumer(self, root, code=0):
        return self.cli(self.runtime, "run", "--project-dir", str(root), "--resume", code=code)

    def change_agent(self, old, new):
        path = self.root / "agent.py"
        self.assertIn(old, path.read_text())
        path.write_text(path.read_text().replace(old, new))

    def session_records(self):
        return [json.loads(line) for path in sorted((self.dev / ".git/flexus-runs").glob("*.jsonl"))
                for line in path.read_text().splitlines()]

    def request_file(self, root=None):
        return (root or self.dev) / ".git/flexus-state/request.json"

    def consumer(self, runtime=None, files=None, catalog=None):
        self.consumers = getattr(self, "consumers", 0) + 1
        root = self.root / f"other-{self.consumers}"
        root.mkdir()
        for args in (("init", "-b", "main"), ("config", "user.name", "Consumer Test"),
                     ("config", "user.email", "consumer@example.invalid"), ("config", "commit.gpgsign", "false"),
                     ("config", "maintenance.auto", "false")):
            self.git(root, *args)
        (root / "docs").mkdir()
        (root / BACKLOG).write_text("| T001 | TODO | — | one | evidence |\n| T002 | TODO | T001 | two | evidence |\n",
                                    encoding="utf-8")
        (root / "quality-gates").mkdir()
        (root / "quality-gates/project.json").write_text(
            catalog or json.dumps([{"id": "stable", "python": ["-c", GATE]}]), encoding="utf-8")
        files = {"flexus.yaml": f'runtime: "{runtime or self.first}"\n', **(files or {})}
        for name, text in files.items():
            if text is None:
                continue
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(text, encoding="utf-8")
        self.git(root, "add", ".")
        self.git(root, "commit", "-qm", "base do consumidor")
        return root

    def run_consumer(self, root, *extra, code=1):
        return self.cli(self.runtime, "run", "--project-dir", str(root), "--harness", "codex", "--tasks", "T001",
                        *extra, code=code)

    def promote_next(self, title="segunda versão"):
        """Commit on top of the development and make it the active version."""
        self.write("docs/note.md", f"{title}\n")
        revision = self.commit(f"docs(T001): {title}")
        self.cli(self.runtime, "promote")
        return revision

    def version_runtime(self, revision):
        return self.runtime.with_name(f"{self.runtime.name}-{revision[:12]}")

    def hold_in(self, *roots):
        """Hold the sessions of these projects only, until release_held."""
        self.change_agent('if (fixture / "hold").exists():', 'if str(Path.cwd()) in (held() or "").splitlines():')
        (self.root / "hold").write_text("\n".join(map(str, roots)))

    @contextmanager
    def held_consumer(self, root):
        """Run the cycle of a consumer up to its held session and never leave it behind."""
        command = self.command(self.runtime, "run", "--project-dir", str(root), "--harness", "codex", "--tasks", "T001")
        log = self.root / f"{root.name}.log"
        with log.open("w") as output, subprocess.Popen(command, cwd=self.root, env=self.env, stdout=output,
                                                      stderr=subprocess.STDOUT, start_new_session=True) as controller:
            state_path = root / ".git/flexus-state/current.json"
            try:
                def opened():
                    self.assertIsNone(controller.poll(), log.read_text())
                    return ((self.root / "prompts.jsonl").exists()
                            and any(record["cwd"] == str(root) for record in self.prompts())
                            and self.execution(root)["task"].get("process"))

                self.until(opened, "a sessão não foi aberta")
                yield controller
            finally:
                if controller.poll() is None:
                    self.kill_held_cycle(controller, state_path)

    @contextmanager
    def background(self, root, *extra):
        """Start the cycle of a consumer in its own process group and never leave it behind. Yield it and its log."""
        command = self.command(self.runtime, "run", "--project-dir", str(root), "--harness", "codex",
                               "--tasks", "T001", *extra)
        log = self.root / f"{root.name}.log"
        with log.open("w") as output, subprocess.Popen(command, cwd=self.root, env=self.env, stdout=output,
                                                      stderr=subprocess.STDOUT, start_new_session=True) as controller:
            try:
                yield controller, log
            finally:
                if controller.poll() is None:
                    self.kill_held_cycle(controller, root / ".git/flexus-state/current.json")

    def until(self, condition, message):
        deadline = time.monotonic() + HANG_SECONDS
        while not condition():
            self.assertLess(time.monotonic(), deadline, message)
            time.sleep(0.02)

    def gone(self, *pids):
        """Wait for processes that are not children of the test, such as an orphan harness or gate."""
        self.until(lambda: all(process_identity(pid) is None for pid in pids), "um processo da fixture não terminou")

    def ended(self, process, code, log=None):
        """Wait for the end of a child process and check its exit code."""
        actual = process.wait(timeout=HANG_SECONDS)
        self.assertEqual(actual, code, log.read_text(encoding="utf-8") if log else None)

    def release_held(self, *controllers):
        (self.root / "resume").touch()
        (self.root / "hold").unlink()
        for controller in controllers:
            self.ended(controller, 0)
        (self.root / "resume").unlink()
