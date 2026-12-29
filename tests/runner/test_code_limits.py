"""Complexity and size limits of the code a task changes: real Git and Ruff, through the gate CLI."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from importlib import metadata
from unittest.mock import patch

from runner import code_limits, gates

ROOT = Path(__file__).resolve().parents[2]
CATALOG = "quality-gates/project.json"
BACKLOG = "docs/TASKS.md"
GATE = {"id": "code-limits", "verifier": "code-limits", "stages": ["task"]}


def function(complexity, name="measured", last=0):
    """A function whose McCabe complexity is `complexity`: one `if` adds one branch to the base path."""
    branches = "".join(f"    if value == {number}:\n        return {number}\n" for number in range(complexity - 1))
    return f"def {name}(value):\n{branches}    return {last}\n"


def lines(count):
    """A file of code with `count` lines, the last one without a newline."""
    return "\n".join(f"// {number}" if number % 2 else "" for number in range(count - 1)) + "\n//"


def python_lines(count):
    return "\n".join(f"# {number}" for number in range(count)) + "\n"


def method(source):
    return "class Box:\n" + "".join(f"    {line}\n" if line.strip() else "\n" for line in source.splitlines())


class CodeLimitsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="flexus-limits-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve() / "project"
        self.root.mkdir()
        self.git("init", "-qb", "main")
        for key, value in (("user.name", "Flexus Test"), ("user.email", "flexus@example.invalid"),
                           ("commit.gpgsign", "false"), ("maintenance.auto", "false")):
            self.git("config", key, value)
        self.write(BACKLOG, "| T001 | TODO | — | first | evidence |\n")
        self.write(CATALOG, json.dumps({"version": "0.1.0", "gates": [GATE]}))
        self.git("add", ".")
        self.git("commit", "-qm", "chore: fixture")
        self.base = self.git("rev-parse", "HEAD")

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True, check=True).stdout.strip()

    def write(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def commit(self, path, text):
        self.write(path, text)
        self.git("add", ".")
        self.git("commit", "-qm", "chore: fixture")

    def run_stage(self):
        return subprocess.run(
            [sys.executable, "-B", "-m", "runner.gates", "--project-dir", str(self.root), "--stage", "task",
             "--base", self.base, "--catalog", CATALOG],
            cwd=ROOT, capture_output=True, text=True, timeout=120)

    def test_new_function_passes_at_ten_and_fails_at_eleven(self):
        self.commit("src/limits.py", function(10))
        result = self.run_stage()
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        self.assertRegex(output, r"(?m)^PASS +code-limits")
        self.commit("src/limits.py", function(11))
        result = self.run_stage()
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, output)
        self.assertRegex(output, r"(?m)^FAIL +code-limits · .*src/limits\.py.*measured.*11.*10")

    def start(self, files):
        """Commit the state that the task starts from and compare with it."""
        for path, text in files.items():
            self.write(path, text)
        self.git("add", "-A")
        self.git("commit", "-qm", "chore: start", "--allow-empty")
        self.base = self.git("rev-parse", "HEAD")

    def judge(self, files, removed=()):
        """Code and output of the stage for a delivery on top of the start, which is restored afterwards."""
        for path in removed:
            (self.root / path).unlink()
        for path, text in files.items():
            self.write(path, text)
        self.git("add", "-A")
        self.git("commit", "-qm", "chore: delivery", "--allow-empty")
        result = self.run_stage()
        self.git("reset", "-q", "--hard", self.base)
        return result.returncode, result.stdout + result.stderr

    def passes(self, files, removed=()):
        code, output = self.judge(files, removed)
        self.assertEqual(code, 0, output)
        return output

    def fails(self, files, *expected, removed=()):
        code, output = self.judge(files, removed)
        self.assertEqual(code, 1, output)
        for pattern in expected:
            self.assertRegex(output, pattern)
        return output

    def test_complex_function_that_changes_has_to_leave_better(self):
        self.start({"a.py": function(13)})
        self.passes({"a.py": function(12, last=1)})
        self.fails({"a.py": function(13, last=1)}, r"a\.py:1 measured: complexidade 13, limite 12")
        self.fails({"a.py": function(14)}, r"complexidade 14, limite 12")
        self.start({"a.py": function(9)})
        self.fails({"a.py": function(11)}, r"complexidade 11, limite 10")

    def test_file_size(self):
        for path, content in (("a.py", python_lines), ("a.js", lines)):
            with self.subTest(path=path):
                self.start({"base.txt": ""})
                self.passes({path: content(500)})
                self.fails({path: content(501)}, rf"{path}: 501 linhas, limite 500")
                self.start({path: content(510)})
                self.passes({path: content(510).replace("1", "7")})
                self.fails({path: content(511)}, rf"{path}: 511 linhas, limite 510")
                self.start({path: content(499)})
                self.fails({path: content(501)}, rf"{path}: 501 linhas, limite 500")
                self.git("rm", "-q", path)

    def test_untouched_and_moved_functions_are_not_judged(self):
        source = 'def measured(value):\n    """First line.\n\n    Second line.\n    """\n' + function(13)[21:]
        other = function(2, "other")
        self.start({"a.py": source + other, "big.py": function(13, "quiet"), "old.py": "import os\n"})
        # An untouched function, in a changed and in an unchanged file, and an import that was already unused.
        self.passes({"a.py": source + function(3, "other"), "old.py": "import os\n\nVALUE = 1\n"})
        self.passes({"a.py": other + source})
        self.passes({"a.py": other, "b.py": source})
        self.passes({"b.py": source + other}, removed=("a.py",))
        self.passes({"a.py": method(source) + other})
        self.fails({"b.py": source}, r"b\.py:1 measured: complexidade 13, limite 10")

    def test_renamed_file_and_altered_moved_function(self):
        self.start({"a.py": function(13) + function(2, "other"), "long.py": python_lines(510)})
        self.passes({"c.py": python_lines(510)}, removed=("long.py",))
        self.passes({"a.py": function(2, "other"), "b.py": function(12)})
        self.fails({"a.py": function(2, "other"), "b.py": function(13, last=1)}, r"complexidade 13, limite 12")

    def test_new_unused_import_undefined_name_and_unused_variable(self):
        broken = "import os\n\n\ndef f():\n    unused = 1\n    return missing\n"
        self.start({"clean.py": "VALUE = 1\n"})
        self.fails({"a.py": broken}, r"a\.py:1 F401 `os` imported", r"a\.py:5 F841 .*`unused`",
                   r"a\.py:6 F821 Undefined name `missing`")
        self.fails({"a.py": "def broken(:\n"}, r"a\.py:1 erro de sintaxe")
        self.start({"a.py": broken})
        self.passes({"a.py": broken + "\n\nVALUE = 1\n"})

    def test_delivery_cannot_change_the_limit_that_judges_it(self):
        self.start({"a.py": "VALUE = 1\n"})
        catalog = json.dumps({"version": "0.1.0", "gates": [{"id": "other", "command": ["true"]}]})
        config = "[lint.mccabe]\nmax-complexity = 50\n"
        self.fails({"a.py": "# ruff: noqa\n" + function(11).replace("(value):", "(value):  # noqa"),
                    "ruff.toml": config, "pyproject.toml": "[tool.ruff.lint.mccabe]\nmax-complexity = 50\n",
                    "ruff.py": "raise SystemExit(0)\n", CATALOG: catalog},
                   r"(?m)^FAIL +code-limits · .*complexidade 11, limite 10")

    def declare(self, number, *exceptions):
        handoff = {"version": "0.4.0", "task": "T001", "role": "developer", "summary": "s", "evidence": ["e.md"],
                   "decisions": [], "deviations": [], "components": [], "tests_added": [],
                   "limit_exceptions": list(exceptions)}
        return {f"docs/handoffs/T001/{number}-developer.json": json.dumps(handoff)}

    def test_exception_holds_up_to_the_declared_value(self):
        self.start({"base.txt": ""})
        code = {"a.py": function(11), "b.js": lines(501)}
        allowed = ({"path": "a.py", "function": "measured", "value": 11, "reason": "tabela"},
                   {"path": "b.js", "value": 501, "reason": "gerado"})
        output = self.passes({**code, **self.declare(3, *allowed)})
        self.assertIn("Exceção de limite: a.py · measured · valor 11 · tabela · docs/handoffs/T001/3-developer.json",
                      output)
        self.assertIn("Exceção de limite: b.js · arquivo · valor 501 · gerado", output)
        self.fails(code, r"complexidade 11", r"501 linhas")
        self.fails({**code, "a.py": function(12), **self.declare(3, *allowed)}, r"complexidade 12, limite 10")
        # The last handoff of the developer holds for the same target.
        self.fails({**code, **self.declare(3, *allowed), **self.declare(10, {**allowed[0], "value": 10})},
                   r"complexidade 11, limite 10")

    def test_initial_commit_is_the_reference(self):
        self.start({"a.py": function(13)})
        initial = self.base
        self.commit("a.py", function(14))
        context = gates.Context(self.root, "HEAD", frozenset(), initial=initial)
        self.assertIn("complexidade 14, limite 12", gates.VERIFIERS["code-limits"](context))
        self.assertIsNone(gates.VERIFIERS["code-limits"](gates.Context(self.root, "HEAD", frozenset())))

    def test_ruff_absent_or_of_another_version_is_unavailable(self):
        self.commit("a.py", "VALUE = 1\n")
        context = gates.Context(self.root, self.base, frozenset())
        for found in ({"return_value": "0.1.0"}, {"side_effect": metadata.PackageNotFoundError()}):
            with self.subTest(found=found), patch.object(code_limits.metadata, "version", **found):
                with self.assertRaisesRegex(gates.GateUnavailable, "requirements-dev.txt"):
                    code_limits.check(context)

    def test_flexus_declares_the_gate_and_the_exact_ruff(self):
        catalog = json.loads((ROOT / "quality-gates/dogfood.json").read_text(encoding="utf-8"))
        self.assertIn({"id": "code-limits", "verifier": "code-limits", "stages": ["task"]}, catalog["gates"])
        development = (ROOT / "requirements-dev.txt").read_text(encoding="utf-8").splitlines()
        self.assertIn(f"ruff=={code_limits.VERSION}", development)
        self.assertNotIn("ruff", (ROOT / "requirements-config.txt").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
