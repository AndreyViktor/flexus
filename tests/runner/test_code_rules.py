"""Regras do código que a tarefa altera: sem uso, except, fronteira entre módulos e segredo gravado.

Real Git and the gate CLI, as in test_code_limits.py. Nenhum módulo novo é importado no topo.
"""
import json
import unittest

from code_case import ROOT, CodeCase

from runner.gates import code_limits, code_rules

RULES = "quality-gates/code-rules.json"


def rules(used=(), boundaries=()):
    return json.dumps({"version": "0.1.0", "used": list(used), "boundaries": list(boundaries)})


def swallowing(kind, body="return 0"):
    return f"def f():\n    try:\n        return 1\n    except{kind}:\n        {body}\n\n\nf()\n"


class CodeRulesTests(CodeCase):
    def test_unused_function_fails_with_file_line_and_name(self):
        self.start({"base.txt": ""})
        self.fails({"helper.py": "def unused_helper():\n    return 1\n"}, r"helper\.py:1 .*unused_helper")

    def test_broad_except_without_raise_or_use_fails_with_file_and_line(self):
        self.start({"base.txt": ""})
        broad = "def f():\n    try:\n        return 1\n    except Exception:\n        return 0\n"
        self.fails({"a.py": broad}, r"a\.py:4\b")

    def test_import_across_declared_boundary_fails_with_module_and_boundary(self):
        rules = {"version": "0.1.0", "used": [],
                 "boundaries": [{"from": "app", "to": "db", "reason": "a visão não fala com o banco"}]}
        self.start({"quality-gates/code-rules.json": json.dumps(rules)})
        self.fails({"app/view.py": "from db import model\n\n\ndef show():\n    return model\n"},
                   r"app/view\.py:1 .*\bdb\b")

    def test_secret_in_changed_code_fails_without_printing_its_value(self):
        # Fictício e montado por concatenação, para que o próprio teste não grave um segredo literal.
        secret = "sk-" + "ant-" + "Ab1" * 12
        self.start({"base.txt": ""})
        output = self.fails({"app/settings.py": f'KEY = "{secret}"\n'}, r"app/settings\.py:1 .*segredo")
        self.assertNotIn(secret, output)
        for index in range(len(secret) - 5):
            self.assertNotIn(secret[index:index + 6], output)

    def test_unused_variable_and_function_that_lost_its_last_use_fail(self):
        self.start({"a.py": "def helper():\n    return helper\n", "b.py": "from a import helper\n\nhelper()\n"})
        self.fails({"b.py": ""}, r"a\.py:1 helper sem uso")
        self.fails({"c.py": "LIMIT = 1\n"}, r"c\.py:1 LIMIT sem uso")
        self.fails({"c.py": "class Box:\n    def open(self):\n        return self\n\n\nBox()\n"},
                   r"c\.py:2 Box\.open sem uso")

    def test_used_exported_framework_and_earlier_names_pass(self):
        earlier = "def left_alone():\n    return 1\n"
        self.start({"a.py": earlier})
        self.passes({"b.py": earlier}, removed=("a.py",))
        self.passes({"c.py": '__all__ = ["public"]\n\n\ndef public():\n    return 1\n',
                     "test_c.py": "class Cases:\n    def test_one(self):\n        return 1\n",
                     "d.py": "import json\n\n\nclass Out(json.JSONEncoder):\n    def default(self, o):\n"
                             "        return o\n\n\nOut()\n"})

    def test_declared_use_covers_function_and_import_and_requires_a_reason(self):
        entries = [{"path": "a.py", "name": "hook", "reason": "o pip chama"},
                   {"path": "a.py", "name": "os", "reason": "reexportado"}]
        code = "import os\n\n\ndef hook():\n    return 1\n"
        self.start({"base.txt": ""})
        self.passes({"a.py": code, RULES: rules(entries)})
        self.fails({"a.py": code}, r"F401 `os`", r"a\.py:4 hook sem uso")
        del entries[0]["reason"]
        self.fails({"a.py": code, RULES: rules(entries)}, r"code-rules\.json.*used\.0")
        head_rules = rules([{"path": "a.py", "name": "hook", "reason": "o pip chama"}])
        self.commit(RULES, head_rules)
        self.assertEqual(code_limits.claims(self.root, self.base, self.git("rev-parse", "HEAD")),
                         [f"Uso declarado: a.py · hook · o pip chama · {RULES}"])

    def test_handler_that_raises_reads_or_names_the_error_passes(self):
        self.start({"a.py": swallowing("")})
        self.passes({"a.py": swallowing("") + "\n# comment\n"})
        self.passes({"b.py": swallowing("")}, removed=("a.py",))
        self.passes({"b.py": swallowing(" Exception", "raise")})
        self.passes({"b.py": swallowing(" Exception as exc", "return exc")})
        self.passes({"b.py": swallowing(" OSError")})
        for kind in ("", " BaseException", " (OSError, Exception) as exc"):
            with self.subTest(kind=kind):
                self.fails({"b.py": swallowing(kind)}, r"b\.py:4 except engole")

    def test_every_form_of_import_crosses_a_boundary_and_a_removed_one_still_holds(self):
        boundary = {"from": "app", "to": "db", "reason": "camadas"}
        self.start({RULES: rules(boundaries=[boundary]), "db/model.py": ""})
        for source in ("import db.model\n\nprint(db)\n", "from db import model\n\nprint(model)\n",
                                              "def f():\n    import db\n    return db\n\n\nf()\n"):
            with self.subTest(source=source):
                self.fails({"app/view.py": source}, r"app/view\.py:\d importa db")
        self.start({RULES: rules(boundaries=[boundary, {**boundary, "to": "app.db"}])})
        self.fails({"app/view.py": "from .db import model\n\nprint(model)\n"}, r"app/view\.py:1 importa app\.db")
        self.fails({"app/view.py": "import db\n\nprint(db)\n", RULES: rules()}, r"app de importar db")
        self.passes({"app/view.py": "import json\n\nprint(json)\n", "db/view.py": "import app\n\nprint(app)\n"})

    def test_import_between_folders_of_the_runner_that_the_map_does_not_foresee_fails(self):
        self.start({RULES: (ROOT / RULES).read_text(encoding="utf-8")})
        self.fails({"runner/gates/new.py": "from runner.machine import state\n\nprint(state)\n"},
                   r"runner/gates/new\.py:1 importa runner\.machine: a fronteira impede runner\.gates")
        self.passes({"runner/machine/new.py": "from runner.gates import gates\n\nprint(gates)\n"})

    def test_untracked_secret_fails_and_an_earlier_one_passes(self):
        secret = "sk-" + "ant-" + "Cd2" * 12
        source = f'print("{secret}")\n'
        self.start({"a.py": source})
        self.passes({"b.py": source}, removed=("a.py",))
        self.write("notes.txt", secret)
        result = self.run_stage()
        output = result.stdout + result.stderr
        self.assertRegex(output, r"notes\.txt:1 segredo")
        self.assertNotIn(secret[-6:], output)

    def test_flexus_rules_are_valid_and_the_code_respects_the_boundaries(self):
        declared, error = code_rules.load(ROOT)
        self.assertIsNone(error)
        sources = [code_rules.Change(path.relative_to(ROOT).as_posix(), "", None, path.read_bytes())
                   for package in ("launcher", "providers", "flexus_config", "runner", "panel")
                   for path in (ROOT / package).rglob("*.py")]
        self.assertEqual(code_rules._new(sources, code_rules._crossings(declared["boundaries"])), [])


if __name__ == "__main__":
    unittest.main()
