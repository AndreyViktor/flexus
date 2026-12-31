"""Imports internos sem motivo escrito: a entrega é reprovada com arquivo, linha e módulo (T132)."""
import unittest

from code_case import CodeCase


class InnerImportTests(CodeCase):
    def test_import_inside_a_function_without_reason_fails(self):
        self.start({"base.txt": ""})
        self.fails({"a.py": "def load(path):\n    import json\n    return json.loads(path)\n\n\nprint(load)\n"},
                   r"a\.py:2", r"\bjson\b", r"motivo")


if __name__ == "__main__":
    unittest.main()
