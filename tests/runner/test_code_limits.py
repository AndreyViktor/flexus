"""Complexity and size limits of the code a task changes: real Git and Ruff, through the gate CLI."""
import json
import unittest
from importlib import metadata
from unittest.mock import patch

from code_case import CATALOG, ROOT, CodeCase

from runner.gates import code_limits, gates


def function(complexity, name="measured", last=0):
    """A function whose McCabe complexity is `complexity`: one `if` adds one branch to the base path."""
    branches = "".join(f"    if value == {number}:\n        return {number}\n" for number in range(complexity - 1))
    return f"def {name}(value):\n{branches}    return {last}\n"


def lines(count):
    """A file of code with `count` lines, the last one without a newline."""
    return "\n".join(f"// {number}" if number % 2 else "" for number in range(count - 1)) + "\n//"


def python_lines(count):
    return "\n".join(f"# {number}" for number in range(count)) + "\n"


def box(size, name="Box", filler="# filler"):
    """A class of `size` lines: the class line, comments and one attribute."""
    return f"class {name}:\n" + f"    {filler}\n" * (size - 2) + "    size = 1\n"


def method(source):
    return "class Box:\n" + "".join(f"    {line}\n" if line.strip() else "\n" for line in source.splitlines())


class CodeLimitsTests(CodeCase):
    def setUp(self):
        super().setUp()
        # The cases define names to be measured: this file of the start uses them, so that none is unused.
        self.commit("uses.py", "print(measured, other, quiet, f, broken, Box, VALUE)\n")
        self.base = self.git("rev-parse", "HEAD")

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

    def test_new_class_holds_up_to_three_hundred_lines(self):
        self.start({"base.txt": ""})
        self.passes({"a.py": box(300)})
        self.fails({"a.py": box(301)}, r"a\.py:1 Box: 301 linhas, limite 300")
        self.fails({"a.py": box(2, "Outer") + "\n" + "".join(f"    {line}\n" for line in box(301).splitlines())},
                   r"Outer: 304 linhas", r"Outer\.Box: 301 linhas, limite 300")

    def test_large_class_does_not_grow(self):
        self.start({"a.py": box(310)})
        self.passes({"a.py": box(309)})
        self.passes({"a.py": box(310, filler="# other")})
        self.passes({"b.py": box(310)}, removed=("a.py",))
        self.passes({"a.py": "VALUE = 1\n\n\n" + box(310)})
        self.passes({"a.py": box(310, "Crate") + "\n\nprint(Crate)\n"})
        self.fails({"a.py": box(311)}, r"Box: 311 linhas, limite 310")
        self.fails({"a.py": box(310).replace("    size", "\n    size")}, r"Box: 311 linhas, limite 310")
        self.start({"a.py": box(250)})
        self.fails({"a.py": box(301)}, r"Box: 301 linhas, limite 300")

    def test_class_exception_holds_up_to_the_declared_value(self):
        self.start({"base.txt": ""})
        allowed = {"path": "a.py", "function": "Box", "value": 301, "reason": "contrato"}
        delivery = {"a.py": box(301), **self.declare(3, allowed)}
        self.passes(delivery)
        self.fails({"a.py": box(301)}, r"Box: 301 linhas")
        self.fails({**delivery, "a.py": box(302)}, r"Box: 302 linhas")
        for path, text in delivery.items():
            self.write(path, text)
        self.git("add", "-A")
        self.git("commit", "-qm", "chore: delivery")
        self.assertIn("Exceção de limite: a.py · Box · valor 301 · contrato",
                      code_limits.claims(self.root, self.base, "HEAD")[0])

    def test_changed_file_over_four_hundred_lines_warns(self):
        self.start({"a.py": python_lines(400), "b.py": python_lines(401)})
        self.assertEqual(self.notices({"a.py": python_lines(400) + "\n"}),
                         ["Arquivo grande: a.py · de 400 para 401 linhas"])
        self.assertEqual(self.notices({"c.py": python_lines(400)}), [])
        self.assertEqual(self.notices({"c.py": python_lines(401)}), ["Arquivo grande: c.py · de 0 para 401 linhas"])
        self.passes({"c.py": python_lines(401)})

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
