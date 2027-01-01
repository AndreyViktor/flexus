"""Imports internos sem motivo escrito: a entrega é reprovada com arquivo, linha e módulo (T132)."""
import subprocess
import sys
import unittest

from code_case import ROOT, CodeCase
from runner.gates import code_limits, inner_imports
from runner.gates.changed_code import Change

PACKAGES = ("runner", "panel", "scripts", "providers", "flexus_config", "launcher")
# What starts today without the optional dependencies.
WITHOUT_DEPENDENCIES = (
    "launcher.flexus_build", "launcher.flexus_launcher", "providers.claude_code", "providers.codex",
    *(f"runner.gates.{name}" for name in ("failures", "gate_base", "line_probe", "module_imports")),
    *(f"runner.{name}" for name in ("refusals",)),
    "runner.install.runtime_compat", "runner.install.runtime_files", "runner.machine.locks",
    "runner.machine.tracking", "runner.records.moments", "runner.records.versions")
LOAD = "def load(path):\n    import json{}\n    return json.loads(path)\n\n\nprint(load)\n"


class InnerImportTests(CodeCase):
    def test_import_inside_a_function_without_reason_fails(self):
        self.start({"base.txt": ""})
        self.fails({"a.py": "def load(path):\n    import json\n    return json.loads(path)\n\n\nprint(load)\n"},
                   r"a\.py:2", r"\bjson\b", r"motivo")

    def test_a_written_reason_passes(self):
        self.start({"base.txt": ""})
        for text in (LOAD.format("  # import interno: caro"),
                     LOAD.replace("    import", "    # import interno: caro\n    import").format(""),
                     "# imports internos: caro\n" + LOAD.format("")):
            self.passes({"a.py": text})

    def test_an_import_that_existed_or_only_moved_passes(self):
        self.start({"a.py": LOAD.format("")})
        self.passes({"a.py": LOAD.format("").replace("load", "read")})
        self.passes({"b.py": LOAD.format("")}, removed=["a.py"])

    def test_what_is_added_or_loses_its_reason_fails(self):
        self.start({"z.py": LOAD.format(""), "c.py": LOAD.format("  # import interno: caro")})
        # The one added fails, not the one that was there, whatever the order of the files.
        output = self.fails({"z.py": LOAD.format("") + "\n", "b.py": LOAD.format("")}, r"b\.py:2")
        self.assertNotIn("z.py:2", output)
        self.fails({"c.py": LOAD.format("")}, r"c\.py:2")

    def test_marks_that_do_not_count(self):
        for source in ('TEXT = "# import interno: caro"\n' + LOAD.format(""),
                       LOAD.format("  # import interno:"),
                       "def load():\n    # imports internos: caro\n    x = 1\n    import json\n",
                       "class Load:\n    try:\n        import json\n    except ImportError:\n        pass\n",
                       "def load():\n    from .. import json\n"):
            self.assertEqual(len(inner_imports.judge([Change("a.py", "a.py", None, source.encode())])), 1, source)
        lines = "def load():\n    from os import (\n        sep,  # import interno: caro\n    )\n"
        self.assertEqual(inner_imports.judge([Change("a.py", "a.py", None, lines.encode())]), [])

    def test_only_a_new_reason_is_claimed(self):
        self.start({"a.py": LOAD.format("  # import interno: caro"), "d.py": "# imports internos: tarde\n"
                    + LOAD.format("")})
        self.git("mv", "d.py", "e.py")
        self.commit("a.py", LOAD.format("  # import interno: caro") + "\n")
        self.assertEqual(code_limits.claims(self.root, self.base, self.git("rev-parse", "HEAD")), [])
        self.commit("b.py", LOAD.format("  # import interno: ciclo"))
        self.commit("f.py", "# imports internos: caminho\n" + LOAD.format(""))
        self.assertEqual(code_limits.claims(self.root, self.base, self.git("rev-parse", "HEAD")),
                         ["Motivo de import interno: b.py · json · ciclo",
                          "Motivo de imports internos: f.py · caminho"])

    def test_the_code_of_flexus_has_a_reason_for_every_inner_import(self):
        changes = [Change(name, name, None, path.read_bytes()) for package in PACKAGES
                   for path in sorted((ROOT / package).rglob("*.py"))
                   for name in [path.relative_to(ROOT).as_posix()]]
        self.assertEqual([item.text for item in inner_imports.judge(changes)], [])

    def test_what_starts_without_the_optional_dependencies_still_does(self):
        script = ("import importlib, sys\nsys.modules['yaml'] = sys.modules['jsonschema'] = None\n"
                  "for name in sys.argv[1:]:\n    importlib.import_module(name)\n")
        result = subprocess.run([sys.executable, "-B", "-c", script, *WITHOUT_DEPENDENCIES], cwd=ROOT,
                                capture_output=True, text=True, timeout=120, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
