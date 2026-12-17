"""C1: cada nome de primeiro nível de runner/delivery.py no commit inicial é definido em um só módulo de runner/."""
import ast, subprocess, sys
from pathlib import Path
base = ast.parse(subprocess.run(["git", "show", f"{sys.argv[1]}:runner/delivery.py"], capture_output=True, text=True, check=True).stdout)
def names(tree):
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.ClassDef)): yield n.name
        elif isinstance(n, ast.Assign):
            for t in n.targets:
                yield from ([e.id for e in t.elts] if isinstance(t, ast.Tuple) else [t.id] if isinstance(t, ast.Name) else [])
where = {}
for p in sorted(Path("runner").glob("*.py")):
    for n in names(ast.parse(p.read_text())): where.setdefault(n, []).append(p.name)
bad = 0
for n in sorted(set(names(base))):
    print(f"{n}: {', '.join(where.get(n, ['AUSENTE']))}")
    bad += n != "git" and len(where.get(n, [])) != 1
print("FALHA" if bad else "OK: cada nome definido uma vez (git é o atalho BASELINE['git'] de cada módulo que chama Git)")
sys.exit(bool(bad))
