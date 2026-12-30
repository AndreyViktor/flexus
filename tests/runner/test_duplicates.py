"""Blocos copiados viram aviso e não reprovam: Git real, sem harness."""
import unittest

from code_case import CodeCase

from runner import code_limits


def block(name, value, count=8):
    return f"def {name}({value}):\n" + "".join(
        f"    print(len({value}), str({value}), sorted({value}), {n}, end=str({n}))\n" for n in range(count))


class DuplicatesTests(CodeCase):
    def notices(self, files, removed=()):
        for path in removed:
            (self.root / path).unlink()
        for path, text in files.items():
            self.write(path, text)
        found = code_limits.notices(self.root, self.base)
        self.git("add", "-A")
        self.git("reset", "-q", "--hard", self.base)
        return found

    def test_copy_with_other_names_warns_with_both_places(self):
        self.start({"a.py": block("first", "value")})
        files = {"b.py": block("second", "other")}
        self.assertEqual(self.notices(files), ["Duplicação: b.py:1-9 repete a.py:1-9"])
        self.passes({**files, "c.py": "from a import first\nfrom b import second\n\nfirst(second)\n"})

    def test_moved_and_short_blocks_do_not_warn(self):
        self.start({"a.py": block("first", "value")})
        self.assertEqual(self.notices({"b.py": block("first", "value")}, removed=("a.py",)), [])
        self.start({"a.py": block("first", "value", 4)})
        self.assertEqual(self.notices({"b.py": block("second", "other", 4)}), [])

    def test_suspicious_assignment_warns_without_the_value(self):
        self.start({"a.py": "VALUE = 1\n"})
        value = "abc123" * 4
        found = self.notices({"a.py": f'API_TOKEN = "{value}"\n'})
        self.assertEqual(found, ["Atribuição suspeita: a.py:1 · texto literal em `API_TOKEN`"])


if __name__ == "__main__":
    unittest.main()
