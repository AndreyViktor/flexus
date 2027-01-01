"""Arquivos do runtime derivados dos pacotes declarados e imports de primeira parte resolvidos pela AST."""
import ast
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest

from runner.runtime_files import runtime_files, undeclared_imports


ROOT = Path(__file__).resolve().parents[2]
ENTRY = "scripts/flexus-worktree.py"
WORKTREE_CASE = ROOT / "tests/worktrees/worktree_case.py"


def git(root, *args):
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True).stdout.strip()


def top_level_names(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {target.id for node in tree.body if isinstance(node, ast.Assign)
            for target in node.targets if isinstance(target, ast.Name)}


class RepositoryCase(unittest.TestCase):
    """Repositório Git temporário com a camada mínima que a declaração do runtime exige."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="flexus-runtime-files-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        git(self.root, "init", "-qb", "main")
        for key, value in (("user.name", "Flexus Test"), ("user.email", "flexus@example.invalid"),
                           ("commit.gpgsign", "false"), ("maintenance.auto", "false")):
            git(self.root, "config", key, value)

    def write(self, path, text="x\n"):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def commit(self, message):
        git(self.root, "add", ".")
        git(self.root, "commit", "-qm", message)
        return git(self.root, "rev-parse", "HEAD")

    def declared_layout(self):
        """Commit with one file in each declared package and data entry, so that the derivation accepts it."""
        for path in ("runner/__init__.py", "runner/a.py", "providers/__init__.py", "flexus_config/__init__.py",
                     "panel/__init__.py", "scripts/__init__.py",
                     "schemas/a.schema.json", "defaults/a.json", "prices/api.json", "quality-gates/methodology.json", "VERSION",
                     "launcher/a.py", "pyproject.toml", "requirements-config.txt"):
            self.write(path)
        return self.commit("camada declarada")


class RuntimeFilesTests(RepositoryCase):
    """A list of runtime files comes from the tracked files of the commit, not from a list written by hand."""

    def test_new_tracked_module_of_a_declared_package_joins_the_runtime(self):
        from runner.runtime_files import runtime_files

        first = self.declared_layout()
        self.assertIn("runner/a.py", runtime_files(self.root, first))
        self.write("runner/new.py")
        second = self.commit("módulo novo")
        self.assertIn("runner/new.py", runtime_files(self.root, second))

    def test_untracked_and_staged_only_modules_stay_out_of_the_commit(self):
        from runner.runtime_files import runtime_files

        self.declared_layout()
        self.write("runner/untracked.py")
        self.write("runner/staged.py")
        git(self.root, "add", "runner/staged.py")
        files = runtime_files(self.root, "HEAD")
        self.assertNotIn("runner/untracked.py", files)
        self.assertNotIn("runner/staged.py", files)

    def test_subfolder_of_a_package_without_its_init_is_refused_with_its_path(self):
        self.declared_layout()
        self.write("runner/extra/part.py")
        revision = self.commit("subpasta sem __init__")
        with self.assertRaisesRegex(RuntimeError, "runner/extra/__init__.py"):
            runtime_files(self.root, revision)

    def test_scripts_and_worktree_fixture_no_longer_keep_file_lists(self):
        namespace = runpy.run_path(str(ROOT / ENTRY))
        self.assertFalse("EXECUTION" in namespace, "EXECUTION ainda existe no script de worktrees")
        self.assertFalse("RUNTIME_CODE" in top_level_names(WORKTREE_CASE),
                         "RUNTIME_CODE ainda existe em worktree_case.py")


class ImportTests(RepositoryCase):
    """Every first-party import of a runtime module resolves to a file of the derived list."""

    def test_first_party_import_outside_the_declaration_is_reported(self):
        from runner.runtime_files import undeclared_imports

        self.declared_layout()
        self.write("extra/__init__.py")
        # The function-level import of extra is outside the list. The relative import of a is inside it.
        self.write("runner/b.py", "def load():\n    import extra\n    from . import a\n    return extra, a\n")
        revision = self.commit("import fora da declaração")
        result = undeclared_imports(self.root, revision, ["runner/__init__.py", "runner/a.py", "runner/b.py"])
        self.assertEqual({(module, importer) for module, importer in result}, {("extra", "runner/b.py")})

    def test_import_of_a_module_missing_from_a_subfolder_is_reported_with_its_importer(self):
        self.declared_layout()
        self.write("runner/extra/__init__.py")
        self.write("runner/extra/main.py", "from runner.extra import part\n")
        revision = self.commit("import de módulo ausente da subpasta")
        result = undeclared_imports(self.root, revision,
                                    ["runner/__init__.py", "runner/extra/__init__.py", "runner/extra/main.py"])
        self.assertTrue(any(importer == "runner/extra/main.py" and module.endswith("part") for module, importer in result),
                        result)

    def test_missing_module_of_the_gates_folder_is_reported_with_its_importer(self):
        from runner.runtime_files import runtime_files, undeclared_imports

        entries = [path for path in runtime_files(ROOT, "HEAD") if path != "runner/gates/code_limits.py"]
        result = undeclared_imports(ROOT, "HEAD", [ENTRY, *entries])
        self.assertIn(("runner.gates.code_limits", "runner/gates/gates.py"), result)

    def test_real_repository_imports_resolve_to_declared_files(self):
        from runner.runtime_files import runtime_files, undeclared_imports

        result = undeclared_imports(ROOT, "HEAD", [ENTRY, *runtime_files(ROOT, "HEAD")])
        self.assertEqual(list(result), [])


if __name__ == "__main__":
    unittest.main()
