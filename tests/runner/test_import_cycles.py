"""Ciclos de imports entre módulos do projeto que a tarefa cria: Git real e a CLI do gate, como em test_code_limits.py."""
import unittest

from code_case import CodeCase


class ImportCycleTests(CodeCase):
    def test_new_cycle_of_two_modules_fails_and_one_way_import_passes(self):
        self.start({"a.py": "VALUE = 1\n", "b.py": "VALUE = 2\n"})
        self.passes({"a.py": "import b\n\nprint(b)\n", "b.py": "VALUE = 2\n"})
        self.fails({"a.py": "import b\n\nprint(b)\n", "b.py": "import a\n\nprint(a)\n"},
                   r"(?m)^FAIL +code-limits · .*ciclo")


if __name__ == "__main__":
    unittest.main()
