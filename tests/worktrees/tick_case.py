"""Simulated clock and quota waits of the tests of tick. It holds no test."""
from datetime import timedelta
import json
import time

from worktree_case import WorktreeCase


class TickCase(WorktreeCase):
    """What more than one subject of tick uses."""

    def simulate_clock(self, install=None):
        """Install a runtime whose clock is a file. Production code has no option for that."""
        self.clock = self.root / "clock"
        self.clock.write_text(str(int(time.time())))
        self.write("runner/records/moments.py", (self.dev / "runner/records/moments.py").read_text() + (
            "\n\nfrom pathlib import Path\n\n\ndef now():\n"
            f"    seconds = int(Path({str(self.clock)!r}).read_text())\n"
            "    return datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc).strftime(MOMENT)\n"))
        self.change_agent("int(time.time()) + 3600", 'int((fixture / "clock").read_text()) + 3600')
        self.first = self.commit("relógio simulado")
        self.git(self.dev, "tag", "-f", "stable-1")
        install(self.first) if install else self.init()

    def advance(self, **delta):
        self.clock.write_text(str(int(self.clock.read_text()) + int(timedelta(**delta).total_seconds())))

    def wait_for_quota(self, *options, at="T001 technical_planner"):
        """Stop a cycle in a quota wait that renews in one hour."""
        (self.root / "quota").write_text(at)
        self.cli(self.runtime, "run", "--harness", "claude-code", *(options or ("--tasks", "T001", "--auto-resume", "1")),
                 code=3)
        (self.root / "quota").unlink()

    def events(self, root=None):
        path = (root or self.dev) / ".git/flexus-runs/events.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def waiting_consumer(self, *options, runtime=None, at="T001 reviewer"):
        root = self.consumer(runtime=runtime)
        self.wait_for_quota("--project-dir", str(root), "--tasks", "T001", *options, at=at)
        return root
