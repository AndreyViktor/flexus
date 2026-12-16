"""Exercise dogfooding with real Git worktrees and simulated harness subprocesses."""
import fcntl
import json
import os
import plistlib
import re
from contextlib import contextmanager, suppress
from datetime import date, timedelta
from pathlib import Path
from shlex import quote as shlex_quote
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest

from runner import telemetry
from runner.delivery import completed_ref
from runner.state import process_identity


ROOT = Path(__file__).resolve().parents[2]
ENTRY = Path("scripts/flexus-worktree.py")
LEGACY = Path("scripts/run-codex-tasks.py")
CATALOG = Path("quality-gates/dogfood.json")
BACKLOG = Path("docs/TASKS.md")
RULES = Path("methodology/ENGINEERING-STANDARDS.md")
ROLE = Path("agents/codex-executor.md")
RUNTIME_CODE = ("runner/__init__.py", "runner/backlog.py", "runner/cycle.py", "runner/gates.py",
                "runner/delivery.py", "runner/telemetry.py", "runner/prices.py", "prices/api.json",
                "schemas/prices-0.1.0.schema.json", "runner/state.py", "runner/attempts.py", "runner/scheduler.py", "schemas/execution-0.1.0.schema.json",
                "schemas/handoff-0.1.0.schema.json", "schemas/handoff-0.2.0.schema.json",
                "schemas/handoff-0.3.0.schema.json", "agents/technical_planner.md",
                "agents/tester.md", "agents/developer.md", "agents/reviewer.md", "quality-gates/methodology.json",
                "schemas/gates-0.1.0.schema.json", "providers/__init__.py", "providers/contract.py", "providers/tools.py", "providers/codex.py",
                "providers/claude_code.py", "flexus_config/__init__.py", "flexus_config/configuration.py",
                "defaults/flexus-0.1.0.json", "schemas/flexus-0.1.0.schema.json")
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
          " \"auto\" --permission-prompts --strict-mcp-config --settings --effort --config")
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
                      "role": role, "args": sys.argv[1:]}), file=log)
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
if (fixture / "overage").exists() and (fixture / "overage").read_text() == f"{task} {role}":
    print(json.dumps({"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "isUsingOverage": True}}), flush=True)
if (fixture / "crash").exists() and (fixture / "crash").read_text() == f"{task} {role}":
    raise SystemExit(1)
if (fixture / "hold").exists():
    for attempt in range(300):
        if (fixture / "resume").exists():
            break
        time.sleep(0.05)
    else:
        raise SystemExit("timeout da fixture")
handoff = {"version": "0.3.0", "task": task, "role": role}
backlog = Path("docs/TASKS.md")
content = backlog.read_text()


def overwrite(path, text):
    # A consumer lacks the runtime files, so only the files that the checkout already has are replaced.
    if Path(path).exists():
        Path(path).write_text(text)


if role == "technical_planner":
    content = content.replace(f"| {task} | TODO |", f"| {task} | IN_PROGRESS |")
    handoff.update(criteria=[{"id": "C1", "criterion": "simulated", "verification": "stable"}], steps=["x"],
                   files=[{"path": "x", "symbols": [], "reason": "simulated", "new": True}],
                   **dict.fromkeys(("patterns", "constraints", "dependencies", "decisions", "test_strategy",
                                    "edge_cases", "invariants", "out_of_scope"), []))
elif role == "tester":
    Path("tests").mkdir(exist_ok=True)
    Path("tests", task).write_text("simulated\n")
    handoff.update(red={"gate": "stable", "test": task, "cause": "AssertionError: sem implementação"},
                   tests=[{"path": f"tests/{task}", "symbols": [], "criteria": ["C1"]}], fixtures=[], limitations=[])
elif role == "reviewer":
    content = content.replace(f"| {task} | IN_PROGRESS |", f"| {task} | DONE |")
    handoff.update(verdict="approved", summary="simulated",
                   criteria=[{"criterion": "C1", "status": "proven", "evidence": "simulated"}])
else:
    Path("done").mkdir(exist_ok=True)
    Path("done", task).write_text("simulated\n")
    record = Path(f"docs/evidence/{task}-run.md")
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text("simulated\n")
    handoff.update(summary="simulated", evidence=[str(record)], decisions=[], deviations=[], components=[],
                   tests_added=[])
    if not (fixture / "omit-evidence").exists():
        content = re.sub(rf"(\| {task} \|.*)evidence \|", rf"\1[Evidências](evidence/{record.name}) |", content)
    Path("fail-gate").unlink(missing_ok=True)
    if (fixture / "flaky-gate").exists():
        (fixture / "flaky-gate").unlink()
        Path("fail-gate").touch()
    if task == "T001":
        overwrite("methodology/ENGINEERING-STANDARDS.md", "METODOLOGIA CANDIDATA\n")
        for path in ("codex-executor", "tester", "reviewer"):
            overwrite(f"agents/{path}.md", "PAPEL CANDIDATO\n")
        for path in ("scripts/run-codex-tasks.py", "runner/cycle.py", "runner/gates.py", "runner/delivery.py",
                     "runner/telemetry.py", "runner/state.py", "providers/claude_code.py", "providers/codex.py",
                     "schemas/handoff-0.1.0.schema.json"):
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


class WorktreeRuntimeTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="flexus-worktrees-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.dev = self.root / "flexus dev"
        self.runtime = self.root / "flexus dev-runtime"
        self.dev.mkdir()
        self.git(self.dev, "init", "-b", "main")
        self.git(self.dev, "config", "user.name", "Flexus Test")
        self.git(self.dev, "config", "user.email", "flexus@example.invalid")
        self.git(self.dev, "config", "commit.gpgsign", "false")
        self.git(self.dev, "config", "tag.gpgSign", "false")
        # Detached maintenance can write to .git while the temporary directory is removed.
        self.git(self.dev, "config", "maintenance.auto", "false")
        for path in (ENTRY, LEGACY, "AGENTS.md", "docs/WORKFLOW.md",
                     "docs/ENGINEERING-STANDARDS.md", ROLE, *RUNTIME_CODE):
            self.write(path, (ROOT / path).read_text(encoding="utf-8"))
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
        (self.root / "agent.py").write_text(AGENT)
        self.env = dict(os.environ, PATH=f"{self.root}{os.pathsep}{os.environ['PATH']}",
                        FLEXUS_WORKTREE_FIXTURE=str(self.root))
        self.first = self.commit("runtime inicial")
        self.git(self.dev, "tag", "stable-1")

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
                                capture_output=True, text=True, timeout=25)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def init(self):
        output = self.cli(self.dev, "init", "stable-1")
        self.assertIn(self.first, output)

    def prompts(self):
        return [json.loads(line) for line in (self.root / "prompts.jsonl").read_text().splitlines()]

    def test_runtime_is_detached_and_dry_run_uses_live_backlog(self):
        self.init()
        self.assertEqual(self.git(self.runtime, "rev-parse", "--abbrev-ref", "HEAD"), "HEAD")
        self.assertEqual(self.git(self.runtime, "rev-parse", "--git-common-dir"), str(self.dev / ".git"))
        self.assertTrue((self.runtime / ".git").is_file())
        self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), self.first)
        self.write(BACKLOG, "| T010 | TODO | — | only in dev | evidence |\n")
        output = self.cli(self.runtime, "run", "--tasks", "T010", "--dry-run")
        self.assertIn("Sequência selecionada: T010", output)
        self.assertFalse((self.root / "prompts.jsonl").exists())

    def test_cycle_keeps_runner_instructions_and_gates_at_the_original_pin(self):
        self.init()
        output = self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001", "T002")
        # Each delivery runs the gate after the developer. The concluded commit only changes tracking files
        # of the task, so it reuses that PASS (T049).
        self.assertEqual(output.count("Gate stable"), 2)
        self.assertEqual(len(re.findall(r"(?m)^PASS +stable · .*PASS reaproveitado de [0-9a-f]{12}", output)), 2)
        self.assertEqual(output.count("RED confirmado · stable"), 2)
        self.assertIn("T002: DONE", output)
        self.assertEqual([record["role"] for record in self.prompts()], ROLES * 2)
        for record in self.prompts():
            for role in ROLES:
                self.assertEqual(f"## agents/{role}.md" in record["prompt"], role == record["role"])
            self.assertEqual(record["cwd"], str(self.dev))
            self.assertIn("METODOLOGIA ESTÁVEL", record["prompt"])
            self.assertNotIn("METODOLOGIA CANDIDATA", record["prompt"])
            self.assertIn(self.first, record["prompt"])
            self.assertIn("# Flexus executor", record["prompt"])
            self.assertNotIn("PAPEL CANDIDATO", record["prompt"])
            self.assertNotIn("EXCLUSIVAMENTE na tarefa", record["prompt"])
            self.assertIn("## Condução da tarefa", record["prompt"])
            self.assertIn("## docs/ENGINEERING-STANDARDS.md", record["prompt"])
            self.assertIn("## Commits assinados", record["prompt"])
            self.assertNotIn("promote HEAD", record["prompt"])
            for path in ON_DEMAND_DOCS:
                self.assertNotIn(f"Conteúdo sob demanda de {path}", record["prompt"])
        self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), self.first)
        self.assertIn("T002 | TODO", (self.runtime / BACKLOG).read_text())
        self.assertEqual(self.git(self.runtime, "status", "--porcelain", "--ignored"), "")

    def test_harness_switch_keeps_adapters_pinned_and_yaml_unchanged(self):
        self.write("flexus.yaml", "agents:\n  developer:\n    model: efficient\n    effort: max\n  reviewer:\n    provider: codex\n")
        self.first = self.commit("configuração do projeto")
        self.git(self.dev, "tag", "-f", "stable-1")
        self.init()
        output = self.cli(self.runtime, "run", "--harness", "claude-code", "--tasks", "T001")
        self.assertIn("Nova sessão Claude Code para T001", output)
        # T001 left broken adapters in development. The pinned ones keep running.
        output = self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T002")
        self.assertIn("Nova sessão Codex para T002", output)
        self.assertEqual([(record["harness"], record["model"], record["cwd"]) for record in self.prompts()
                          if record["role"] == "developer"],
                         [("claude", "claude-haiku-5-5", str(self.dev)), ("codex", "gpt-6-luna", str(self.dev))])
        self.assertEqual([record["harness"] for record in self.prompts()], ["claude"] * 3 + ["codex"] * 5)
        self.assertEqual([[item for item in record["args"] if item in ("max", "model_reasoning_effort=max")]
                          for record in self.prompts()],
                         [[], [], ["max"], [], [], [], ["model_reasoning_effort=max"], []])
        records = [json.loads(line) for path in sorted((self.dev / ".git/flexus-runs").glob("*.jsonl"))
                   for line in path.read_text().splitlines()]
        self.assertEqual({(record["role"], record["effort"]) for record in records},
                         {("technical_planner", None), ("tester", None), ("developer", "max"), ("reviewer", None)})
        self.assertEqual({(record["harness"], record["alias"], record["model"], record["observed_model"],
                           record["effort"], record["applied_effort"]) for record in records if record["role"] in (
                               "developer", "reviewer")},
                         {("claude-code", "efficient", "claude-haiku-5-5", "claude-haiku-5-5", "max", None),
                          ("codex", "efficient", "gpt-6-luna", None, "max", None),
                          ("codex", "reasoning", "gpt-6.2-astra", None, None, None)})
        self.assertEqual({record["version"] for record in records}, {"0.5.0"})
        self.assertEqual(self.git(self.dev, "diff", self.first, "HEAD", "--", "flexus.yaml"), "")
        self.assertEqual(self.git(self.runtime, "status", "--porcelain", "--ignored"), "")

    def test_execution_requires_an_explicit_known_harness(self):
        self.init()
        self.assertIn("informe --harness", self.cli(self.runtime, "run", code=1))
        self.assertIn("Harness desconhecido", self.cli(self.runtime, "run", "--harness", "outro", code=1))
        output = self.cli(self.runtime, "run", "--harness", "claude-code", "--dry-run")
        self.assertIn("claude-opus-5-5", output)
        self.assertIn("Próxima tarefa elegível: T001", output)
        self.assertFalse((self.root / "prompts.jsonl").exists())

    def test_failed_pinned_gate_stops_before_next_session(self):
        self.init()
        (self.root / "break-gate").touch()
        output = self.cli(self.runtime, "run", "--harness", "codex", "--max-tasks", "2", code=1)
        self.assertIn("Gate stable falhou", output)
        self.assertEqual([record["role"] for record in self.prompts()], ROLES[:3])
        self.assertIn("T002 | TODO", (self.dev / BACKLOG).read_text())
        self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), self.first)
        retry = self.cli(self.runtime, "run", "--harness", "codex", code=1)
        self.assertIn("IN_PROGRESS", retry)
        self.assertEqual(len(self.prompts()), 3)

    def test_interrupted_cycle_leaves_execution_state_on_disk(self):
        self.init()
        (self.root / "break-gate").touch()
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001", code=1)
        state = self.dev / ".git/flexus-state/current.json"
        self.assertTrue(state.exists(), "estado da execução ausente")
        document = json.loads(state.read_text(encoding="utf-8"))
        planner, tester = self.git(self.dev, "rev-list", "--reverse", f"{self.first}..HEAD").splitlines()[:2]
        values = leaf_values(document)
        for expected in ("T001", "developer", "stopped", "delivery", planner, tester):
            self.assertIn(expected, values)

    def state_files(self, root=None):
        return {path.name: path.read_bytes() for path in ((root or self.dev) / ".git/flexus-state").iterdir()}

    def stop_at_gate(self):
        (self.root / "break-gate").touch()
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001", code=1)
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
                deadline = time.monotonic() + 10
                while process_identity(process["pid"]) is not None and time.monotonic() < deadline:
                    time.sleep(0.02)

    def test_killed_cycle_keeps_the_open_session_in_the_state(self):
        self.init()
        (self.root / "hold").touch()
        path = self.dev / ".git/flexus-state/current.json"
        with subprocess.Popen(self.command(self.runtime, "run", "--harness", "codex", "--tasks", "T001"), cwd=self.root,
                              env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              start_new_session=True) as running:
            try:
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    if path.exists() and json.loads(path.read_text())["task"]["session"]:
                        break
                    time.sleep(0.02)
            finally:
                self.kill_held_cycle(running, path)
        document = json.loads(path.read_text())
        self.assertEqual((document["state"], document["cause"], document["task"]["stage"]),
                         ("running", None, "technical_planner"))
        self.assertRegex(document["task"]["session"], r"^codex-\d+$")
        self.assertEqual(document["task"]["roles"],
                         [{"role": "technical_planner", "base": self.first, "handoff": None, "commit": None}])

    def test_state_describes_the_cycle_and_archives_each_attempt(self):
        self.init()
        self.stop_at_gate()
        stopped = self.state_files()["current.json"]
        self.git(self.dev, "rm", "-rq", ".")
        self.git(self.dev, "checkout", self.first, "--", ".")
        base = self.commit("reverter a entrega parcial e devolver T001")
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001", "T002", "--recoveries", "1", "--logs")
        files = self.state_files()
        self.assertEqual(sorted(files), ["T001-1.json", "T001-2.json", "current.json"])
        self.assertEqual(files["T001-1.json"], stopped)
        second, current = json.loads(files["T001-2.json"]), json.loads(files["current.json"])
        self.assertEqual((second["task"]["attempt"], second["task"]["stage"], second["cycle"]["queue"]),
                         (2, "done", ["T002"]))
        self.assertEqual((current["state"], current["task"]["id"], current["task"]["attempt"], current["task"]["stage"]),
                         ("finished", "T002", 1, "done"))
        self.assertEqual(current["cycle"], {
            "project": str(self.dev), "purpose": "implementation", "branch": "main", "base": base,
            "runtime": self.first, "harness": "codex", "authorizations": {"recoveries": 1, "logs": True, "overage": False}, "selection": ["T001", "T002"], "queue": [],
            "limit": 2, "started": 2})
        self.assertEqual(current["task"]["approved_commit"], self.git(self.dev, "rev-parse", "HEAD"))
        self.assertEqual(current["task"]["agents"]["developer"],
                         {"harness": "codex", "model": self.prompts()[-2]["model"], "effort": None})

    def test_run_that_opens_no_task_preserves_the_state(self):
        self.init()
        self.stop_at_gate()
        before = self.state_files()

        def refused(message, *args, code=1):
            with self.subTest(message=message):
                self.assertIn(message, self.cli(self.runtime, "run", *args, code=code))
                self.assertEqual(self.state_files(), before)

        sessions = len(self.prompts())
        refused("IN_PROGRESS", "--harness", "codex")
        refused("--max-tasks", "--harness", "codex", "--max-tasks", "0")
        refused("--recoveries", "--harness", "codex", "--recoveries", "4")
        backlog = (self.dev / BACKLOG).read_text()
        (self.dev / "fail-gate").unlink()
        self.write(BACKLOG, backlog.replace("IN_PROGRESS", "TODO"))
        self.commit("devolver T001")
        refused("Próxima tarefa elegível", "--harness", "codex", "--dry-run", code=0)
        self.write(BACKLOG, backlog.replace("IN_PROGRESS", "DEFERRED"))
        self.commit("adiar T001")
        refused("Ciclo concluído", "--harness", "codex", code=0)
        self.assertEqual(len(self.prompts()), sessions)

    def test_resume_reopens_only_the_interrupted_developer_and_reviewer(self):
        self.init()
        self.stop_at_gate()
        output = self.cli(self.runtime, "run", "--resume")
        self.assertIn("T001: DONE", output)
        # The planner and the tester keep their accepted sessions, and the handoffs continue the numbering.
        self.assertEqual([record["role"] for record in self.prompts()], ROLES[:3] + ROLES[2:])
        self.assertIn("| T001 | DONE |", (self.dev / BACKLOG).read_text())
        self.assertTrue((self.dev / "docs/handoffs/T001/4-developer.json").exists())
        self.assertTrue((self.dev / "docs/handoffs/T001/5-reviewer.json").exists())

    def test_resume_preserves_untracked_work_in_an_attempt_ref(self):
        self.gates("stable", "from pathlib import Path\n"
                   "if Path('fail-gate').exists():\n"
                   "    Path('partial.txt').write_text('trabalho parcial\\n')\n"
                   "    import time; time.sleep(1.05)\n" + GATE)
        self.first = self.commit("gate com parada conhecida")
        self.git(self.dev, "tag", "-f", "stable-1")
        self.init()
        self.stop_at_gate()

        output = self.cli(self.runtime, "run", "--resume")

        self.assertIn("T001: DONE", output)
        refs = self.git(self.dev, "for-each-ref", "--format=%(refname)", "refs/flexus/attempts")
        self.assertTrue(refs, "a retomada deve preservar o trabalho parcial em uma ref de tentativa")
        self.assertTrue(any(self.git(self.dev, "show", f"{ref}:partial.txt") == "trabalho parcial"
                            for ref in refs.splitlines()))

    def test_resume_preserves_each_tree_and_scopes_the_ref(self):
        self.write(".gitignore", "ignored.txt\n")
        self.write("removed.txt", "remover")
        self.write("edited.txt", "original")
        self.first = self.commit("arquivos da fixture")
        self.git(self.dev, "tag", "-f", "stable-1")
        self.init()
        self.stop_at_gate()
        old = "refs/flexus/attempts/T001-1"
        self.git(self.dev, "update-ref", old, self.first)
        self.git(self.dev, "update-ref", "refs/flexus/attempts/T008-2", self.first)

        self.write("edited.txt", "somente no índice")
        self.git(self.dev, "add", "edited.txt")
        self.write("edited.txt", "na árvore")
        (self.dev / "removed.txt").unlink()
        self.write("ignored.txt", "ignorado")
        self.write("package.json", "{manifesto incompleto")
        self.write("flexus.yaml", "{configuração incompleta")
        binary = self.dev / "binário"
        binary.write_bytes(b"\x00\xff\n")
        binary.chmod(0o755)
        head = self.git(self.dev, "rev-parse", "HEAD")
        before = self.footprint()
        preview = self.cli(self.runtime, "run", "--resume", "--dry-run")
        self.assertIn("Confirmação exigida: sim", preview)
        self.assertEqual(self.footprint(), before)
        refused = self.cli(self.runtime, "run", "--resume", code=1)
        self.assertIn("--confirm-partial", refused)
        for name in ("edited.txt", "removed.txt", "binário", "package.json", "flexus.yaml"):
            self.assertIn(name, refused)
        self.assertEqual(self.footprint(), before)

        self.cli(self.runtime, "run", "--resume", "--confirm-partial")
        ref = old + "-2"
        self.assertEqual(self.git(self.dev, "rev-parse", f"{ref}^1"), head)
        self.assertEqual(self.git(self.dev, "show", f"{ref}:edited.txt"), "na árvore")
        self.assertEqual(self.git(self.dev, "show", f"{ref}^2:edited.txt"), "somente no índice")
        self.assertEqual(self.git(self.dev, "ls-tree", ref, "removed.txt", "ignored.txt"), "")
        self.assertIn("100755 blob", self.git(self.dev, "ls-tree", ref, "binário"))
        blob = subprocess.check_output(["git", "show", f"{ref}:binário"], cwd=self.dev)
        self.assertEqual(blob, b"\x00\xff\n")
        self.assertEqual((self.dev / "ignored.txt").read_text(), "ignorado")
        self.assertEqual(self.git(self.dev, "rev-parse", old, "refs/flexus/attempts/T008-2"),
                         f"{self.first}\n{self.first}")
        resumed, review = self.prompts()[-2:]
        self.assertIn(f"Trabalho parcial para consulta: {ref}", resumed["prompt"])
        self.assertFalse(resumed["dirty"])
        self.assertNotIn(ref, review["prompt"])
        self.git(self.dev, "update-ref", "-d", ref)
        self.assertEqual(self.git(self.dev, "rev-parse", old), self.first)

    def test_preservation_failure_leaves_index_files_and_sessions_intact(self):
        self.init()
        self.stop_at_gate()
        self.write("edited.txt", "índice")
        self.git(self.dev, "add", "edited.txt")
        self.write("edited.txt", "árvore")
        self.write("loose.txt", "novo")
        wrapper = self.root / "git"
        actual = shlex_quote(shutil.which("git"))
        for mode in ("write", "verify"):
            with self.subTest(mode=mode):
                body = ('if [ "$1" = update-ref ] && [ "${2#refs/flexus/attempts/}" != "$2" ]; then exit 23; fi'
                        if mode == "write" else
                        'if [ "$1" = rev-parse ] && [ "${3#refs/flexus/attempts/}" != "$3" ]; then echo divergence; exit 0; fi')
                wrapper.write_text(f'#!/bin/sh\n{body}\nexec {actual} "$@"\n')
                wrapper.chmod(0o700)
                before = self.footprint()
                index = (self.dev / ".git/index").read_bytes()
                output = self.cli(self.runtime, "run", "--resume", "--confirm-partial", code=1)
                self.assertIn("update-ref" if mode == "write" else "conteúdo divergente", output)
                self.assertEqual(self.footprint(), before)
                self.assertEqual((self.dev / ".git/index").read_bytes(), index)
                self.assertEqual((self.dev / "edited.txt").read_text(), "árvore")
                self.assertEqual((self.dev / "loose.txt").read_text(), "novo")

    def test_resume_refuses_to_expose_ignored_files_on_every_retry(self):
        self.init()
        self.stop_at_gate()
        self.write(".gitignore", "local.cache\n")
        self.write("local.cache", "conteúdo ignorado")
        index = (self.dev / ".git/index").read_bytes()
        before = self.footprint()
        for _ in range(2):
            output = self.cli(self.runtime, "run", "--resume", "--confirm-partial", code=1)
            self.assertIn("restaurar HEAD exporia arquivos ignorados: 'local.cache'", output)
            self.assertEqual(self.footprint(), before)
            self.assertEqual((self.dev / ".git/index").read_bytes(), index)
            self.assertEqual((self.dev / ".gitignore").read_text(), "local.cache\n")
            self.assertEqual((self.dev / "local.cache").read_text(), "conteúdo ignorado")
            self.assertEqual(self.git(self.dev, "for-each-ref", "refs/flexus/attempts"), "")

    def test_resume_reuses_complete_ref_after_failed_cleanup(self):
        self.assert_resume_after_failed_cleanup(later_edit=False)

    def test_resume_keeps_both_refs_after_failed_cleanup_and_later_edit(self):
        self.assert_resume_after_failed_cleanup(later_edit=True)

    def assert_resume_after_failed_cleanup(self, *, later_edit):
        self.write("edited.txt", "original")
        self.first = self.commit("arquivo rastreado da fixture")
        self.git(self.dev, "tag", "-f", "stable-1")
        self.init()
        self.stop_at_gate()
        self.write("edited.txt", "alteração original")
        self.write("loose.txt", "arquivo novo")
        wrapper = self.root / "git"
        actual = shlex_quote(shutil.which("git"))
        wrapper.write_text(f'#!/bin/sh\n[ "$1" != restore ] || exit 23\nexec {actual} "$@"\n')
        wrapper.chmod(0o700)
        ref = "refs/flexus/attempts/T001-1"
        self.assertIn("git restore", self.cli(self.runtime, "run", "--resume", "--confirm-partial", code=1))
        self.assertFalse((self.dev / "loose.txt").exists())
        self.assertEqual(len(self.prompts()), 3)
        self.assertEqual(self.git(self.dev, "show", f"{ref}:loose.txt"), "arquivo novo")
        self.assertEqual(self.git(self.dev, "show", f"{ref}:edited.txt"), "alteração original")
        wrapper.unlink()
        if later_edit:
            self.write("edited.txt", "alteração posterior")

        self.cli(self.runtime, "run", "--resume", "--confirm-partial")

        resumed, review = self.prompts()[-2:]
        refs = [ref, ref + "-2"] if later_edit else [ref]
        self.assertEqual([line.removeprefix("Trabalho parcial para consulta: ")
                          for line in resumed["prompt"].splitlines()
                          if line.startswith("Trabalho parcial para consulta: ")], refs)
        self.assertEqual(self.git(self.dev, "for-each-ref", "--format=%(refname)",
                                  "refs/flexus/attempts").splitlines(), refs)
        if later_edit:
            self.assertEqual(self.git(self.dev, "show", f"{refs[-1]}:edited.txt"), "alteração posterior")
        self.assertFalse(resumed["dirty"])
        self.assertNotIn(ref, review["prompt"])

    def test_resume_gives_partial_review_to_reopened_reviewer(self):
        self.init()
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001")
        self.git(self.dev, "update-ref", "-d", completed_ref("T001"))
        document = self.execution()
        self.assertEqual(document["task"]["stage"], "done")
        document.update(state="interrupted", cause="interrupted")
        self.keep(document)
        self.write("parecer.txt", "parecer parcial")

        output = self.cli(self.runtime, "run", "--resume", "--confirm-partial")

        self.assertIn("T001: DONE", output)
        self.assertEqual([record["role"] for record in self.prompts()], ROLES + ["reviewer"])
        reviewer = self.prompts()[-1]
        ref = "refs/flexus/attempts/T001-1"
        self.assertIn(f"Trabalho parcial para consulta: {ref}\n", reviewer["prompt"])
        self.assertEqual(self.git(self.dev, "show", f"{ref}:parecer.txt"), "parecer parcial")
        self.assertFalse(reviewer["dirty"])
        self.assertFalse((self.dev / "parecer.txt").exists())

    def test_resume_reuses_the_developer_pass_before_the_session(self):
        # T049 R1: the gates repeated before the reopened reviewer reuse the PASS of the developer commit.
        self.init()
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001")
        self.git(self.dev, "update-ref", "-d", completed_ref("T001"))
        document = self.execution()
        document.update(state="interrupted", cause="interrupted")
        self.keep(document)

        output = self.cli(self.runtime, "run", "--resume")

        self.assertIn("T001: DONE", output)
        self.assertEqual(output.count("Gate stable"), 0)
        before = output.split("T001: retomada em reviewer", 1)[1].split("Gate stable", 1)[0]
        self.assertRegex(before, r"(?m)^PASS +stable · .*PASS reaproveitado de [0-9a-f]{12}")
        self.assertNotIn("PASS reaproveitado", output.split("T001: retomada em reviewer", 1)[0])

    def test_resume_resolves_agents_from_uniformly_indented_yaml(self):
        self.write("flexus.yaml", "  profiles: []\n  agents:\n    developer:\n      model: efficient\n")
        self.first = self.commit("configuração com indentação uniforme")
        self.git(self.dev, "tag", "-f", "stable-1")
        self.init()
        self.stop_at_gate()
        before = self.prompts()[-1]
        self.assertEqual(before["role"], "developer")
        self.assertEqual(before["model"], "gpt-6-luna")

        output = self.cli(self.runtime, "run", "--resume")

        self.assertIn("T001: DONE", output)
        resumed = self.prompts()[-2]
        self.assertEqual((resumed["role"], resumed["harness"], resumed["model"]),
                         (before["role"], before["harness"], before["model"]))
        self.assertFalse(resumed["dirty"])

    def test_resume_uses_ignored_yaml_and_refuses_changed_agents(self):
        self.write(".gitignore", "flexus.yaml\n")
        self.first = self.commit("configuração local ignorada")
        self.git(self.dev, "tag", "-f", "stable-1")
        self.init()
        config = "agents:\n  developer:\n    model: efficient\n"
        self.write("flexus.yaml", config)
        self.stop_at_gate()
        self.assertEqual(self.prompts()[-1]["model"], "gpt-6-luna")

        self.write("flexus.yaml", "{}\n")
        before = self.footprint()
        self.assertIn("diferem dos registrados", self.cli(self.runtime, "run", "--resume", code=1))
        self.assertEqual(self.footprint(), before)

        self.write("flexus.yaml", config)
        self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--resume"))
        self.assertEqual(self.prompts()[-2]["model"], "gpt-6-luna")
        self.assertFalse(self.prompts()[-2]["dirty"])
        self.assertEqual((self.dev / "flexus.yaml").read_text(), config)

    def test_resume_restores_file_replaced_by_staged_directory(self):
        self.write("item", "original")
        self.first = self.commit("arquivo a substituir")
        self.git(self.dev, "tag", "-f", "stable-1")
        self.init()
        self.stop_at_gate()
        (self.dev / "item").unlink()
        self.write("item/sub", "trabalho parcial")
        self.git(self.dev, "add", "-A", "--", "item")

        self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--resume", "--confirm-partial"))
        ref = "refs/flexus/attempts/T001-1"
        resumed = self.prompts()[-2]
        self.assertIn(ref, resumed["prompt"])
        self.assertFalse(resumed["dirty"])
        self.assertEqual((self.dev / "item").read_text(), "original")
        self.assertEqual(self.git(self.dev, "status", "--porcelain"), "")
        for tree in (ref, ref + "^2"):
            self.assertEqual(self.git(self.dev, "show", f"{tree}:item/sub"), "trabalho parcial")

    def wait_for_held_harness(self):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if (self.root / "prompts.jsonl").exists() and self.prompts():
                task = self.execution()["task"]
                if task.get("process"):
                    return task["process"], self.prompts()[-1]["worker"]
            time.sleep(0.02)
        self.fail("o harness simulado não foi registrado")

    def start_held_cycle(self):
        return subprocess.Popen(self.command(self.runtime, "run", "--harness", "codex", "--tasks", "T001"),
                                cwd=self.root, env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                start_new_session=True)

    def test_controller_signals_wait_for_harness(self):
        self.init()
        for kind in (signal.SIGINT, signal.SIGTERM):
            with self.subTest(signal=kind):
                self.fresh()
                (self.root / "hold").touch()
                with self.start_held_cycle() as controller:
                    try:
                        process, _ = self.wait_for_held_harness()
                        self.assertEqual(process_identity(process["pid"]), process["identity"])
                        controller.send_signal(kind)
                        self.assertEqual(controller.wait(timeout=12), 130)
                        self.assertIsNone(process_identity(process["pid"]))
                        document = self.execution()
                        self.assertEqual((document["state"], document["cause"]), ("interrupted", "interrupted"))
                        self.assertEqual(len(self.prompts()), 1)
                    finally:
                        if controller.poll() is None:
                            self.kill_held_cycle(controller, self.dev / ".git/flexus-state/current.json")

    def test_controller_signals_wait_for_harness_launched_as_subprocess(self):
        launcher = self.root / "codex"
        launcher.rename(self.root / "codex-child")
        launcher.write_text(f"#!{sys.executable}\n"
                            "import subprocess, sys\n"
                            "raise SystemExit(subprocess.call([sys.argv[0] + '-child', *sys.argv[1:]]))\n")
        launcher.chmod(0o700)
        self.change_agent("prompt = sys.stdin.read()", """import signal

def delayed_exit(*_):
    time.sleep(0.3)
    raise SystemExit(0)

signal.signal(signal.SIGTERM, delayed_exit)
prompt = sys.stdin.read()""")
        self.init()
        for kind in (signal.SIGINT, signal.SIGTERM):
            with self.subTest(signal=kind):
                self.fresh()
                (self.root / "hold").touch()
                with subprocess.Popen([sys.executable, "-c", "import time; time.sleep(25)"]) as unrelated:
                    try:
                        with self.start_held_cycle() as controller:
                            child = None
                            try:
                                launcher_process, _ = self.wait_for_held_harness()
                                child = self.prompts()[-1]["pid"]
                                self.assertNotEqual(launcher_process["pid"], child)
                                self.assertIsNotNone(process_identity(child))
                                controller.send_signal(kind)
                                self.assertEqual(controller.wait(timeout=12), 130)
                                self.assertIsNone(process_identity(launcher_process["pid"]))
                                self.assertIsNone(process_identity(child))
                                self.assertIsNone(unrelated.poll())
                                document = self.execution()
                                self.assertEqual((document["state"], document["cause"]),
                                                 ("interrupted", "interrupted"))
                                self.assertEqual(len(self.prompts()), 1)
                            finally:
                                if child is not None and process_identity(child) is not None:
                                    os.kill(child, signal.SIGKILL)
                                if controller.poll() is None:
                                    self.kill_held_cycle(controller, self.dev / ".git/flexus-state/current.json")
                    finally:
                        unrelated.kill()

    def test_orphan_holds_the_lock_and_pid_reuse_allows_resumption(self):
        self.init()
        (self.root / "hold").touch()
        with self.start_held_cycle() as controller:
            try:
                process, worker = self.wait_for_held_harness()
                os.kill(worker, signal.SIGKILL)
                controller.wait(timeout=10)
                self.write("loose.txt", "parcial")
                before = self.footprint()
                self.assertIn("ocupado", self.cli(self.runtime, "run", "--resume", "--confirm-partial", code=1))
                self.assertEqual(self.footprint(), before)
                self.assertEqual(process_identity(process["pid"]), process["identity"])
            finally:
                self.kill_held_cycle(controller, self.dev / ".git/flexus-state/current.json")
        (self.root / "hold").unlink()
        deadline = time.monotonic() + 10
        while process_identity(process["pid"]) is not None and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertIsNone(process_identity(process["pid"]))

        with subprocess.Popen([sys.executable, "-c", "import time; time.sleep(25)"]) as unrelated:
            try:
                document = self.execution()
                document["task"]["process"]["pid"] = unrelated.pid
                self.keep(document)
                self.assertIn("loose.txt", self.cli(self.runtime, "run", "--resume", code=1))
                self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--resume", "--confirm-partial"))
                self.assertIsNone(unrelated.poll())
            finally:
                unrelated.kill()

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

    def test_resume_refuses_each_divergence_without_writing(self):
        self.init()
        self.assertIn("não há execução registrada", self.cli(self.runtime, "run", "--resume", code=1))
        self.assertFalse((self.dev / ".git/flexus-state").exists())
        self.stop_at_gate()
        path = self.dev / ".git/flexus-state/current.json"
        saved, head = path.read_bytes(), self.git(self.dev, "rev-parse", "HEAD")

        def forge(**facts):
            def change():
                document = self.execution()
                for name, value in facts.items():
                    (document["cycle"] if name in document["cycle"] else document)[name] = value
                self.keep(document)
            return change

        def other_model():
            self.write("flexus.yaml", "agents:\n  developer:\n    model: efficient\n")
            self.commit("outro modelo")

        for name, change, message, options in (
            ("estado ilegível", lambda: path.write_text("{"), "JSON inválido", ()),
            ("outra versão", forge(version="0.2.0"), "versão", ()),
            ("concluída", forge(state="finished"), "está finished", ()),
            ("cancelada", forge(state="cancelled"), "está cancelled", ()),
            ("outro projeto", forge(project=str(self.root / "outro")), "usa projeto", ()),
            ("outra branch", lambda: self.git(self.dev, "switch", "-qc", "outra"), "usa branch main", ()),
            ("HEAD destacado", lambda: self.git(self.dev, "switch", "--detach", head), "HEAD de uma branch", ()),
            ("outro runtime", forge(runtime="0" * 40), "usa runtime", ()),
            ("árvore suja", lambda: (self.dev / "loose.txt").write_text("x\n"), "alterações locais", ()),
            ("outros agentes", other_model, "os agentes de developer diferem", ()),
            *((f"opção {option[0]}", lambda: None, f"não aceita {option[0]}", option) for option in (
                ("--tasks", "T001"), ("--max-tasks", "2"), ("--recoveries", "1"), ("--harness", "codex"))),
        ):
            with self.subTest(name):
                self.git(self.dev, "switch", "-qf", "main")
                self.git(self.dev, "reset", "-q", "--hard", head)
                self.git(self.dev, "clean", "-fdq")
                path.write_bytes(saved)
                change()
                before = self.footprint()
                self.assertIn(message, self.cli(self.runtime, "run", "--resume", *options, code=1))
                self.assertEqual(self.footprint(), before)

    def test_resume_dry_run_writes_nothing_and_needs_no_harness(self):
        self.init()
        self.stop_at_gate()
        # A dry run that looked for the harness would now fail.
        (self.root / "codex").write_text("#!/bin/sh\nexit 77\n")
        before = self.footprint()
        output = self.cli(self.runtime, "run", "--resume", "--dry-run")
        for expected in ("Ciclo registrado: T001 · limite 1 · recuperações 0",
                         "T001: retomada da tentativa 1 · etapa developer · causa delivery",
                         "1-technical_planner.json", "2-tester.json", "Próxima sessão: developer"):
            self.assertIn(expected, output)
        self.assertEqual(self.footprint(), before)

    def test_tick_without_a_recorded_execution_exits_zero_and_opens_no_session(self):
        self.init()
        head = self.git(self.dev, "rev-parse", "HEAD")
        # Nothing is recorded, so tick decides from the state and the clock alone and must not reach the harness.
        self.cli(self.runtime, "tick")
        self.assertFalse((self.root / "prompts.jsonl").exists())
        self.assertFalse((self.dev / ".git/flexus-state").exists())
        self.assertEqual(self.git(self.dev, "rev-parse", "HEAD"), head)

    def simulate_clock(self):
        """Install a runtime whose clock is a file. Production code has no option for that."""
        self.clock = self.root / "clock"
        self.clock.write_text(str(int(time.time())))
        self.write("runner/state.py", (self.dev / "runner/state.py").read_text() + (
            "\n\ndef now():\n"
            f"    seconds = int(Path({str(self.clock)!r}).read_text())\n"
            "    return datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc).strftime(MOMENT)\n"))
        self.change_agent("int(time.time()) + 3600", 'int((fixture / "clock").read_text()) + 3600')
        self.first = self.commit("relógio simulado")
        self.git(self.dev, "tag", "-f", "stable-1")
        self.init()

    def advance(self, **delta):
        self.clock.write_text(str(int(self.clock.read_text()) + int(timedelta(**delta).total_seconds())))

    def wait_for_quota(self, *options, at="T001 technical_planner"):
        """Stop a cycle in a quota wait that renews in one hour."""
        (self.root / "quota").write_text(at)
        self.cli(self.runtime, "run", "--harness", "claude-code", *(options or ("--tasks", "T001", "--auto-resume", "1")),
                 code=3)
        (self.root / "quota").unlink()

    def events(self, root=None):
        path = (root or self.dev) / ".git/flexus-runs/events.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def test_three_tasks_cross_two_quota_windows_only_with_tick(self):
        self.write(BACKLOG, "| T001 | TODO | — | first | evidence |\n| T002 | TODO | T001 | second | evidence |\n"
                            "| T003 | TODO | T002 | third | evidence |\n")
        self.simulate_clock()
        self.wait_for_quota("--tasks", "T001", "T002", "T003", "--auto-resume", "2", at="T001 developer")
        self.advance(minutes=61)
        self.assertIn("espera por quota até", self.cli(self.runtime, "tick"))
        self.assertEqual(len(self.prompts()), 3)
        self.advance(minutes=1)
        (self.root / "quota").write_text("T002 reviewer")
        self.assertIn("T001: DONE", self.cli(self.runtime, "tick", code=3))
        (self.root / "quota").unlink()
        document = self.execution()
        self.assertEqual((document["task"]["id"], document["task"]["stage"], document["cycle"]["auto_resume"]),
                         ("T002", "reviewer", {"limit": 2, "used": 1}))
        self.advance(minutes=62)
        self.assertIn("T003: DONE", self.cli(self.runtime, "tick"))
        self.assertEqual([record["role"] for record in self.prompts()],
                         ROLES[:3] + ROLES[2:] + ROLES + ROLES[3:] + ROLES)
        document = self.execution()
        self.assertEqual((document["state"], document["task"]["recoveries_left"], document["cycle"]["auto_resume"]),
                         ("finished", 0, {"limit": 2, "used": 2}))
        self.assertEqual([event["event"] for event in self.events()], ["wait", "resume", "resume"])
        # The cycle has ended, so another tick has nothing to do.
        before = self.footprint()
        self.cli(self.runtime, "tick")
        self.assertEqual(self.footprint(), before)

    def test_tick_opens_nothing_without_a_wait_that_is_over_and_authorized(self):
        self.simulate_clock()
        self.wait_for_quota()
        for name in ("codex", "claude"):
            (self.root / name).write_text("#!/bin/sh\nexit 77\n")
        refs = self.git(self.dev, "for-each-ref")
        waiting = self.execution()
        unauthorized = json.loads(json.dumps(waiting))
        del unauthorized["cycle"]["auto_resume"]
        for name, document, hours in (("não vencida", waiting, 0), ("finished", {**waiting, "state": "finished"}, 2),
                                      ("cancelled", {**waiting, "state": "cancelled"}, 0),
                                      ("sem autorização", unauthorized, 0),
                                      ("pausada", {**waiting, "state": "paused"}, 0)):
            with self.subTest(name):
                self.advance(hours=hours)
                self.keep(document)
                state, head = self.state_files(), self.git(self.dev, "rev-parse", "HEAD")
                for _ in range(2):
                    self.cli(self.runtime, "tick")
                self.assertEqual((self.state_files(), self.git(self.dev, "rev-parse", "HEAD"), len(self.prompts())),
                                 (state, head, 1))
                self.assertEqual((self.git(self.dev, "for-each-ref"), self.git(self.dev, "status", "--porcelain")),
                                 (refs, ""))
        self.assertEqual([event["event"] for event in self.events()], ["wait", "refused"])

    def test_tick_applies_a_pending_pause_instead_of_resuming(self):
        self.simulate_clock()
        self.wait_for_quota()
        self.advance(hours=2)
        self.request_file().write_text(json.dumps(
            {"version": "0.1.0", "action": "pause", "requested_at": "2026-12-14T10:00:00Z"}))
        self.cli(self.runtime, "tick")
        self.assertEqual((self.execution()["state"], len(self.prompts())), ("paused", 1))
        self.assertFalse(self.request_file().exists())

    def test_tick_refuses_what_a_resumption_refuses(self):
        self.simulate_clock()
        self.wait_for_quota(at="T001 developer")
        self.advance(hours=2)
        path = self.dev / ".git/flexus-state/current.json"
        saved, head = path.read_bytes(), self.git(self.dev, "rev-parse", "HEAD")
        accepted = "refs/flexus/accepted/T001/2-tester"
        commit = self.git(self.dev, "rev-parse", accepted)

        def forge(name):
            def change():
                document = self.execution()
                document["cycle"][name] = {"project": str(self.root / "outro"), "runtime": "0" * 40}[name]
                self.keep(document)
            return change

        def committed(file, text, message):
            def change():
                self.write(file, text)
                self.commit(message)
            return change

        def later_change():
            (self.dev / "loose.txt").write_text("x\n")
            moment = int(self.clock.read_text())
            os.utime(self.dev / "loose.txt", (moment, moment))

        def live_group():
            process = subprocess.Popen(["sleep", "60"], start_new_session=True)
            self.addCleanup(process.wait)
            self.addCleanup(process.kill)
            document = self.execution()
            document["task"]["process"] = {"pid": process.pid, "identity": process_identity(process.pid)}
            self.keep(document)

        for name, change, message in (
            ("projeto", forge("project"), "usa projeto"),
            ("runtime", forge("runtime"), "usa runtime"),
            ("branch", lambda: self.git(self.dev, "switch", "-qc", "outra"), "usa branch main"),
            ("agentes", committed("flexus.yaml", "agents:\n  developer:\n    model: efficient\n", "T001 modelo"),
             "os agentes de developer diferem"),
            ("título", committed("solto.txt", "x\n", "sem identificação"), "sem T001 no título"),
            ("aceite", lambda: self.git(self.dev, "update-ref", "-d", accepted), "não confirma o aceite"),
            ("alteração local", later_change, "--confirm-partial"),
            ("grupo ativo", live_group, "continua ativo"),
        ):
            with self.subTest(name):
                self.git(self.dev, "switch", "-qf", "main")
                self.git(self.dev, "reset", "-q", "--hard", head)
                self.git(self.dev, "clean", "-fdq")
                self.git(self.dev, "update-ref", accepted, commit)
                path.write_bytes(saved)
                (self.dev / ".git/flexus-runs/events.jsonl").unlink(missing_ok=True)
                change()
                before = path.read_bytes()
                for _ in range(2):
                    self.assertRegex(self.cli(self.runtime, "tick", code=1), message)
                self.assertEqual((path.read_bytes(), len(self.prompts())), (before, 3))
                event, = self.events()
                self.assertEqual((event["event"], event["used"]), ("refused", 0))

    def test_spent_authorization_leaves_the_execution_to_a_person(self):
        self.simulate_clock()
        self.wait_for_quota()
        self.advance(hours=2)
        self.wait_again()
        self.assertEqual(self.execution()["cycle"]["auto_resume"], {"limit": 1, "used": 1})
        self.advance(hours=2)
        for _ in range(2):
            self.assertIn("limite da retomada automática atingido", self.cli(self.runtime, "tick"))
        self.assertEqual(len(self.prompts()), 2)
        self.assertEqual([event["event"] for event in self.events()], ["resume", "limit"])
        self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--resume"))
        self.assertEqual(self.execution()["cycle"]["auto_resume"], {"limit": 1, "used": 1})

    def wait_again(self):
        (self.root / "quota").touch()
        self.cli(self.runtime, "tick", code=3)
        (self.root / "quota").unlink()

    def test_auto_resume_outside_the_limits_is_refused_before_any_session(self):
        self.init()
        for value in ("-1", "21"):
            self.assertIn("--auto-resume deve estar entre 0 e 20",
                          self.cli(self.runtime, "run", "--harness", "codex", f"--auto-resume={value}", code=1))
        self.assertIn("não aceita --auto-resume", self.cli(self.runtime, "run", "--resume", "--auto-resume", "1", code=1))
        self.assertFalse((self.root / "prompts.jsonl").exists())
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001", "--auto-resume", "0")
        self.assertNotIn("auto_resume", self.execution()["cycle"])

    def test_simultaneous_ticks_open_one_session_and_a_killed_runner_spends_the_unit(self):
        self.simulate_clock()
        self.wait_for_quota()
        self.advance(hours=2)
        (self.root / "hold").touch()
        path = self.dev / ".git/flexus-state/current.json"
        ticks = [subprocess.Popen(self.command(self.runtime, "tick"), cwd=self.root, env=self.env, text=True,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
                 for _ in range(2)]
        try:
            deadline = time.monotonic() + 20
            while not (any(tick.poll() is not None for tick in ticks) and len(self.prompts()) == 2
                       and self.execution()["task"]["session"]):
                self.assertLess(time.monotonic(), deadline, "um tick devia terminar com a sessão do outro aberta")
                time.sleep(0.02)
            loser, winner = sorted(ticks, key=lambda tick: tick.poll() is None)
            self.assertEqual((loser.returncode, winner.poll()), (0, None))
            self.assertIn("ocupado", loser.stdout.read())
            before = self.execution(), self.events()
            self.cli(self.runtime, "tick")
            self.assertEqual((self.execution(), self.events()), before)
        finally:
            # The live Runner dies first. Otherwise it would record the death of its session.
            for tick in sorted(ticks, key=lambda tick: tick.poll() is not None):
                self.kill_held_cycle(tick, path)
                tick.wait()
                tick.stdout.close()
        (self.root / "hold").unlink()
        self.assertEqual((self.execution()["state"], self.execution()["cycle"]["auto_resume"]),
                         ("running", {"limit": 1, "used": 1}))
        self.advance(hours=2)
        self.assertIn("exige uma pessoa", self.cli(self.runtime, "tick"))
        self.assertEqual(len(self.prompts()), 2)
        self.assertEqual([event["event"] for event in self.events()], ["resume", "refused"])

    def test_tick_resumes_a_consumer_with_its_own_records(self):
        self.simulate_clock()
        root = self.consumer()
        self.wait_for_quota("--project-dir", str(root), "--tasks", "T001", "--auto-resume", "1")
        self.advance(hours=2)
        self.cli(self.runtime, "tick")
        self.assertEqual(len(self.prompts()), 1)
        # A relative path, as run accepts.
        self.assertIn("T001: DONE", self.cli(self.runtime, "tick", "--project-dir", root.name))
        self.assertEqual([event["event"] for event in self.events(root)], ["resume"])
        self.assertFalse((self.dev / ".git/flexus-state").exists())
        self.assertFalse((self.dev / ".git/flexus-runs").exists())
        self.assertIn("não é um diretório", self.cli(self.runtime, "tick", "--project-dir", "ausente", code=1))

    def test_schedule_launchd_prints_a_plist_at_the_runtime(self):
        self.init()
        # The definition is printed only; nothing is installed and the project stays untouched.
        output = self.cli(self.runtime, "schedule", "launchd", "--harness", "claude-code")
        self.assertIn("<plist", output)

    def test_schedule_writes_and_installs_nothing_while_a_cycle_holds_the_lock(self):
        self.init()
        home = self.root / "home"
        home.mkdir()
        for name in ("launchctl", "crontab"):
            (self.root / name).write_text(f"#!/bin/sh\ntouch {shlex_quote(str(self.root / 'installed'))}\n")
            (self.root / name).chmod(0o700)
        self.env["HOME"] = str(home)

        def files():
            return {path: path.read_bytes() for base in (self.dev, self.runtime, home)
                    for path in base.rglob("*") if path.is_file()}

        before = files()
        with (self.dev / ".git/flexus-runtime.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            for action in ("launchd", "cron", "check"):
                with self.subTest(action):
                    output = self.cli(self.runtime, "schedule", action, "--harness", "claude-code")
                    self.assertNotIn("FALHA", output)
                    self.assertEqual(files(), before)
        self.assertFalse((self.root / "installed").exists())
        self.assertFalse((self.root / "prompts.jsonl").exists())
        self.assertIn("informe --harness", self.cli(self.runtime, "schedule", "cron", code=1))
        self.assertIn("Use a CLI fixada", self.cli(self.dev, "schedule", "cron", "--harness", "codex", code=1))
        (self.root / "claude").write_text("#!/bin/sh\nexit 1\n")
        self.assertIn("FALHA · Claude Code",
                      self.cli(self.runtime, "schedule", "check", "--harness", "claude-code", code=1))

    def scheduled_jobs(self, *options):
        """Return the process of each printed job, as launchd and cron would start it."""
        job = plistlib.loads(self.cli(self.runtime, "schedule", "launchd", "--harness", "claude-code",
                                      *options).encode())
        line = self.cli(self.runtime, "schedule", "cron", "--harness", "claude-code", *options).strip()
        command = line.split(" ", 5)[5].replace("\\%", "%")
        return {"launchd": dict(args=job["ProgramArguments"], env=job["EnvironmentVariables"],
                                cwd=job["WorkingDirectory"]),
                "cron": dict(args=["/bin/sh", "-c", command], env={}, cwd="/")}

    def test_printed_jobs_finish_the_task_with_only_the_declared_environment(self):
        self.simulate_clock()
        # The job does not receive the variable of the fixture, so the simulated harness sets it.
        path = self.root / "claude"
        path.write_text(path.read_text().replace(
            "exec ", f"export FLEXUS_WORKTREE_FIXTURE={shlex_quote(str(self.root))}\nexec ", 1))
        consumer = self.consumer()
        for name, root, options in (("launchd", self.dev, ()), ("cron", consumer, ("--project-dir", str(consumer)))):
            with self.subTest(name):
                self.wait_for_quota(*options, "--tasks", "T001", "--auto-resume", "1")
                self.advance(hours=2)
                job = self.scheduled_jobs(*options)[name]
                log = root / ".git/flexus-runs/tick.log"
                target = self.root / f"alvo-{name}"
                target.write_text("intacto")
                log.symlink_to(target)
                self.assertNotEqual(subprocess.run(**job, capture_output=True, timeout=25).returncode, 0)
                self.assertEqual((target.read_text(), self.execution(root)["state"]), ("intacto", "waiting_quota"))
                log.unlink()
                result = subprocess.run(**job, capture_output=True, text=True, timeout=25, umask=0o022)
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
                self.assertIn("T001: DONE", log.read_text())
                self.assertEqual([stat.S_IMODE(item.stat().st_mode) for item in (log, log.parent)], [0o600, 0o700])
                self.assertEqual(stat.S_IMODE((root / "done/T001").stat().st_mode), 0o644)

    def test_refused_run_points_to_the_resumable_execution(self):
        self.init()
        hint = "Há execução retomável: T001, etapa developer, causa delivery. Continue com run --resume."
        self.stop_at_gate()
        for options in ((), ("--dry-run",)):
            self.assertIn(hint, self.cli(self.runtime, "run", "--harness", "codex", *options, code=1))
        root = self.consumer()
        (self.root / "break-gate").touch()
        self.run_consumer(root)
        (self.root / "break-gate").unlink()
        self.assertIn(hint, self.run_consumer(root))
        # The refusal of another task stays as it was.
        backlog = (self.dev / BACKLOG).read_text()
        self.write(BACKLOG, backlog.replace("T001 | IN_PROGRESS", "T001 | TODO").replace("T002 | TODO", "T002 | IN_PROGRESS"))
        self.commit("outra tarefa em andamento")
        output = self.cli(self.runtime, "run", "--harness", "codex", code=1)
        self.assertIn("T002", output)
        self.assertNotIn("retomável", output)

    def test_overage_stop_is_resumed_only_with_a_new_authorization(self):
        self.init()
        (self.root / "overage").write_text("T001 technical_planner")
        self.cli(self.runtime, "run", "--harness", "claude-code", "--tasks", "T001", code=1)
        (self.root / "overage").unlink()
        self.assertTrue(self.execution()["cycle"]["overage"])
        before = self.footprint()
        self.assertIn("--allow-overage", self.cli(self.runtime, "run", "--resume", code=1))
        self.assertEqual(self.footprint(), before)
        self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--resume", "--allow-overage"))
        # The planner was accepted before the stop.
        self.assertEqual([record["role"] for record in self.prompts()], ROLES)
        self.assertTrue(self.execution()["cycle"]["authorizations"]["overage"])

    def test_resume_takes_cost_and_capture_authorizations_only_from_the_command(self):
        self.init()
        (self.root / "break-gate").touch()
        self.cli(self.runtime, "run", "--harness", "claude-code", "--tasks", "T001", code=1)
        (self.root / "break-gate").unlink()
        # A session can write the record, so it cannot be what authorizes paid usage or capture.
        document = self.execution()
        document["cycle"]["authorizations"].update(logs=True, overage=True)
        self.keep(document)
        (self.root / "overage").write_text("T001 developer")
        self.assertIn("--allow-overage", self.cli(self.runtime, "run", "--resume", code=1))
        self.assertEqual([record["role"] for record in self.prompts()], ROLES[:3] + ["developer"])
        runs = self.dev / ".git/flexus-runs"
        self.assertEqual(list(runs.glob("*.log")), [])
        self.assertEqual(self.execution()["cycle"]["authorizations"], {"recoveries": 0, "logs": False, "overage": False})
        (self.root / "overage").unlink()
        self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--resume", "--allow-overage", "--logs"))
        self.assertEqual(len(list(runs.glob("*.log"))), 1)
        self.assertEqual(self.execution()["cycle"]["authorizations"], {"recoveries": 0, "logs": True, "overage": True})

    def test_killed_cycle_keeps_paid_overage_received_before_session_result(self):
        self.init()
        # Send the usage notice before init. The persisted session ID proves both events were read in order.
        started = "print(json.dumps(events[0]), flush=True)"
        self.change_agent(started,
                          'if (Path(os.environ["FLEXUS_WORKTREE_FIXTURE"]) / "early-overage").exists():\n'
                          '    print(json.dumps({"type": "rate_limit_event", "rate_limit_info": '
                          '{"status": "allowed", "isUsingOverage": True}}), flush=True)\n' + started)
        (self.root / "early-overage").touch()
        (self.root / "hold").touch()
        command = self.command(self.runtime, "run", "--harness", "claude-code", "--tasks", "T001")
        with subprocess.Popen(command, cwd=self.root, env=self.env, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, start_new_session=True) as running:
            try:
                path = self.dev / ".git/flexus-state/current.json"
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    if path.exists() and self.execution()["task"]["session"]:
                        break
                    time.sleep(0.02)
                else:
                    self.fail("a sessão simulada não chegou ao evento de inicialização")
            finally:
                self.kill_held_cycle(running, path)
        (self.root / "hold").unlink()
        (self.root / "early-overage").unlink()
        document = self.execution()
        self.assertEqual((document["state"], document["task"]["stage"]), ("running", "technical_planner"))
        self.assertTrue(document["cycle"].get("overage"))
        before = self.footprint()
        self.assertIn("--allow-overage", self.cli(self.runtime, "run", "--resume", code=1))
        self.assertEqual(self.footprint(), before)
        self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--resume", "--allow-overage"))
        self.assertTrue(self.execution()["cycle"]["authorizations"]["overage"])

    def emit_usage(self):
        """Make the simulated Claude Code report the usage of two responses, one of them from a subagent."""
        started = "print(json.dumps(events[0]), flush=True)"
        self.change_agent(started, started + "\nif (fixture / \"usage\").exists():\n"
                          "    for identity, parent, model, usage in USAGE:\n"
                          "        print(json.dumps({\"type\": \"assistant\", \"parent_tool_use_id\": parent, \"message\": {\n"
                          "            \"id\": identity, \"model\": model, \"usage\": usage, \"content\": []}}), flush=True)")
        self.change_agent("fixture = Path(", f"USAGE = {USAGE!r}\nfixture = Path(")
        (self.root / "usage").touch()

    def assert_partial_usage(self, record):
        self.assertEqual((record["role"], record["partial"], record["calls"], record["input_tokens"],
                          record["cached_input_tokens"], record["uncached_input_tokens"], record["cache_write_tokens"],
                          record["cache_read_tokens"], record["output_tokens"], record["max_context_tokens"]),
                         ("technical_planner", True, 2, 115, 4, 110, 1, 4, 9, 15))
        self.assertEqual(record["models"], {
            "claude-opus-5-5": {"uncached_input_tokens": 10, "cache_write_tokens": 1, "cache_read_tokens": 4,
                                "output_tokens": 2},
            "claude-haiku-5-5": {"uncached_input_tokens": 100, "cache_write_tokens": 0, "cache_read_tokens": 0,
                                 "output_tokens": 7}})

    def test_stopped_session_keeps_its_last_known_usage_as_partial(self):
        self.init()
        self.emit_usage()
        path = self.dev / ".git/flexus-state/current.json"
        runs = self.dev / ".git/flexus-runs"
        for target in ("runner", "harness"):
            with self.subTest(target=target):
                self.fresh()
                (self.root / "hold").touch()
                command = self.command(self.runtime, "run", "--harness", "claude-code", "--tasks", "T001")
                with subprocess.Popen(command, cwd=self.root, env=self.env, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL, start_new_session=True) as running:
                    try:
                        deadline = time.monotonic() + 20
                        while not any(len(file.read_text().splitlines()) >= 2 for file in runs.glob("*.jsonl")):
                            self.assertLess(time.monotonic(), deadline, "o consumo parcial não foi gravado")
                            time.sleep(0.02)
                        if target == "harness":
                            process = json.loads(path.read_text())["task"]["process"]
                            os.killpg(process["pid"], signal.SIGKILL)
                            running.wait(timeout=20)
                    finally:
                        self.kill_held_cycle(running, path)
                (self.root / "hold").unlink()
                file, = runs.glob("*.jsonl")
                record, = telemetry.load(file)
                self.assert_partial_usage(record)
                self.assertEqual(record["result"], None if target == "runner" else "failed")
                file.unlink()

    def test_quota_after_usage_keeps_the_incremental_sum_as_partial(self):
        self.init()
        self.emit_usage()
        (self.root / "quota").touch()
        self.cli(self.runtime, "run", "--harness", "claude-code", "--tasks", "T001", code=3)
        record, = telemetry.load(next((self.dev / ".git/flexus-runs").glob("*.jsonl")))
        self.assert_partial_usage(record)
        self.assertEqual((record["result"], record["cause"]), ("failed", "quota"))

    def test_resume_finishes_the_cycle_with_its_original_selection_and_limit(self):
        self.init()
        for options in (("--tasks", "T001", "T002"), ("--max-tasks", "2")):
            with self.subTest(options=options):
                self.fresh()
                (self.root / "break-gate").touch()
                self.cli(self.runtime, "run", "--harness", "codex", *options, code=1)
                (self.root / "break-gate").unlink()
                output = self.cli(self.runtime, "run", "--resume")
                self.assertIn("T002: DONE", output)
                self.assertEqual([record["role"] for record in self.prompts()], ROLES[:3] + ROLES[2:] + ROLES)
                document = self.execution()
                self.assertEqual((document["state"], document["task"]["id"], document["cycle"]["limit"],
                                  document["cycle"]["started"]), ("finished", "T002", 2, 2))

    def test_resume_after_the_first_task_ended_opens_only_the_second(self):
        self.init()
        (self.root / "crash").write_text("T002 technical_planner")
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001", "T002", code=1)
        (self.root / "crash").unlink()
        head = self.git(self.dev, "rev-parse", "HEAD")
        interrupted = self.state_files()
        for name in ("sessão da segunda", "entre arquivar e gravar a segunda"):
            with self.subTest(name):
                self.git(self.dev, "reset", "-q", "--hard", head)
                for file, content in interrupted.items():
                    (self.dev / ".git/flexus-state" / file).write_bytes(content)
                if name != "sessão da segunda":
                    (self.dev / ".git/flexus-state/current.json").write_bytes(interrupted["T001-1.json"])
                (self.root / "prompts.jsonl").unlink()
                output = self.cli(self.runtime, "run", "--resume")
                self.assertIn("T002: DONE", output)
                self.assertEqual([record["role"] for record in self.prompts()], ROLES)
                self.assertTrue(all("Tarefa: T002\n" in record["prompt"] for record in self.prompts()))
                self.assertEqual(self.state_files()["T001-1.json"], interrupted["T001-1.json"])

    def test_killed_cycle_is_resumed_and_tells_the_role(self):
        self.init()
        (self.root / "hold").touch()
        with subprocess.Popen(self.command(self.runtime, "run", "--harness", "codex", "--tasks", "T001"), cwd=self.root,
                              env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              start_new_session=True) as running:
            try:
                deadline = time.monotonic() + 10
                path = self.dev / ".git/flexus-state/current.json"
                while time.monotonic() < deadline:
                    if path.exists() and json.loads(path.read_text())["task"]["session"]:
                        break
                    time.sleep(0.02)
            finally:
                self.kill_held_cycle(running, path)
        (self.root / "hold").unlink()
        self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--resume"))
        self.assertEqual([record["role"] for record in self.prompts()], ROLES[:1] + ROLES)
        self.assertIn("\nRetomada do ciclo: interrupted\n", self.prompts()[1]["prompt"])
        self.assertTrue((self.dev / "docs/handoffs/T001/2-technical_planner.json").exists())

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

    def test_resumed_consumer_keeps_the_rules_and_gates_of_the_initial_commit(self):
        self.init()
        self.change_agent('        if (fixture / "break-gate").exists():',
                          '        overwrite("AGENTS.md", "REGRAS ALTERADAS\\n")\n        if (fixture / "break-gate").exists():')
        root = self.interrupted_consumer(files={"AGENTS.md": "REGRAS DO CONSUMIDOR\n"})
        base = self.execution(root)["cycle"]["base"]
        output = self.resume_consumer(root)
        self.assertIn("T001: DONE", output)
        # The initial commit passed before the first session of the cycle.
        self.assertNotIn(f"Gates da etapa task em {base[:12]}", output)
        for record in self.prompts()[3:]:
            self.assertIn("REGRAS DO CONSUMIDOR", record["prompt"])
            self.assertNotIn("REGRAS ALTERADAS", record["prompt"])
            self.assertIn(f"Regras locais: AGENTS.md, docs/ENGINEERING-STANDARDS.md do projeto em {base}", record["prompt"])

    def test_resumed_consumer_cannot_weaken_its_gates(self):
        self.init()
        root = self.interrupted_consumer()
        weaker = json.dumps([{"id": "weak", "python": ["-c", "pass"]}])
        self.change_agent('    Path("fail-gate").unlink(missing_ok=True)',
                          f'    Path("quality-gates/project.json").write_text({weaker!r})\n    Path("fail-gate").touch()')
        self.assertIn("Gate stable falhou", self.resume_consumer(root, code=1))
        self.assertNotIn("| T001 | DONE", (root / BACKLOG).read_text())

    def test_initial_commit_with_another_catalog_is_refused(self):
        self.init()
        root = self.consumer()
        earlier = self.git(root, "rev-parse", "HEAD")
        (root / "quality-gates/project.json").write_text(json.dumps([{"id": "stricter", "python": ["-c", GATE]}]))
        self.git(root, "commit", "-qam", "outro catálogo")
        (self.root / "break-gate").touch()
        self.run_consumer(root)
        (self.root / "break-gate").unlink()
        document = self.execution(root)
        document["cycle"]["base"] = earlier
        self.keep(document, root)
        saved, sessions = self.state_files(root), len(self.prompts())
        self.assertIn("difere do que o Runner guardou", self.resume_consumer(root, code=1))
        self.assertEqual((self.state_files(root), len(self.prompts())), (saved, sessions))

    def test_resumed_consumer_keeps_the_catalog_of_the_cycle_after_an_earlier_task_changed_it(self):
        self.init()
        root = self.consumer()
        candidate = json.dumps([{"id": "candidate", "python": ["-c", "raise SystemExit(17)"]}])
        self.change_agent('    Path("fail-gate").unlink(missing_ok=True)',
                          f'    if task == "T001":\n'
                          f'        Path("quality-gates/project.json").write_text({candidate!r})\n'
                          '    Path("fail-gate").unlink(missing_ok=True)')
        (self.root / "crash").write_text("T002 technical_planner")
        output = self.run_consumer(root, "T002")
        (self.root / "crash").unlink()
        self.assertIn("T001: DONE", output)
        self.assertNotIn("Gate candidate", output)
        record = self.execution(root)
        self.assertEqual((record["task"]["id"], record["cycle"]["started"]), ("T002", 2))
        self.assertNotEqual(record["task"]["base"], record["cycle"]["base"])
        # The live cycle would have judged T002 with the catalog of its initial commit, so the resumed one does too.
        output = self.resume_consumer(root)
        self.assertIn("T002: DONE", output)
        self.assertNotIn("Gate candidate", output)
        self.assertEqual((root / "quality-gates/project.json").read_text(), candidate)

    def test_invalid_state_is_refused_before_any_session(self):
        self.init()
        path = self.dev / ".git/flexus-state/current.json"
        path.parent.mkdir()
        path.write_text("{")
        output = self.cli(self.runtime, "run", "--harness", "codex", code=1)
        self.assertIn(str(path), output)
        self.assertEqual(self.state_files(), {"current.json": b"{"})
        self.assertFalse((self.root / "prompts.jsonl").exists())

    def test_quota_exhaustion_stops_the_cycle_with_cause_quota(self):
        self.init()
        (self.root / "quota").touch()
        self.cli(self.runtime, "run", "--harness", "claude-code", "--tasks", "T001", code=3)
        document = json.loads((self.dev / ".git/flexus-state/current.json").read_text(encoding="utf-8"))
        self.assertEqual(document["cause"], "quota")
        self.assertEqual((document["state"], document["task"]["stage"]), ("waiting_quota", "technical_planner"))
        record, = self.session_records()
        self.assertEqual((record["result"], record["cause"], record["limit"], record["overage"]),
                         ("failed", "quota", "five_hour", False))
        self.assertEqual(document["wait"], {"cause": "quota", "provider": "claude-code",
                                            "resumes_at": record["renews_at"], "count": 1})
        # Another command takes the lock right after the wait.
        self.cli(self.runtime, "status")
        (self.root / "quota").unlink()
        before = self.footprint()
        for options in ((), ("--dry-run",)):
            self.assertIn(f"espera por quota até {record['renews_at']}. Faltam ",
                          self.cli(self.runtime, "run", "--resume", *options, code=1))
        self.assertIn("--now exige --resume", self.cli(self.runtime, "run", "--now", "--harness", "codex", code=1))
        self.assertEqual(self.footprint(), before)
        self.assertIn("Próxima sessão: technical_planner",
                      self.cli(self.runtime, "run", "--resume", "--now", "--dry-run"))
        self.assertEqual(self.footprint(), before)
        self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--resume", "--now"))

    def test_repeated_quota_without_renewal_preserves_partial_work_until_done(self):
        self.init()
        for name in ("quota-silent", "quota-partial"):
            (self.root / name).touch()
        (self.root / "quota").write_text("T001 developer")
        options = ("--harness", "claude-code", "--tasks", "T001")
        for count in (1, 2, 3):
            output = self.cli(self.runtime, "run", *options, code=3)
            self.assertIn("Recuperações: 0 · Paradas que exigem uma pessoa: 0", output)
            document = self.execution()
            self.assertEqual((document["state"], document["wait"]["resumes_at"], document["wait"]["count"]),
                             ("waiting_quota", None, count))
            options = ("--resume",)
        (self.root / "quota").unlink()
        # The partial work is older than the recorded stop, so nobody has to confirm it.
        self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--resume"))
        self.assertEqual([record["role"] for record in self.prompts()], ROLES[:2] + ["developer"] * 4 + ["reviewer"])
        refs = self.git(self.dev, "for-each-ref", "--format=%(refname)", "refs/flexus/attempts").splitlines()
        self.assertTrue(refs)
        self.assertEqual({self.git(self.dev, "show", f"{ref}:partial.txt") for ref in refs}, {"trabalho parcial"})

    def session_records(self):
        return [json.loads(line) for path in sorted((self.dev / ".git/flexus-runs").glob("*.jsonl"))
                for line in path.read_text().splitlines()]

    def test_paid_overage_opens_no_other_session_without_authorization(self):
        self.init()
        for case, options, code, sessions, stage in (
            ("T001 technical_planner", (), 1, 1, ("stopped", "permission", "T001", "tester")),
            ("T001 reviewer", (), 1, 4, ("stopped", "permission", "T002", "technical_planner")),
            ("T002 reviewer", (), 0, 8, ("finished", None, "T002", "done")),
            ("T001 technical_planner", ("--allow-overage",), 0, 8, ("finished", None, "T002", "done")),
        ):
            with self.subTest(case=case, options=options):
                (self.root / "prompts.jsonl").unlink(missing_ok=True)
                for path in (self.dev / ".git/flexus-runs").glob("*"):
                    path.unlink()
                (self.root / "overage").write_text(case)
                output = self.cli(self.runtime, "run", "--harness", "claude-code", "--tasks", "T001", "T002", *options,
                                  code=code)
                self.assertEqual("--allow-overage" in output, code == 1)
                self.assertEqual(len(self.prompts()), sessions)
                document = json.loads(self.state_files()["current.json"])
                self.assertEqual((document["state"], document["cause"], document["task"]["id"],
                                  document["task"]["stage"]), stage)
                self.assertEqual(document["cycle"]["authorizations"]["overage"], bool(options))
                records = self.session_records()
                self.assertEqual([f"{item['task']} {item['role']}" for item in records if item["overage"]], [case])
                self.assertEqual({item["cause"] for item in records}, {None})
                self.git(self.dev, "reset", "-q", "--hard", self.first)

    def test_state_is_private_and_holds_no_text_of_agents_gates_or_errors(self):
        secret = self.env["FLEXUS_FAKE_TOKEN"] = "segredo-ficticio-123"
        self.gates("stable", "import os; print('SAIDA-DO-GATE', os.environ.get('FLEXUS_FAKE_TOKEN')); " + GATE)
        self.first = self.commit("gate com saída")
        self.git(self.dev, "tag", "-f", "stable-1")
        self.init()
        root = self.consumer()
        (self.root / "speak").touch()
        (self.root / "flaky-gate").touch()
        self.run_consumer(root, "--recoveries", "1", code=0)
        (self.root / "api-error").touch()
        output = self.cli(self.runtime, "run", "--project-dir", str(root), "--harness", "codex", "--tasks", "T002", code=1)
        self.assertIn("401 [MASCARADO] ERRO-DA-API", output)
        directory = root / ".git/flexus-state"
        self.assertEqual(sorted(self.state_files(root)), ["T001-1.json", "current.json"])
        for path in directory.iterdir():
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            # Commits, PIDs and temporary paths vary, so each text must be one that none of them can contain.
            for absent in (secret, "MASCARADO", "DO-AGENTE", "SAIDA-DO-GATE", "ERRO-DA-API", "AssertionError"):
                self.assertNotIn(absent, path.read_text())
        self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
        self.assertFalse((self.dev / ".git/flexus-state").exists())
        for checkout in (root, self.dev, self.runtime):
            self.assertEqual(self.git(checkout, "status", "--porcelain", "--ignored"), "")

    def test_candidate_without_the_execution_state_is_refused(self):
        self.init()
        for path in ("runner/state.py", "schemas/execution-0.1.0.schema.json"):
            with self.subTest(path=path):
                self.git(self.dev, "rm", "-q", path)
                self.commit("candidato incompleto")
                self.assertIn("não contém os arquivos do runtime", self.cli(self.runtime, "promote", code=1))
                self.git(self.dev, "reset", "-q", "--hard", self.first)
        self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), self.first)

    def test_recoverable_developer_gate_failure_uses_authorized_session(self):
        self.init()
        (self.root / "flaky-gate").touch()
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001", "--recoveries", "1")
        self.assertEqual([record["role"] for record in self.prompts()],
                         ["technical_planner", "tester", "developer", "developer", "reviewer"])
        self.assertIn("| T001 | DONE |", (self.dev / BACKLOG).read_text())

    def test_repeated_gate_failure_stops_with_recoveries_left(self):
        self.init()
        (self.root / "break-gate").touch()
        output = self.cli(self.runtime, "run", "--harness", "codex", "--max-tasks", "2", "--recoveries", "3", code=1)
        self.assertIn("sem progresso", output)
        self.assertIn("T001 · developer · sessões 2 · recuperações 1", output)
        self.assertEqual([record["role"] for record in self.prompts()], ROLES[:3] + ["developer"])
        self.assertIn("T001 | IN_PROGRESS", (self.dev / BACKLOG).read_text())
        self.assertIn("T002 | TODO", (self.dev / BACKLOG).read_text())
        self.assertEqual(self.git(self.dev, "status", "--porcelain"), "")

    def test_recoveries_outside_the_limit_are_refused_before_any_session(self):
        self.init()
        for value in ("-1", "4"):
            output = self.cli(self.runtime, "run", "--harness", "codex", "--recoveries", value, code=1)
            self.assertIn("--recoveries deve estar entre 0 e 3", output)
        self.assertFalse((self.root / "prompts.jsonl").exists())

    def test_raw_output_needs_a_request_and_secrets_are_always_masked(self):
        secret = self.env["FLEXUS_FAKE_TOKEN"] = "segredo-ficticio-123"
        speaking = "import os; print('SAIDA-DO-GATE', os.environ.get('FLEXUS_FAKE_TOKEN')); "
        self.gates("stable", speaking + GATE)
        self.first = self.commit("gate com saída")
        self.git(self.dev, "tag", "-f", "stable-1")
        self.init()
        (self.root / "speak").touch()
        (self.root / "flaky-gate").touch()
        records = self.dev / ".git/flexus-runs"
        markers = ("MENSAGEM-DO-AGENTE", "STDERR-DO-AGENTE", "SAIDA-DO-GATE")

        output = self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001", "--recoveries", "1")
        metrics, = records.glob("*.jsonl")
        for marker in (*markers, secret):
            self.assertNotIn(marker, output + metrics.read_text())
        self.assertEqual(len(metrics.read_text().splitlines()), 5)
        events, = records.glob("*.events.ndjson")
        self.assertLessEqual({"gate", "red", "recovery", "task_end", "cycle_end"},
                             {event["event"] for event in telemetry.load_events(events)})

        output = self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T002", "--logs")
        log, = records.glob("*.log")
        self.assertIn(str(log), output)
        for marker in markers:
            self.assertNotIn(marker, output)
            self.assertIn(f"{marker} [MASCARADO]", log.read_text())
        self.assertNotIn(secret, output + log.read_text())

        self.write(BACKLOG, (self.dev / BACKLOG).read_text() + "| T003 | TODO | — | third | evidence |\n")
        self.commit("nova tarefa")
        (self.root / "api-error").touch()
        output = self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T003", "--logs", code=1)
        self.assertIn("401 [MASCARADO]", output)
        self.assertIn("T003 · technical_planner · sessões 1", output)
        for path in records.iterdir():
            self.assertNotIn(secret, path.read_text())
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        for path in records.glob("*.events.ndjson"):
            for absent in ("SAIDA-DO-GATE", "ERRO-DA-API", "MASCARADO"):
                self.assertNotIn(absent, path.read_text())
            self.assertEqual(telemetry.load_events(path)[-1]["event"], "cycle_end")
        self.assertEqual(records.stat().st_mode & 0o777, 0o700)
        self.assertNotIn(secret, (self.root / "prompts.jsonl").read_text())
        for checkout in (self.dev, self.runtime):
            self.assertEqual(self.git(checkout, "status", "--porcelain", "--ignored"), "")

    def test_gate_events_record_the_waiver_and_the_diagnostic_mode(self):
        expires = (date.today() + timedelta(days=30)).isoformat()
        failing = ["-c", "raise SystemExit(5)"]
        self.write(CATALOG, json.dumps({"version": "0.1.0", "gates": [
            {"id": "stable", "python": ["-c", GATE]},
            {"id": "flaky", "python": failing, "exceptions": "allowed"},
            {"id": "advisory", "python": failing + ["# diagnóstico"], "mode": "diagnostic"}],
            "exceptions": [{"gate": "flaky", "reason": "fornecedor fora do ar", "expires": expires}]}))
        self.first = self.commit("gates com exceção e diagnóstico")
        self.git(self.dev, "tag", "-f", "stable-1")
        self.init()
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001")
        events, = (self.dev / ".git/flexus-runs").glob("*.events.ndjson")
        gate_events = [event for event in telemetry.load_events(events)
                       if event["event"] == "gate" and event["gate"] in ("flaky", "advisory")]
        self.assertTrue(gate_events)
        for event in gate_events:
            expected = ((True, expires, True) if event["gate"] == "flaky" else (False, None, False))
            self.assertEqual((event["excused"], event["waiver_expires"], event["required"]), expected)
        self.assertEqual({event["gate"] for event in gate_events}, {"flaky", "advisory"})

    def test_missing_evidence_stops_before_next_session(self):
        self.init()
        (self.root / "omit-evidence").touch()
        for _ in range(2):
            output = self.cli(self.runtime, "run", "--harness", "codex", "--max-tasks", "2", code=1)
            self.assertIn("Gate task-evidence não encontrou", output)
            self.assertIn("T001", output)
            self.assertNotIn("T001: DONE", output)
            self.assertEqual(len(self.prompts()), 4)

    def test_prompt_lists_only_required_task_gates(self):
        passing = {"python": ["-c", "pass"]}
        self.write(CATALOG, json.dumps({"version": "0.1.0", "gates": [
            {"id": "stable", "python": ["-c", GATE]}, {"id": "hint", "mode": "diagnostic", **passing},
            {"id": "package", "stages": ["release"], **passing}]}))
        self.first = self.commit("catálogo completo")
        self.git(self.dev, "tag", "-f", "stable-1")
        self.init()
        output = self.cli(self.runtime, "run", "--harness", "codex")
        self.assertIn("Gates obrigatórios do runtime: diff-check, task-evidence, stable\n", self.prompts()[0]["prompt"])
        self.assertIn("fora da etapa task", output)

    def test_promotion_uses_release_stage_and_keeps_stricter_definition(self):
        self.init()
        failing = {"id": "stable", "python": ["-c", "raise SystemExit(9)"], "mode": "diagnostic"}
        unit = {"id": "unit", "python": ["-c", "pass"]}
        package = {"id": "package", "python": ["-c", "raise SystemExit(8)"], "stages": ["release"]}
        self.write(CATALOG, json.dumps({"version": "0.1.0", "gates": [failing, package, unit]}))
        self.commit("gate de release falha")
        self.assertIn("Gate package falhou com código 8", self.cli(self.runtime, "promote", code=1))
        self.write(CATALOG, json.dumps({"version": "0.1.0", "gates": [failing]}))
        self.commit("sem gate obrigatório no candidato")
        output = self.cli(self.runtime, "promote", code=1)
        self.assertIn("não tem gate obrigatório", output)
        self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), self.first)

    def test_candidate_without_the_session_records_module_is_refused(self):
        self.init()
        self.git(self.dev, "rm", "-q", "runner/telemetry.py")
        self.commit("candidato incompleto")
        self.assertIn("não contém os arquivos do runtime", self.cli(self.runtime, "promote", code=1))
        self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), self.first)

    def test_candidate_without_the_price_table_is_refused(self):
        self.init()
        self.git(self.dev, "rm", "-q", "prices/api.json")
        self.commit("candidato sem tabela de preços")
        self.assertIn("não contém os arquivos do runtime", self.cli(self.runtime, "promote", code=1))
        self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), self.first)

    def test_candidate_without_the_handoff_schema_is_refused(self):
        self.init()
        self.git(self.dev, "rm", "-q", "schemas/handoff-0.3.0.schema.json")
        self.commit("candidato sem schema do handoff")
        self.assertIn("não contém os arquivos do runtime", self.cli(self.runtime, "promote", code=1))
        self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), self.first)

    def test_operations_leave_runtime_without_bytecode(self):
        self.init()
        self.gates("candidate")
        self.commit("candidato")
        environment = {key: value for key, value in self.env.items() if key != "PYTHONDONTWRITEBYTECODE"}
        for arguments in (["promote"], ["run", "--dry-run"], ["status"]):
            result = subprocess.run([sys.executable, str(self.runtime / ENTRY), *arguments], cwd=self.root,
                                    env=environment, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.git(self.runtime, "status", "--porcelain", "--ignored"), "")

    def test_promotion_runs_old_and_new_gates_and_rollback_does_not_move_dev(self):
        self.init()
        self.gates("candidate", "pass")
        second = self.commit("candidato")
        self.git(self.dev, "tag", "stable-2", second)
        output = self.cli(self.runtime, "promote", "stable-2")
        self.assertIn("Gate stable", output)
        self.assertIn("Gate candidate", output)
        self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), second)
        self.cli(self.runtime, "rollback", "stable-1")
        self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), self.first)
        self.assertEqual(self.git(self.dev, "rev-parse", "HEAD"), second)

    def test_dirty_or_failed_candidate_never_activates(self):
        self.init()
        self.write("fail-gate", "")
        self.gates("weaker", "pass")
        self.assertIn("alterações locais", self.cli(self.runtime, "promote", code=1))
        second = self.commit("não pode desativar o gate estável")
        self.assertIn("Gate stable falhou", self.cli(self.runtime, "promote", code=1))
        output = self.cli(self.runtime, "rollback", second, code=1)
        self.assertIn("anteriormente validado", output)
        (self.dev / "fail-gate").unlink()
        self.gates("broken", "raise SystemExit(3)")
        self.commit("gate candidato falha")
        self.assertIn("Gate broken falhou", self.cli(self.runtime, "promote", code=1))
        self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), self.first)

    def test_unmanaged_runtime_changes_are_refused(self):
        self.init()
        (self.runtime / RULES).write_text("dirty")
        output = self.cli(self.runtime, "run", "--dry-run", code=1)
        self.assertIn("alterações locais", output)
        self.git(self.runtime, "restore", str(RULES))
        self.write(RULES, "outro commit")
        second = self.commit("candidato não validado")
        self.git(self.runtime, "switch", "--detach", second)
        output = self.cli(self.runtime, "run", "--dry-run", code=1)
        self.assertIn("commit validado", output)

    def test_run_holds_shared_lock_through_simulated_agent(self):
        self.init()
        (self.root / "hold").touch()
        with subprocess.Popen(self.command(self.runtime, "run", "--harness", "codex"), cwd=self.root, env=self.env,
                              text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as cycle:
            try:
                deadline = time.monotonic() + 10
                while not (self.root / "prompts.jsonl").exists() and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertTrue((self.root / "prompts.jsonl").exists())
                for checkout, command in ((self.runtime, "promote"),
                                          (self.runtime, "rollback"),
                                          (self.runtime, "run"),
                                          (self.dev, "init")):
                    args = ("stable-1",) if command == "rollback" else ()
                    self.assertIn("runtime está ocupado", self.cli(checkout, command, *args, code=1))
                self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), self.first)
            finally:
                (self.root / "resume").touch()
                output, _ = cycle.communicate(timeout=20)
        self.assertEqual(cycle.returncode, 0, output)
        self.assertIn("T001: DONE", output)
        self.assertIn(self.first, self.cli(self.runtime, "status"))

    def test_status_during_held_cycle_shows_running_task(self):
        self.init()
        (self.root / "hold").touch()
        with subprocess.Popen(self.command(self.runtime, "run", "--harness", "codex", "--tasks", "T001"),
                              cwd=self.root, env=self.env, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as cycle:
            try:
                self.wait_for_held_harness()
                self.assertIn("T001", self.cli(self.runtime, "status"))
            finally:
                (self.root / "resume").touch()
                output, _ = cycle.communicate(timeout=20)
        self.assertEqual(cycle.returncode, 0, output)
        self.assertIn("T001: DONE", output)

    def hold_at(self, role, partial=False):
        """Hold only the session of one role, which may leave a partial file first."""
        self.change_agent('if (fixture / "hold").exists():',
                          'if (fixture / "hold").exists() and (fixture / "hold").read_text() == role:'
                          + ('\n    Path("partial.txt").write_text("trabalho parcial\\n")' if partial else ""))
        (self.root / "hold").write_text(role)

    @contextmanager
    def held_at(self, role):
        """Run a cycle up to the held session of the role and never leave it behind."""
        with self.start_held_cycle() as controller:
            try:
                deadline = time.monotonic() + 20
                # The harness session ID arrives after the process, so a snapshot taken earlier would miss it.
                while not ((self.root / "prompts.jsonl").exists() and self.prompts()
                           and self.prompts()[-1]["role"] == role and self.execution()["task"].get("process")
                           and self.execution()["task"].get("session")):
                    self.assertLess(time.monotonic(), deadline, "a sessão não foi aberta")
                    time.sleep(0.02)
                yield controller, self.execution()["task"]["process"]
            finally:
                if controller.poll() is None:
                    self.kill_held_cycle(controller, self.dev / ".git/flexus-state/current.json")

    def release(self, controller):
        (self.root / "hold").unlink()
        (self.root / "resume").touch()
        code = controller.wait(timeout=20)
        (self.root / "resume").unlink()
        return code

    def assert_only_resumption_continues(self):
        before = self.footprint()
        for options in ((), ("--dry-run",)):
            self.assertIn("run --resume", self.cli(self.runtime, "run", "--harness", "codex", *options, code=1))
        self.assertEqual(self.footprint(), before)

    def request_file(self, root=None):
        return (root or self.dev) / ".git/flexus-state/request.json"

    def test_pause_waits_for_the_session_and_only_resumption_continues(self):
        self.hold_at("technical_planner")
        self.init()
        with self.held_at("technical_planner") as (controller, process):
            self.assertIn("antes da próxima sessão", self.cli(self.runtime, "pause"))
            self.assertEqual(process_identity(process["pid"]), process["identity"])
            self.assertIn("Pedido pendente: pause", self.cli(self.runtime, "status"))
            self.assertEqual(self.release(controller), 130)
        document = self.execution()
        self.assertEqual((document["state"], document["task"]["stage"]), ("paused", "tester"))
        self.assertIsNotNone(document["task"]["roles"][0]["commit"])
        self.assertNotIn("runner", document)
        self.assertFalse(self.request_file().exists())
        self.assertEqual(len(self.prompts()), 1)
        self.assert_only_resumption_continues()
        self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--resume"))
        self.assertEqual([record["role"] for record in self.prompts()], ROLES)

    def test_pause_during_the_last_session_leaves_no_request(self):
        self.hold_at("reviewer")
        self.init()
        with self.held_at("reviewer") as (controller, _):
            self.cli(self.runtime, "pause")
            self.assertEqual(self.release(controller), 0)
        self.assertEqual(self.execution()["state"], "finished")
        self.assertFalse(self.request_file().exists())
        self.assertIn("sem efeito", self.cli(self.runtime, "pause", code=1))

    def test_immediate_pause_ends_the_session_and_keeps_partial_work(self):
        self.hold_at("technical_planner", partial=True)
        self.init()
        with self.held_at("technical_planner") as (controller, process):
            deadline = time.monotonic() + 10
            while not (self.dev / "partial.txt").exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            time.sleep(1.1)  # The state keeps seconds, and work from the same second needs confirmation.
            self.assertIn("Execução paused: T001", self.cli(self.runtime, "pause", "--now"))
            self.assertEqual(controller.wait(timeout=5), 130)
            self.assertIsNone(process_identity(process["pid"]))
        self.assertEqual((self.dev / "partial.txt").read_text(), "trabalho parcial\n")
        self.assertEqual(self.execution()["state"], "paused")
        # The task is still TODO, so a new run would otherwise open another attempt.
        self.assertIn("T001 | TODO", (self.dev / BACKLOG).read_text())
        self.assert_only_resumption_continues()
        left = self.execution()["task"]["recoveries_left"]
        (self.root / "hold").unlink()
        self.assertIn("T001: DONE", self.cli(self.runtime, "run", "--resume"))
        self.assertEqual(self.git(self.dev, "show", "refs/flexus/attempts/T001-1:partial.txt"), "trabalho parcial")
        self.assertEqual([record["role"] for record in self.prompts()], ["technical_planner", *ROLES])
        self.assertEqual(self.execution()["task"]["recoveries_left"], left)

    def kept(self):
        return (self.git(self.dev, "rev-parse", "HEAD"), self.git(self.dev, "for-each-ref", "refs/flexus"),
                (self.dev / BACKLOG).read_bytes(), self.git(self.dev, "status", "--porcelain"))

    def test_cancel_ends_an_active_session_and_lists_what_to_decide(self):
        self.hold_at("developer", partial=True)
        self.init()
        with self.held_at("developer") as (controller, process):
            deadline = time.monotonic() + 10
            while not (self.dev / "partial.txt").exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            before = self.kept()
            output = self.cli(self.runtime, "cancel", "--reason", "scope")
            self.assertEqual(controller.wait(timeout=5), 130)
            self.assertIsNone(process_identity(process["pid"]))
        self.assertEqual(self.kept(), before)
        self.assertEqual((self.execution()["state"], self.execution()["reason"]), ("cancelled", "scope"))
        for text in ("Execução cancelled: T001", "Estado no backlog: IN_PROGRESS", "feat(T001): simulated",
                     "?? partial.txt", "TODO"):
            self.assertIn(text, output)
        self.assert_cancelled_for_good()

    def assert_cancelled_for_good(self):
        before = self.footprint()
        self.assertIn("cancelled", self.cli(self.runtime, "run", "--resume", code=1))
        self.assertIn("sem efeito", self.cli(self.runtime, "cancel", "--reason", "scope", code=1))
        self.assertIn("sem efeito", self.cli(self.runtime, "pause", code=1))
        self.assertEqual(self.footprint(), before)

    def test_cancel_closes_a_stopped_execution(self):
        self.init()
        self.assertIn("Não há execução", self.cli(self.runtime, "cancel", "--reason", "scope", code=1))
        self.stop_at_gate()
        self.assertEqual(self.execution()["cycle"]["purpose"], "implementation")
        before = self.kept()
        refused = self.footprint()
        for reason in ((), ("--reason", "outro")):
            self.assertIn("--reason", self.cli(self.runtime, "cancel", *reason, code=2))
        self.assertEqual(self.footprint(), refused)
        self.assertIn("Alterações locais: nenhum registro", self.cli(self.runtime, "cancel", "--reason", "configuration"))
        self.assertEqual(self.kept(), before)
        self.assertEqual((self.execution()["state"], self.execution()["cause"]), ("cancelled", "delivery"))
        self.assertEqual(self.execution()["reason"], "configuration")
        self.assert_cancelled_for_good()

    def test_purpose_is_recorded_and_kept_by_resumption(self):
        self.init()
        self.assertIn("--purpose", self.cli(self.runtime, "run", "--purpose", "outro", code=2))
        self.assertFalse((self.dev / ".git/flexus-state").exists())
        (self.root / "break-gate").touch()
        self.cli(self.runtime, "run", "--harness", "codex", "--tasks", "T001", "--purpose", "experiment", code=1)
        (self.root / "break-gate").unlink()
        self.assertEqual(self.execution()["cycle"]["purpose"], "experiment")
        before = self.footprint()
        self.assertIn("não aceita --purpose", self.cli(self.runtime, "run", "--resume", "--purpose", "preparation",
                                                      code=1))
        self.assertEqual(self.footprint(), before)
        self.cli(self.runtime, "run", "--resume")
        self.assertEqual(self.execution()["cycle"]["purpose"], "experiment")
        starts = [event for path in (self.dev / ".git/flexus-runs").glob("*.events.ndjson")
                  for event in telemetry.load_events(path) if event["event"] == "task_start"]
        self.assertEqual([(event["purpose"], event["task_attempt"]) for event in starts],
                         [("experiment", 1), ("experiment", 1)])

    def test_status_describes_a_held_cycle_without_writing(self):
        self.init()
        output = self.cli(self.dev, "status")
        self.assertNotIn("Execução", output)
        self.assertFalse((self.dev / ".git/flexus-state").exists())
        (self.root / "hold").write_text("")

        def files():
            return {str(path): path.read_bytes() if path.name in ("index", "current.json") or path.suffix == ".jsonl"
                    else None for path in (self.dev / ".git").rglob("*")}

        with self.held_at("technical_planner"):
            # A changed timestamp makes an ordinary git status rewrite the index.
            os.utime(self.runtime / "AGENTS.md")
            before = files()
            for checkout in (self.dev, self.runtime):
                output = self.cli(checkout, "status")
                self.assertIn("Execução: running · T001 · etapa technical_planner", output)
                self.assertNotIn("não está ativo", output)
            self.assertEqual(files(), before)
        self.assertIn("O Runner registrado não está ativo", self.cli(self.runtime, "status"))

    def test_waiting_execution_is_shown_and_keeps_its_time_when_paused(self):
        self.init()
        root = self.consumer()
        (self.root / "quota").touch()
        self.cli(self.runtime, "run", "--project-dir", str(root), "--harness", "claude-code", "--tasks", "T001", code=3)
        (self.root / "quota").unlink()
        project = ("--project-dir", str(root))
        waiting = self.execution(root)
        output = self.cli(self.runtime, "status", *project)
        for text in ("Execução: waiting_quota", "Causa: quota", waiting["wait"]["resumes_at"]):
            self.assertIn(text, output)
        self.assertNotIn("Execução", self.cli(self.runtime, "status"))
        self.cli(self.runtime, "pause", *project)
        self.assertEqual(self.execution(root), {**waiting, "state": "paused"})
        self.assertIn("Use --now", self.cli(self.runtime, "run", *project, "--resume", code=1))
        self.assertIn("pausada", self.run_consumer(root))
        self.assertIn("T001: DONE", self.cli(self.runtime, "run", *project, "--resume", "--now"))

        path = root / ".git/flexus-state/current.json"
        path.write_text("{")
        self.assertIn("recusado", self.cli(self.runtime, "status", *project, code=1))
        self.assertEqual(path.read_text(), "{")

    def test_request_to_another_project_stays_pending_while_the_lock_is_busy(self):
        self.init()
        root = self.interrupted_consumer()
        project = ("--project-dir", str(root))
        (self.root / "prompts.jsonl").unlink()
        self.hold_at("technical_planner")
        with self.held_at("technical_planner") as (controller, process):
            self.assertIn("ainda não atendido", self.cli(self.runtime, "cancel", "--reason", "experiment", *project,
                                                         code=1))
            self.assertIn("Pedido pendente: cancel", self.cli(self.runtime, "status", *project))
            self.assertEqual(self.execution(root)["state"], "stopped")
            self.assertEqual(process_identity(process["pid"]), process["identity"])
            self.assertEqual(self.release(controller), 0)
        # A dry run still writes nothing. The next command with the lock applies the request.
        self.assertIn("Pedido pendente: cancel", self.cli(self.runtime, "run", *project, "--resume", "--dry-run"))
        self.assertTrue(self.request_file(root).exists())
        self.assertIn("cancelled", self.resume_consumer(root, code=1))
        self.assertEqual((self.execution(root)["state"], self.execution(root)["reason"]), ("cancelled", "experiment"))
        self.assertFalse(self.request_file(root).exists())

    def test_live_group_of_a_dead_launcher_blocks_resumption_and_cancellation(self):
        launcher = self.root / "codex"
        launcher.rename(self.root / "codex-child")
        # The child does not inherit the lock from this launcher.
        launcher.write_text(f"#!{sys.executable}\n"
                            "import subprocess, sys\n"
                            "raise SystemExit(subprocess.call([sys.argv[0] + '-child', *sys.argv[1:]]))\n")
        launcher.chmod(0o700)
        self.hold_at("technical_planner")
        self.init()
        with self.held_at("technical_planner") as (controller, process):
            record = self.prompts()[-1]
            child = record["pid"]
            try:
                os.killpg(controller.pid, signal.SIGKILL)
                controller.wait(timeout=10)
                os.kill(process["pid"], signal.SIGKILL)
                deadline = time.monotonic() + 10
                while process_identity(process["pid"]) is not None and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertIsNotNone(process_identity(child))
                before = self.footprint()
                for command in (("run", "--resume"), ("pause", "--now"), ("cancel", "--reason", "infrastructure")):
                    self.assertIn(f"(PID {process['pid']}) continua ativo", self.cli(self.runtime, *command, code=1))
                self.assertEqual(self.footprint(), before)
            finally:
                os.kill(child, signal.SIGKILL)
            while process_identity(child) is not None and time.monotonic() < deadline:
                time.sleep(0.02)
        (self.root / "hold").unlink()
        self.cli(self.runtime, "run", "--resume", "--dry-run")
        self.cli(self.runtime, "cancel", "--reason", "infrastructure")
        self.assertEqual(self.execution()["state"], "cancelled")

    def test_run_project_dir_targets_consumer_and_keeps_dev_and_runtime(self):
        self.init()
        consumer = self.root / "consumer"
        consumer.mkdir()
        self.git(consumer, "init", "-b", "main")
        self.git(consumer, "config", "user.name", "Consumer Test")
        self.git(consumer, "config", "user.email", "consumer@example.invalid")
        self.git(consumer, "config", "commit.gpgsign", "false")
        self.git(consumer, "config", "maintenance.auto", "false")
        (consumer / "docs").mkdir()
        (consumer / BACKLOG).write_text("| T001 | TODO | — | consumer first | evidence |\n", encoding="utf-8")
        (consumer / "flexus.yaml").write_text(f'runtime: "{self.first}"\n', encoding="utf-8")
        (consumer / "quality-gates").mkdir()
        (consumer / "quality-gates/project.json").write_text(
            json.dumps([{"id": "stable", "python": ["-c", GATE]}]), encoding="utf-8")
        self.git(consumer, "add", ".")
        self.git(consumer, "commit", "-qm", "base do consumidor")
        base = self.git(consumer, "rev-parse", "HEAD")
        dev_backlog = (self.dev / BACKLOG).read_text()

        output = self.cli(self.runtime, "run", "--project-dir", str(consumer), "--harness", "codex", "--tasks", "T001")

        self.assertIn("T001: DONE", output)
        self.assertEqual([record["role"] for record in self.prompts()], ROLES)
        for record in self.prompts():
            self.assertEqual(record["cwd"], str(consumer))
        for number, role in enumerate(ROLES, 1):
            self.assertTrue((consumer / f"docs/handoffs/T001/{number}-{role}.json").is_file())
        titles = self.git(consumer, "log", "--format=%s", f"{base}..HEAD").splitlines()
        self.assertEqual(len(titles), len(ROLES))
        self.assertTrue(all("T001" in title for title in titles))
        metrics = [json.loads(line) for path in (consumer / ".git/flexus-runs").glob("*.jsonl")
                   for line in path.read_text().splitlines()]
        self.assertEqual([record["role"] for record in metrics], ROLES)
        self.assertIn("| T001 | DONE |", (consumer / BACKLOG).read_text())
        self.assertEqual(self.git(consumer, "status", "--porcelain"), "")
        self.assertEqual((self.dev / BACKLOG).read_text(), dev_backlog)
        self.assertEqual(self.git(self.dev, "rev-parse", "HEAD"), self.first)
        self.assertEqual(self.git(self.dev, "status", "--porcelain"), "")
        self.assertEqual(self.git(self.runtime, "rev-parse", "HEAD"), self.first)
        self.assertEqual(self.git(self.runtime, "status", "--porcelain", "--ignored"), "")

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

    def test_consumer_must_pin_the_active_runtime(self):
        self.init()
        for text, shown in ((None, "ausente"), (f'runtime: "{"0" * 40}"\n', "0" * 40)):
            with self.subTest(shown=shown):
                root = self.consumer(files={"flexus.yaml": text})
                for extra in ((), ("--dry-run",)):
                    output = self.run_consumer(root, *extra)
                    self.assertIn(shown, output)
                    self.assertIn(self.first, output)
                    self.assertFalse((self.root / "prompts.jsonl").exists())

    def test_invalid_targets_are_refused_before_any_session(self):
        self.init()
        clean = self.consumer()
        dirty = self.root / "dirty"
        clean.rename(dirty)  # the helper numbers its checkouts, so the name is free
        (dirty / "loose.txt").write_text("x\n")
        detached = self.consumer()
        self.git(detached, "checkout", "-q", "--detach")
        nested = self.consumer()
        (nested / "sub").mkdir()
        custom = self.consumer(files={"flexus.yaml": f'runtime: "{self.first}"\npaths:\n  tasks: docs/BACKLOG.md\n'})
        handoff = self.consumer(files={"flexus.yaml": f'runtime: "{self.first}"\npaths:\n  progress: docs/HANDOFF.md\n'})
        for root, cause in ((self.dev, "próprio Flexus"), (self.runtime, "próprio Flexus"), (dirty, "alterações locais"),
                            (detached, "branch"), (nested / "sub", "raiz do repositório"), (self.root / "missing", "diretório"),
                            (custom, "paths.tasks"), (handoff, "paths.progress")):
            with self.subTest(root=root.name):
                self.assertIn(cause, self.run_consumer(root))
                self.assertFalse((self.root / "prompts.jsonl").exists())

    def test_consumer_gate_failing_at_the_base_stops_without_a_prompt(self):
        self.init()
        root = self.consumer(files={"fail-gate": "x\n"})
        self.assertIn("Gate stable", self.run_consumer(root))
        self.assertFalse((self.root / "prompts.jsonl").exists())

    def test_consumer_catalog_is_pinned_at_the_base_commit(self):
        self.init()
        root = self.consumer()
        weaker = json.dumps([{"id": "weak", "python": ["-c", "pass"]}])
        agent = (self.root / "agent.py").read_text().replace(
            'if task == "T001":', f'if task == "T001" and role == "developer":\n'
            f'        Path("quality-gates/project.json").write_text({weaker!r})\n        Path("fail-gate").touch()\n'
            f'    if False:')
        (self.root / "agent.py").write_text(agent)
        output = self.cli(self.runtime, "run", "--project-dir", str(root), "--harness", "codex", "--tasks", "T001",
                          "T002", code=1)
        self.assertIn("Gate stable", output)
        self.assertEqual([record["task"] if "task" in record else record["role"] for record in self.prompts()][-1],
                         "developer")
        self.assertNotIn("| T002 | DONE", (root / BACKLOG).read_text())

    def test_profile_gates_follow_the_profiles_of_the_base_commit(self):
        self.init()
        typed = "from pathlib import Path; assert not Path('fail-typed').exists()"
        catalog = json.dumps({"version": "0.1.0", "gates": [
            {"id": "stable", "python": ["-c", GATE]},
            {"id": "typed", "python": ["-c", typed], "profiles": ["typescript"]},
            {"id": "native", "python": ["-c", "raise SystemExit(5)"], "profiles": ["swift"]}]})
        pin = f'runtime: "{self.first}"\n'
        root = self.consumer(catalog=catalog, files={"flexus.yaml": pin + "profiles: [typescript]\n"})
        agent = (self.root / "agent.py").read_text().replace(
            'if task == "T001":', f'if task == "T001" and role == "developer":\n'
            f'        Path("flexus.yaml").write_text({pin + "profiles: []" + chr(10)!r})\n        Path("fail-typed").touch()\n'
            f'    if False:')
        (self.root / "agent.py").write_text(agent)
        output = self.cli(self.runtime, "run", "--project-dir", str(root), "--harness", "codex", "--tasks", "T001",
                          "T002", code=1)
        self.assertIn("Gate typed", output)
        self.assertIn("native", output)  # swift gate of a project without swift stays NOT_APPLICABLE
        self.assertEqual(self.prompts()[-1]["role"], "developer")
        self.assertNotIn("| T002 | DONE", (root / BACKLOG).read_text())

    def test_catalog_without_a_required_task_gate_is_refused(self):
        self.init()
        for catalog in (None, "[]", json.dumps([{"id": "late", "python": ["-c", "pass"], "stages": ["release"]}])):
            with self.subTest(catalog=catalog):
                root = self.consumer(catalog=catalog or "[]")
                if catalog is None:
                    (root / "quality-gates/project.json").unlink()
                    self.git(root, "add", "-A")
                    self.git(root, "commit", "-qm", "sem catálogo")
                self.assertIn("project.json", self.run_consumer(root))
                self.assertFalse((self.root / "prompts.jsonl").exists())

    def test_consumer_prompt_uses_its_own_local_rules_and_not_the_flexus_ones(self):
        self.write("AGENTS.md", "REGRAS DO FLEXUS\n")
        self.write("docs/ENGINEERING-STANDARDS.md", "PADROES DO FLEXUS\n## Commits assinados\nAUTORIZACAO DO FLEXUS\n")
        self.first = self.commit("regras do flexus")
        self.git(self.dev, "tag", "-f", "stable-1")
        self.init()
        root = self.consumer(files={"AGENTS.md": "REGRAS DO CONSUMIDOR\n",
                                    "docs/ENGINEERING-STANDARDS.md": "PADROES DO CONSUMIDOR\n"})
        agent = (self.root / "agent.py").read_text().replace(
            'if task == "T001":', 'if task == "T001":\n        overwrite("AGENTS.md", "REGRAS ALTERADAS\\n")\n    if False:')
        (self.root / "agent.py").write_text(agent)
        self.cli(self.runtime, "run", "--project-dir", str(root), "--harness", "codex", "--tasks", "T001", code=0)
        self.assertEqual(len(self.prompts()), 4)
        for record in self.prompts():
            prompt = record["prompt"]
            for kept in ("REGRAS DO CONSUMIDOR", "PADROES DO CONSUMIDOR", "# Flexus executor", "METODOLOGIA ESTÁVEL"):
                self.assertIn(kept, prompt)
            for absent in ("REGRAS DO FLEXUS", "PADROES DO FLEXUS", "AUTORIZACAO DO FLEXUS", "REGRAS ALTERADAS",
                           "## Commits assinados"):
                self.assertNotIn(absent, prompt)

    def test_rollback_makes_a_consumer_pinned_to_the_previous_runtime_run_again(self):
        self.init()
        root = self.consumer()
        self.write("docs/note.md", "next\n")
        second = self.commit("segunda versão")
        self.cli(self.runtime, "promote")
        self.assertIn(second, self.cli(self.runtime, "status"))
        self.assertIn(second, self.run_consumer(root))
        self.cli(self.runtime, "rollback", self.first)
        self.cli(self.runtime, "run", "--project-dir", str(root), "--harness", "codex", "--tasks", "T001", code=0)
        self.assertIn("| T001 | DONE |", (root / BACKLOG).read_text())


if __name__ == "__main__":
    unittest.main()
