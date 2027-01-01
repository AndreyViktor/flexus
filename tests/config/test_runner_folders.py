"""Mapa das pastas do runner e os módulos do grupo Gates em runner/gates/ (T133 C1 e C2)."""
from pathlib import Path
import re
import unittest


CHECKOUT = Path(__file__).resolve().parents[2]
RUNNER = CHECKOUT / "runner"
ARCHITECTURE = CHECKOUT / "docs/ARCHITECTURE.md"
GATE_MODULES = (
    "changed_code", "code_limits", "code_rules", "doc_links", "duplicates", "failures", "file_sizes", "gate_base",
    "gates", "import_cycles", "inner_imports", "leaked_secrets", "line_probe", "module_imports", "mutations", "reuse",
)


def mapped_modules(text):
    """Return (folder, module) for each name in the Arquivos column of the map, in document order."""
    section = text.split("## Pastas do runner", 1)[1].split("\n## ", 1)[0]
    rows = [line.split("|")[1:-1] for line in section.splitlines() if line.startswith("| `")]
    return [(cells[0].strip().strip("`"), name) for cells in rows for name in re.findall(r"`(\w+)`", cells[2])]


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


class RunnerFoldersTests(unittest.TestCase):
    def test_every_module_of_runner_is_in_the_map_once_and_in_its_folder(self):
        text = ARCHITECTURE.read_text(encoding="utf-8")
        self.assertTrue("## Pastas do runner" in text, "seção 'Pastas do runner' ausente em docs/ARCHITECTURE.md")
        mapped = mapped_modules(text)
        names = [name for _, name in mapped]
        present = {name: folder for folder, name in present_modules()}
        self.assertEqual(sorted({name for name in names if names.count(name) > 1}), [], "nome repetido no mapa")
        self.assertEqual(sorted(set(present) - set(names)), [], "arquivo fora do mapa")
        self.assertEqual(sorted(set(names) - set(present)), [], "nome sem arquivo")
        for folder, name in mapped:
            # Até a T134, um arquivo ainda na raiz pode ter outra pasta no mapa; o grupo Gates já precisa estar na sua.
            if present[name] == "runner/" and folder != "runner/" and name not in GATE_MODULES:
                continue
            self.assertEqual(folder, present[name], f"{name} está em pasta diferente da do mapa")

    def test_the_sixteen_gate_modules_live_in_runner_gates(self):
        missing = [name for name in GATE_MODULES if not (RUNNER / "gates" / f"{name}.py").is_file()]
        self.assertEqual(missing, [], "módulos do grupo Gates fora de runner/gates/")


if __name__ == "__main__":
    unittest.main()
