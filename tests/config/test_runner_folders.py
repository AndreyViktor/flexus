"""Mapa das pastas do runner: cada módulo na sua e só os imports entre pastas que o mapa prevê (T133 e T134)."""
import ast
from itertools import permutations
import json
from pathlib import Path
import re
import unittest

from runner.gates.module_imports import imported


CHECKOUT = Path(__file__).resolve().parents[2]
RUNNER = CHECKOUT / "runner"
ARCHITECTURE = CHECKOUT / "docs/ARCHITECTURE.md"
RULES = CHECKOUT / "quality-gates/code-rules.json"
GATE_MODULES = (
    "changed_code", "code_limits", "code_rules", "doc_links", "duplicates", "failures", "file_sizes", "gate_base",
    "gates", "import_cycles", "inner_imports", "leaked_secrets", "line_probe", "module_imports", "mutations", "reuse",
)


def rows(text):
    """Return the cells of each row of the map, in document order."""
    section = text.split("## Pastas do runner", 1)[1].split("\n## ", 1)[0]
    return [[cell.strip() for cell in line.split("|")[1:-1]] for line in section.splitlines() if line.startswith("| `")]


def mapped_modules(text):
    """Return (folder, module) for each name in the Arquivos column of the map, in document order."""
    return [(cells[0].strip("`"), name) for cells in rows(text) for name in re.findall(r"`(\w+)`", cells[2])]


def foreseen_imports(text):
    """Return (importer, imported) for each folder in the Importa column of the map."""
    return {(cells[0].strip("`/").replace("/", "."), f"runner.{name}")
            for cells in rows(text) for name in re.findall(r"`(\w+)`", cells[3])}


def present_modules():
    """Return (folder, module) for each module of runner/; the root is runner/ and subfolder __init__ files are out."""
    found = []
    for path in RUNNER.rglob("*.py"):
        relative = path.relative_to(RUNNER)
        if path.stem == "__main__" or (path.stem == "__init__" and len(relative.parts) > 1):
            continue
        folder = f"runner/{relative.parts[0]}/" if len(relative.parts) > 1 else "runner/"
        found.append((folder, path.stem))
    return found


def folders():
    return sorted(f"runner.{path.parent.name}" for path in RUNNER.glob("*/__init__.py"))


def folder_imports():
    """Return (importer, imported) for each pair of folders of runner/ with an import, wherever it is in the file."""
    known = folders()
    found = set()
    for path in RUNNER.glob("*/*.py"):
        name = path.relative_to(CHECKOUT).as_posix()
        for options in imported(name, ast.parse(path.read_bytes())):
            found.update((f"runner.{path.parent.name}", folder) for folder in known
                         if any(f"{option}.".startswith(f"{folder}.") for option in options))
    return {pair for pair in found if pair[0] != pair[1]}


class RunnerFoldersTests(unittest.TestCase):
    def test_every_module_of_runner_is_in_the_map_once_and_in_its_folder(self):
        text = ARCHITECTURE.read_text(encoding="utf-8")
        self.assertTrue("## Pastas do runner" in text, "seção 'Pastas do runner' ausente em docs/ARCHITECTURE.md")
        mapped, present = mapped_modules(text), present_modules()
        names = [name for _, name in mapped]
        files = [name for _, name in present]
        self.assertEqual(sorted({name for name in names if names.count(name) > 1}), [], "nome repetido no mapa")
        self.assertEqual(sorted({name for name in files if files.count(name) > 1}), [], "arquivo em mais de uma pasta")
        self.assertEqual(sorted(set(files) - set(names)), [], "arquivo fora do mapa")
        self.assertEqual(sorted(set(names) - set(files)), [], "nome sem arquivo")
        self.assertEqual(sorted(set(present) - set(mapped)), [], "arquivo em pasta diferente da do mapa")

    def test_the_sixteen_gate_modules_live_in_runner_gates(self):
        missing = [name for name in GATE_MODULES if not (RUNNER / "gates" / f"{name}.py").is_file()]
        self.assertEqual(missing, [], "módulos do grupo Gates fora de runner/gates/")

    def test_the_map_foresees_every_import_between_folders_and_the_rules_forbid_the_others(self):
        foreseen = foreseen_imports(ARCHITECTURE.read_text(encoding="utf-8"))
        self.assertEqual(sorted(folder_imports()), sorted(foreseen), "imports entre pastas diferentes dos do mapa")
        boundaries = [(item["from"], item["to"]) for item in json.loads(RULES.read_text(encoding="utf-8"))["boundaries"]]
        forbidden = sorted(pair for pair in boundaries if all(name.startswith("runner.") for name in pair))
        self.assertEqual(forbidden, sorted(set(permutations(folders(), 2)) - foreseen))


if __name__ == "__main__":
    unittest.main()
