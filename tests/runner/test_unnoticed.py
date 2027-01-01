"""Changes that no test notices: real Git, real processes and the CLI of runner.unnoticed, in a temporary repository."""
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from runner import unnoticed
from runner.gates import mutations
from runner.machine import limits

ROOT = Path(__file__).resolve().parents[2]
HANG_SECONDS = 120
SUMMARY = re.compile(r"testadas: (\d+) · notadas: (\d+) · não notadas: (\d+) · deixadas de fora: (\d+)")
WAITING = re.compile(r"(?i)espera|aguard")
PRODUCT = """def total(values):
    return sum(values)


def label(value):
    return "item " + str(value)
"""
# Line 2 is changed in a way that a test notices, and line 6 in a way that no test notices.
CHANGED = PRODUCT.replace("return sum(values)", "return sum(values) + 0").replace("str(value)", 'str(value) + "!"')
TESTS = """import unittest

from product import label, total


class TotalTests(unittest.TestCase):
    def test_total(self):
        self.assertEqual(total([1, 2]), 3)

    def test_label_runs(self):
        label(1)
"""


class UnnoticedTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="flexus-unnoticed-")
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name).resolve()
        self.root = base / "project"
        self.scratch = base / "scratch"
        self.outside = base / "outside"
        for path in (self.root, self.scratch, self.outside):
            path.mkdir()
        self.git("init", "-qb", "main")
        for key, value in (("user.name", "Flexus Test"), ("user.email", "flexus@example.invalid"),
                           ("commit.gpgsign", "false")):
            self.git("config", key, value)
        self.write("product.py", PRODUCT)
        self.write("tests/test_product.py", TESTS)
        self.write("README.md", "# Produto\n")
        self.git("add", ".")
        self.git("commit", "-qm", "chore: fixture")
        self.base = self.git("rev-parse", "HEAD")

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True, check=True).stdout.strip()

    def write(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def commit(self, files):
        for path, text in files.items():
            self.write(path, text)
        self.git("add", ".")
        self.git("commit", "-qm", "feat(T001): delivery")

    def command(self, *arguments):
        return [sys.executable, "-B", "-m", "runner.unnoticed", *arguments, "--project-dir", str(self.root)]

    def environment(self):
        """The temporary directory of the CLI is private, so a leftover shows up in it."""
        environment = dict(os.environ)
        environment["TMPDIR"] = str(self.scratch)
        return environment

    def run_cli(self, *arguments, code=0):
        result = subprocess.run(self.command(*arguments), cwd=ROOT, capture_output=True, text=True,
                                timeout=HANG_SECONDS, env=self.environment())
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, code, output)
        return output

    def summary(self, output):
        """Tested, noticed, not noticed and left out, from the summary line."""
        match = SUMMARY.search(output)
        self.assertIsNotNone(match, output)
        return tuple(int(number) for number in match.groups())

    def snapshot(self):
        """Head, refs, status, index and bytes of every file outside .git."""
        files = {path.relative_to(self.root).as_posix(): path.read_bytes()
                 for path in self.root.rglob("*")
                 if path.is_file() and ".git" not in path.relative_to(self.root).parts}
        return (self.git("rev-parse", "HEAD"), self.git("for-each-ref"), self.git("status", "--porcelain=v1", "--ignored"),
                (self.root / ".git" / "index").read_bytes(), files)

    def until(self, condition, message):
        """Wait for an event; the limit only stops a hang."""
        deadline = time.monotonic() + HANG_SECONDS
        while not condition():
            if time.monotonic() > deadline:
                self.fail(f"tempo esgotado: {message}")
            time.sleep(0.05)

    def test_only_changed_python_lines_are_tested(self):
        """C1: the lines that the task adds or changes in Python code, and nothing from tests, docs or old lines."""
        self.commit({"product.py": CHANGED, "tests/test_product.py": TESTS + "# revisado\n",
                     "README.md": "# Produto novo\n"})
        output = self.run_cli("--base", self.base)
        self.assertEqual(self.summary(output), (2, 1, 1, 0), output)
        self.assertIn("product.py:6", output)
        self.assertNotIn("product.py:2", output)
        self.assertNotIn("README.md", output)
        self.assertNotIn("test_product.py:", output)

    def test_summary_names_the_reason_for_a_line_no_test_runs(self):
        """C2: a line that no test executes is left out, with the reason in the output."""
        self.commit({"product.py": PRODUCT + "\n\ndef spare(value):\n    return value\n"})
        output = self.run_cli("--base", self.base)
        self.assertEqual(self.summary(output), (0, 0, 0, 1), output)
        self.assertIn("nenhum teste ligado", output)

    def test_file_argument_tests_every_line_of_that_file_only(self):
        """C5: with a file and no --base, every line of that file is tested and no line of another file."""
        self.commit({"other.py": "def other():\n    return 1\n"})
        output = self.run_cli("product.py")
        self.assertEqual(self.summary(output), (2, 1, 1, 0), output)
        self.assertIn("product.py:6", output)
        self.assertNotIn("other.py", output)

    def test_checkout_and_git_stay_the_same_and_leave_nothing_behind(self):
        """C4: head, refs, status, index and file bytes are equal before and after, with no temporary file left."""
        self.commit({"product.py": CHANGED})
        before = self.snapshot()
        self.run_cli("--base", self.base)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_waits_for_the_gate_slot_and_runs_after_it_is_released(self):
        """C6: while the only gate slot is taken, the CLI says it waits and tests nothing until the slot is freed."""
        self.commit({"product.py": CHANGED})
        descriptor, _ = limits.occupy(self.root / ".git", limits.GATES, wait=False)
        output_file = self.outside / "output.txt"
        with output_file.open("w") as output:
            process = subprocess.Popen(self.command("--base", self.base), cwd=ROOT, stdout=output,
                                       stderr=subprocess.STDOUT, env=self.environment(), start_new_session=True)
        try:
            self.until(lambda: process.poll() is not None or WAITING.search(output_file.read_text(encoding="utf-8")),
                       "a espera da vez")
            self.assertIsNone(process.poll(), output_file.read_text(encoding="utf-8"))
            os.close(descriptor)
            descriptor = None
            self.assertEqual(process.wait(timeout=HANG_SECONDS), 0, output_file.read_text(encoding="utf-8"))
        finally:
            if descriptor is not None:
                os.close(descriptor)
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
        self.assertEqual(self.summary(output_file.read_text(encoding="utf-8")), (2, 1, 1, 0))

    def test_sigterm_while_waiting_leaves_no_process_and_no_file(self):
        """C4: an interruption by SIGTERM ends the CLI and its group, and leaves no temporary directory."""
        self.commit({"product.py": CHANGED})
        before = self.snapshot()
        descriptor, _ = limits.occupy(self.root / ".git", limits.GATES, wait=False)
        output_file = self.outside / "output.txt"
        with output_file.open("w") as output:
            process = subprocess.Popen(self.command("--base", self.base), cwd=ROOT, stdout=output,
                                       stderr=subprocess.STDOUT, env=self.environment(), start_new_session=True)
        try:
            self.until(lambda: process.poll() is not None or WAITING.search(output_file.read_text(encoding="utf-8")),
                       "a espera da vez")
            self.assertIsNone(process.poll(), output_file.read_text(encoding="utf-8"))
            process.send_signal(signal.SIGTERM)
            process.wait(timeout=HANG_SECONDS)
        finally:
            os.close(descriptor)
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
        with self.assertRaises(ProcessLookupError):
            os.killpg(process.pid, 0)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(list(self.scratch.iterdir()), [])

    def search(self):
        finder = unnoticed.Finder(self.root, lambda stage, commit: None)
        return "\n".join(finder.search(self.base, self.git("rev-parse", "HEAD")))

    def test_the_limit_of_quantity_leaves_the_rest_out(self):
        """C1 and C2: changes above the limit are not tested, and the summary says why."""
        self.commit({"product.py": CHANGED})
        with patch.object(unnoticed, "MUTATIONS", 1):
            output = self.search()
        self.assertEqual(self.summary(output)[::3], (1, 1), output)
        self.assertIn("quantidade 1", output)

    def test_the_limit_of_time_leaves_the_rest_out(self):
        """C1 and C2: after the total time no change starts, and the summary says why."""
        self.commit({"product.py": CHANGED})

        def late(copies, plans, deadline, outcome):
            run(copies, plans, 0, outcome)

        run = unnoticed._run
        with patch.object(unnoticed, "_run", late):
            output = self.search()
        self.assertEqual(self.summary(output), (0, 0, 0, 2), output)
        self.assertIn("tempo 2", output)

    def test_modules_of_the_same_name_run_apart(self):
        """C2: two linked modules named alike do not make a change that no test notices count as noticed."""
        for folder in ("a", "b"):
            self.write(f"tests/{folder}/test_product.py", TESTS)
        self.git("add", ".")
        self.git("commit", "-qm", "test: homonyms")
        self.base = self.git("rev-parse", "HEAD")
        self.commit({"product.py": CHANGED})
        output = self.search()
        self.assertEqual(self.summary(output), (2, 1, 1, 0), output)
        self.assertIn("Não notada: product.py:6", output)

    def test_a_run_that_ends_without_a_result_is_left_out(self):
        """C2: a change that ends the process is neither noticed nor unnoticed, and the output says where."""
        self.write("guard.py", "import os\n")
        self.write("tests/test_guard.py", "import unittest\n\nfrom guard import check\n\n\n"
                   "class GuardTests(unittest.TestCase):\n    def test_check(self):\n        check(1)\n")
        self.git("add", ".")
        self.git("commit", "-qm", "test: guard")
        self.commit({"guard.py": "import os\n\n\ndef check(value):\n    if value != 1:\n        os._exit(0)\n"})
        self.base = self.git("rev-parse", "HEAD~1")
        output = self.search()
        self.assertIn("execução sem resultado 1", output)
        self.assertIn("Sem resultado da execução: guard.py:5", output)

    def test_the_change_is_shown_on_a_continuation_line_and_after_the_cut(self):
        """C3: the two sides show what was replaced, also far from the start of the line or of the statement."""
        long = "x" * 100
        source = f"def f(run, v):\n    run(v,\n        1)\n    return ['{long}', v == 1]\n"
        first, second = mutations.mutations("m.py", source.encode(), {3, 4})
        self.assertEqual(unnoticed._sides(first.before, first.after), ("run(v, 1)", "pass"))
        before, after = unnoticed._sides(second.before, second.after)
        self.assertNotEqual(before, after)
        long_compare = mutations.mutations("m.py", f"y = ('{long}', a == 1)\n".encode(), {1})[0]
        before, after = unnoticed._sides(long_compare.before, long_compare.after)
        self.assertIn("a == 1", before)
        self.assertIn("a != 1", after)

    def loop(self):
        """A delivery with one change that never ends, in a test that starts a process and records its ID."""
        child = self.outside / "child"
        self.write("loop.py", "def drain(items):\n    return items\n")
        self.write("tests/test_loop.py", f"""import subprocess
import sys
import unittest

from loop import drain


class LoopTests(unittest.TestCase):
    def test_drain(self):
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep({HANG_SECONDS})"])
        with open({str(child)!r}, "a") as output:
            output.write(f"{{child.pid}}\\n")
        items = [1]
        drain(items)
        self.assertEqual(items, [])
        child.kill()
        child.wait()
""")
        self.git("add", ".")
        self.git("commit", "-qm", "test: loop")
        self.base = self.git("rev-parse", "HEAD")
        self.commit({"loop.py": "def drain(items):\n    while items:\n        items.pop()\n"})
        return child

    def assert_gone(self, child):
        for pid in (int(line) for line in child.read_text().split()):
            self.until(lambda: not self.alive(pid), f"o processo {pid} continua")

    def test_a_change_that_never_ends_is_killed_with_what_it_started(self):
        """C4: the change that loops counts as noticed, and its process and the child of the test are gone."""
        child = self.loop()
        # The call that empties the list becomes pass, on a line whose loop then never ends.
        with patch.object(unnoticed, "FLOOR_SECONDS", 2), patch.object(unnoticed, "FACTOR", 0):
            output = self.search()
        self.assertEqual(self.summary(output), (1, 1, 0, 0), output)
        self.assertIn("estourar o tempo da alteração: 1", output)
        self.assertEqual(len(child.read_text().split()), 2, "a rodada com rastreio e a da alteração")
        # The first child was killed by its test or with its group, the second only with the group.
        self.assert_gone(child)

    def test_sigterm_during_a_change_leaves_no_process_and_no_file(self):
        """C4: an interruption while a change runs ends its processes and removes the copies."""
        child = self.loop()
        before = self.snapshot()
        output_file = self.outside / "output.txt"
        with output_file.open("w") as output:
            process = subprocess.Popen(self.command("--base", self.base), cwd=ROOT, stdout=output,
                                       stderr=subprocess.STDOUT, env=self.environment(), start_new_session=True)
        try:
            self.until(lambda: process.poll() is not None or (child.exists() and len(child.read_text().split()) == 2),
                       "a alteração em execução")
            self.assertIsNone(process.poll(), output_file.read_text(encoding="utf-8"))
            process.send_signal(signal.SIGTERM)
            self.assertEqual(process.wait(timeout=HANG_SECONDS), 130, output_file.read_text(encoding="utf-8"))
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
        self.assert_gone(child)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(list(self.scratch.iterdir()), [])

    @staticmethod
    def alive(pid):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        return True


class MutationTests(unittest.TestCase):
    def changed(self, line):
        found = mutations.mutations("m.py", f"def f(a, b, c):\n    {line}\n".encode(), {2})
        return found[0].after if found else None

    def test_one_change_of_each_kind(self):
        for line, expected in (
            ("x = a == b", "x = a != b"), ("x = a != b", "x = a == b"), ("x = a < b < c", "x = a <= b < c"),
            ("x = a >= b", "x = a > b"), ('x = "é<" and a > b', 'x = "é<" and a >= b'),
            ("x = a in b", "x = a not in b"), ("x = a not  in b", "x = a in b"), ("x = a is not b", "x = a is b"),
            ("x = a and b", "x = a or b"), ("x = a or b", "x = a and b"), ("x = not a", "x = a"),
            ("a.run(b)", "pass"), ("return a", "return None"), ("return(a)", "return(None)"), ("return(a, b)", "return None"),
            ("x = True", "x = False"), ("return a == b", "return a != b"),
        ):
            with self.subTest(line=line):
                self.assertEqual(self.changed(line), expected)

    def test_lines_without_a_change(self):
        for line in ("x = 1  # a == b", 'x = "a == b"', 'x = f"{a == b}"', "return None", "return", "x = a + b"):
            with self.subTest(line=line):
                self.assertIsNone(self.changed(line))
        self.assertEqual(mutations.mutations("m.py", b'if __name__ == "__main__":\n    x = 1\n', {1}), [])
        self.assertEqual(mutations.mutations("m.py", b"def (:\n", {1}), [])

    def test_the_operator_of_a_later_line_of_an_expression_is_changed_there(self):
        found = mutations.mutations("m.py", b"x = (a\n     and b)\n", {2})
        self.assertEqual([(item.line, item.after, list(item.span)) for item in found], [(2, "or b)", [1, 2])])


if __name__ == "__main__":
    unittest.main()
