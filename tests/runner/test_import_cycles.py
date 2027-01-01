"""Ciclos de imports entre módulos do projeto que a tarefa cria: Git real e a CLI do gate, como em test_code_limits.py."""
import json
import unittest

from code_case import ROOT, CodeCase

from runner.gates import changed_code, import_cycles


def uses(*modules, extra=""):
    """A source that imports these modules and reads each one."""
    return "".join(f"import {name}\n" for name in modules) + extra + "".join(
        f"\nprint({name.split('.')[0]})\n" for name in modules)


LATE = "def load():\n    import a\n    return a\n\n\nprint(load())\n"


def typed(condition="TYPE_CHECKING", header="from typing import TYPE_CHECKING", other=""):
    return f"{header}\n\nif {condition}:\n    import a\n\n    print(a)\n{other}"


class ImportCycleTests(CodeCase):
    def test_new_cycle_of_two_modules_fails_and_one_way_import_passes(self):
        self.start({"a.py": "VALUE = 1\n", "b.py": "VALUE = 2\n"})
        self.passes({"a.py": "import b\n\nprint(b)\n", "b.py": "VALUE = 2\n"})
        self.fails({"a.py": "import b\n\nprint(b)\n", "b.py": "import a\n\nprint(a)\n"},
                   r"(?m)^FAIL +code-limits · .*ciclo")

    def test_cycle_of_three_modules_shows_the_whole_way(self):
        self.start({"a.py": uses("b"), "b.py": "VALUE = 1\n", "c.py": "VALUE = 2\n"})
        self.fails({"b.py": uses("c"), "c.py": uses("a")}, r"b\.py:1 ciclo .*: b → c → a → b")

    def test_group_that_gains_a_module_fails_on_the_new_import(self):
        self.start({"a.py": uses("b"), "b.py": uses("a"), "c.py": uses("a")})
        output = self.fails({"b.py": uses("a", "c")}, r"b\.py:2 ciclo .*: b → c → a → b")
        self.assertNotIn("a.py:1 ciclo", output)

    def test_closing_import_is_cited_and_not_the_earlier_one(self):
        self.start({"a.py": uses("b"), "b.py": "VALUE = 1\n"})
        output = self.fails({"b.py": "VALUE = 1\n\n" + uses("a")}, r"b\.py:3 ciclo .*: b → a → b")
        self.assertNotIn("a.py:1 ciclo", output)

    def test_import_inside_a_function_counts(self):
        self.start({"a.py": uses("b"), "b.py": "VALUE = 1\n"})
        self.fails({"b.py": LATE}, r"b\.py:2 ciclo .*: b → a → b")

    def test_every_form_of_import_closes_the_cycle(self):
        for source in ("from pkg import a\n\nprint(a)\n", "import pkg.a\n\nprint(pkg)\n",
                       "from . import a\n\nprint(a)\n", "from .a import VALUE\n\nprint(VALUE)\n"):
            with self.subTest(source=source):
                self.start({"pkg/__init__.py": "", "pkg/a.py": "from pkg import b\n\nVALUE = b\n",
                            "pkg/b.py": "VALUE = 1\n"})
                self.fails({"pkg/b.py": source}, r"ciclo .*: pkg\.b → pkg\.a → pkg\.b")

    def test_two_independent_cycles_both_appear(self):
        self.start({"base.txt": ""})
        self.fails({"a.py": uses("b"), "b.py": uses("a"), "c.py": uses("d"), "d.py": uses("c")},
                   r"a → b → a", r"c → d → c")

    def test_cycle_only_for_annotations_warns_and_passes(self):
        for source in (typed(), typed("typing.TYPE_CHECKING", "import typing")):
            with self.subTest(source=source):
                self.start({"a.py": uses("b"), "b.py": "VALUE = 1\n"})
                self.passes({"b.py": source})
                self.assertIn("Ciclo só de anotação: b.py:4 · b → a → b", self.notices({"b.py": source}))

    def test_import_that_runs_is_not_only_for_annotations(self):
        self.start({"a.py": uses("b"), "b.py": "VALUE = 1\n"})
        self.fails({"b.py": typed(other="else:\n    import a\n")}, r"b\.py:8 ciclo")
        self.fails({"b.py": typed(other="\nimport a\n")}, r"b\.py:8 ciclo")
        self.start({"a.py": uses("b"), "b.py": typed()})
        self.fails({"b.py": uses("a")}, r"b\.py:1 ciclo")

    def test_no_exception_accepts_a_cycle(self):
        self.start({"a.py": uses("b"), "b.py": "VALUE = 1\n"})
        for function in ({}, {"function": "b"}):
            with self.subTest(function=function):
                handoff = {"version": "0.4.0", "task": "T001", "role": "developer", "summary": "s",
                           "evidence": ["e.md"], "decisions": [], "deviations": [], "components": [],
                           "tests_added": [],
                           "limit_exceptions": [{"path": "b.py", "value": 1, "reason": "r", **function}]}
                self.fails({"b.py": uses("a"), "docs/handoffs/T001/3-developer.json": json.dumps(handoff)},
                           r"ciclo")

    def test_earlier_cycle_that_does_not_get_worse_passes(self):
        start = {"a.py": uses("b"), "b.py": uses("c"), "c.py": uses("a", "b"), "d.py": "VALUE = 1\n"}
        self.start(start)
        self.passes({"d.py": "VALUE = 2\n"})
        self.passes({"a.py": uses("b", extra="\nprint(1)\n")})
        self.passes({"a.py": uses("b", "c")})
        self.passes({"c.py": uses("b")})
        self.passes({"e.py": start["a.py"], "c.py": uses("e", "b")}, removed=("a.py",))

    def test_module_that_imports_more_warns_with_both_counts(self):
        self.start({"a.py": uses("b"), "b.py": "VALUE = 1\n", "c.py": "VALUE = 2\n"})
        self.assertEqual(self.notices({"a.py": uses("b", "c")}),
                         ["Mais imports: a.py · de 1 para 2 módulos do projeto"])
        self.assertEqual(self.notices({"a.py": uses("b", "b", "os")}), [])
        self.assertEqual(self.notices({"d.py": uses("b", "c")}), [])
        self.passes({"a.py": uses("b", "c")})

    def test_the_verifier_is_in_no_cycle(self):
        graph = import_cycles._graph(changed_code.current_sources(ROOT, ".py"))
        grouped = set().union(*import_cycles._groups(graph.every))
        self.assertFalse(grouped & {"runner.gates.import_cycles", "runner.gates.module_imports"})

    def test_locks_data_folder_and_packaging_exist_and_the_installation_modules_leave_the_cycle(self):
        created = {"runner.machine.locks", "runner.install.data_folder", "runner.install.packaging"}
        left = {"runner.executions", "runner.home", "runner.installations", "runner.machine.limits",
                "runner.install.releases", "runner.runtimes"}
        graph = import_cycles._graph(changed_code.current_sources(ROOT, ".py"))
        grouped = set().union(*import_cycles._groups(graph.every))
        # A lista ordenada dá a mesma causa em toda execução; um conjunto muda de ordem a cada processo.
        self.assertFalse(sorted(grouped & (created | left)))
        for name in sorted(created):
            self.assertTrue((ROOT / (name.replace(".", "/") + ".py")).is_file(), name)


if __name__ == "__main__":
    unittest.main()
