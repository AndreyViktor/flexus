"""C5: compara, entre o commit inicial e a árvore de trabalho, os testes e auxiliares movidos.

Uso: python compare.py <commit inicial>. Falha com um teste perdido, duplicado ou com o corpo alterado.
"""
import ast
import subprocess
import tempfile
import sys
from pathlib import Path

BASE = sys.argv[1]
# RUNTIME_CODE ganha os módulos novos de runner/ (C1); é a única definição que muda de propósito.
EXPECTED = {"RUNTIME_CODE"}
SPLITS = {
    "tests/runner/test_delivery.py": ("tests/runner", ["delivery_case.py", "test_role_flow.py", "test_test_declaration.py",
                                                       "test_handoffs.py", "test_role_scope.py", "test_facts.py"]),
    "tests/worktrees/test_worktree_runtime.py": ("tests/worktrees", sorted(
        p.name for p in Path("tests/worktrees").glob("*.py"))),
}


def definitions(text):
    """Map each function, method and class (sem métodos) to its normalized AST, without imports."""
    found = {}
    for node in ast.parse(text).body:
        if isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    found.setdefault(item.name, []).append(ast.dump(item))
        elif isinstance(node, (ast.FunctionDef, ast.Assign)):
            name = node.name if isinstance(node, ast.FunctionDef) else ast.unparse(node.targets[0])
            found.setdefault(name, []).append(ast.dump(node))
    return found


failures = []
for original, (directory, modules) in SPLITS.items():
    before = definitions(subprocess.run(["git", "show", f"{BASE}:{original}"], capture_output=True, text=True,
                                        check=True).stdout)
    after = {}
    for module in modules:
        for name, dumps in definitions(Path(directory, module).read_text()).items():
            after.setdefault(name, []).extend((module, dump) for dump in dumps)
    tests_before = sorted(name for name in before if name.startswith("test_"))
    tests_after = sorted(name for name in after if name.startswith("test_"))
    print(f"{original}: {len(tests_before)} testes antes, {len(tests_after)} depois em {len(modules)} módulos")
    for name, dumps in before.items():
        moved = after.get(name, [])
        if len(dumps) != 1:
            failures.append(f"{original}: {name} definido {len(dumps)} vezes no original")
        if len(moved) != 1:
            failures.append(f"{original}: {name} aparece {len(moved)} vezes depois: {[m for m, _ in moved]}")
        elif moved[0][1] != dumps[0] and name not in EXPECTED:
            failures.append(f"{original}: corpo de {name} difere em {moved[0][0]}")
    for name in after:
        if name not in before:
            failures.append(f"{original}: {name} não existia no original")

for directory in ("tests/runner", "tests/worktrees"):
    counts = []
    for revision in (BASE, None):
        if revision:
            tree = Path(tempfile.mkdtemp())
            subprocess.run(f"git archive {revision} | tar x -C {tree}", shell=True, check=True)
            cwd = tree
        else:
            cwd = Path.cwd()
        code = (f"import unittest; s = unittest.defaultTestLoader.discover('{directory}', top_level_dir='{directory}');"
                "print(s.countTestCases())")
        counts.append(int(subprocess.run([sys.executable, "-c", code], cwd=cwd, capture_output=True, text=True,
                                         check=True).stdout))
    print(f"{directory}: unittest lista {counts[0]} casos no commit inicial e {counts[1]} agora")
    if counts[0] != counts[1]:
        failures.append(f"{directory}: contagem difere")

print("\n".join(failures) or "OK: nenhum teste perdido, duplicado ou alterado")
sys.exit(bool(failures))
