"""Um só painel na máquina: abrir de novo devolve o endereço do painel já aberto."""
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests/worktrees"))

from worktree_case import WorktreeCase  # noqa: E402

ADDRESS = re.compile(r"http://127\.0\.0\.1:\d+")


class SinglePanelTests(WorktreeCase):
    """Abrir o painel pelo comando flexus, sem criar outro processo."""

    def setUp(self):
        super().setUp()
        self.init()
        # Registrada antes da primeira abertura: a limpeza encerra o painel mesmo que o teste falhe.
        self.addCleanup(self.stop_panel)

    def stop_panel(self):
        subprocess.run(self.command(self.runtime, "panel", "--stop"), cwd=self.root, env=self.env,
                       capture_output=True, text=True, timeout=25)

    def test_second_open_reuses_the_panel(self):
        first = self.cli(self.runtime, "panel", "--port", "0")
        second = self.cli(self.runtime, "panel", "--port", "0")
        self.assertEqual(ADDRESS.search(first)[0], ADDRESS.search(second)[0])
