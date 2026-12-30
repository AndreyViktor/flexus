"""Regras do código que a tarefa altera: função sem uso, except, fronteira entre módulos e segredo gravado.

Real Git and the gate CLI, as in test_code_limits.py. Nenhum módulo novo é importado no topo.
"""
import json
import unittest

from code_case import CodeCase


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


if __name__ == "__main__":
    unittest.main()
