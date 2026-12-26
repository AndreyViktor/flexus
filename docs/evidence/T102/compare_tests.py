"""C2: compara os IDs de unittest de tests/runner no commit inicial com a união dos grupos na árvore atual.

Uso, na raiz do repositório: python docs/evidence/T102/compare_tests.py <commit inicial>.
"""
from collections import Counter
from pathlib import Path
import subprocess
import sys
import tempfile

BASE = sys.argv[1]
IDS = """
def ids(suite):
    for test in suite:
        yield from ids(test) if isinstance(test, unittest.TestSuite) else [test.id()]
"""
BEFORE = f"import unittest{IDS}\nprint(*ids(unittest.defaultTestLoader.discover('tests/runner')), sep='\\n')"
AFTER = (f"import sys, unittest{IDS}\nsys.path.insert(1, 'tests')\nimport run_group\n"
         "for group in run_group.GROUPS: print(*ids(run_group.load(group)), sep='\\n')")


def listed(code, directory):
    return Counter(subprocess.run([sys.executable, "-c", code], cwd=directory, capture_output=True, text=True,
                                  check=True).stdout.split())


with tempfile.TemporaryDirectory() as tree:
    archive = subprocess.run(["git", "archive", BASE], capture_output=True, check=True).stdout
    subprocess.run(["tar", "x", "-C", tree], input=archive, check=True)
    before = listed(BEFORE, tree)
after = listed(AFTER, Path.cwd())
failed = sorted(name for name in before | after if name.startswith("unittest.loader."))
repeated = sorted(name for name, count in after.items() if count > 1)
print(f"{sum(before.values())} testes no commit inicial, {sum(after.values())} na união dos grupos")
for label, names in (("perdidos", before - after), ("a mais", after - before), ("repetidos", repeated),
                     ("com erro de importação", failed)):
    print(f"{label}: {', '.join(names) or 'nenhum'}")
sys.exit(bool(before != after or repeated or failed))
