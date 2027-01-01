"""The tests of tests/worktrees wait for the event they prove, never for a fixed time (T104 C1).

A literal timeout, a wait with a number or a clock plus a number is a limit that a loaded machine can exceed. The search
is static, over the syntax tree of the suite; it does not see the limits that a fixture writes as a range of attempts.
"""
import ast
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from runner.gates import gates

CHECKOUT = Path(__file__).resolve().parents[2]
SUITE = CHECKOUT / "tests/worktrees"


# Temporary cases of WorktreeCase whose process never answers, with the limit reduced.
HANGING = """import os, subprocess, sys
from pathlib import Path
import worktree_case

worktree_case.HANG_SECONDS = 1
SILENT = [sys.executable, "-c", "import time; time.sleep(60)"]


class Hanging(worktree_case.WorktreeCase):
    def setUp(self):
        self.root, self.env = Path.cwd(), dict(os.environ)

    def command(self, checkout, *args):
        return SILENT

    def test_cli(self):
        self.cli(self.root)

    def test_until(self):
        self.until(lambda: False, "o evento nunca acontece")

    def test_ended(self):
        process = subprocess.Popen(SILENT)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        self.ended(process, 0)
"""


def numeric(node):
    return isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool)


def clock(node):
    return isinstance(node, ast.Call) and (
        (isinstance(node.func, ast.Attribute) and node.func.attr == "monotonic")
        or (isinstance(node.func, ast.Name) and node.func.id == "monotonic"))


def fixed_waits(source):
    """Lines with a fixed time: a timeout keyword, a wait with a number, or a clock plus a number."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call):
            if any(keyword.arg == "timeout" and numeric(keyword.value) for keyword in node.keywords):
                found.append(node.lineno)
            if isinstance(node.func, ast.Attribute) and node.func.attr == "wait" and node.args and numeric(node.args[0]):
                found.append(node.lineno)
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            sides = (node.left, node.right)
            if any(clock(side) for side in sides) and any(numeric(side) for side in sides):
                found.append(node.lineno)
    return sorted(found)


class WaitTests(unittest.TestCase):
    def test_each_forbidden_form_is_found_and_the_named_limit_is_not(self):
        forms = "\n".join([
            "subprocess.run(command, timeout=20)",
            "process.wait(5)",
            "process.communicate(timeout=10)",
            "deadline = time.monotonic() + 30",
        ])
        self.assertEqual(fixed_waits(forms), [1, 2, 3, 4])
        named = "\n".join([
            "process.wait(timeout=HANG_SECONDS)",
            "deadline = time.monotonic() + HANG_SECONDS",
            "process.wait()",
        ])
        self.assertEqual(fixed_waits(named), [])

    def test_no_test_of_the_worktrees_waits_for_a_fixed_time(self):
        found = [f"{path.relative_to(CHECKOUT).as_posix()}:{line}"
                 for path in sorted(SUITE.glob("*.py"))
                 for line in fixed_waits(path.read_text(encoding="utf-8"))]
        self.assertEqual(found, [])

    def test_a_real_hang_still_fails_with_the_name_of_the_test(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "hanging.py").write_text(HANGING, encoding="utf-8")
            env = dict(os.environ, PYTHONPATH=os.pathsep.join([folder, str(CHECKOUT), str(SUITE)]))
            result = subprocess.run([sys.executable, "-B", "-m", "unittest", "hanging"], cwd=folder, env=env,
                                    capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 1, result.stderr)
        failed = gates.failed_tests(result.stderr)
        self.assertEqual(sorted(name.split()[0] for name in failed), ["test_cli", "test_ended", "test_until"],
                         result.stderr)


if __name__ == "__main__":
    unittest.main()
