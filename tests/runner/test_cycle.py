"""Run the legacy runner contract against the harness-independent cycle."""
import contextlib
import io
import subprocess
from unittest.mock import patch

import test_task_runner as legacy_suite

from providers import HARNESSES, Agent, HarnessError
from providers.contract import Metrics, Session
from runner.cycle import BASELINE, run


class CycleTests(legacy_suite.RunnerTests):
    """Inherit every legacy case. Only the launch boundary is replaced."""

    def setUp(self):
        super().setUp()
        self.harness = HARNESSES["codex"]
        self.help_output = " ".join(self.harness.capabilities)

    def simulate(self, action=None, maximum=1, dry_run=False, selected=None):
        harness = self.harness

        def execute(args, **kwargs):
            if "--help" in args:
                return subprocess.CompletedProcess(args, self.help_code, self.help_output, "")
            return legacy_suite.REAL_RUN(args, **kwargs)

        def launch(prompt, cwd, model, report):
            self.launches.append((harness.command(model), {"input": prompt, "cwd": cwd}))
            code = action(len(self.launches)) if action else 0
            if code:
                raise HarnessError(f"{harness.label} terminou com erro ({code}).")
            return Session(f"session-{len(self.launches)}", Metrics(1.5, 17, 4, 2))

        with patch("subprocess.run", side_effect=execute), \
                patch("shutil.which", return_value="/test/tool"), \
                patch.object(harness, "launch", launch, create=True), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            result = run(self.root, maximum, dry_run, selected, agent=Agent(harness, harness.models["coding"]),
                         make_prompt=BASELINE["make_prompt"], check_clean_git=BASELINE["check_clean_git"])
        return result, output.getvalue()

    def test_fresh_session_uses_reviewed_approvals_and_requires_commit(self):
        for name, number in (("codex", 1), ("claude-code", 2)):
            self.harness = HARNESSES[name]
            self.help_output = " ".join(self.harness.capabilities)
            result, output = self.simulate(lambda _: self.complete(number))
            self.assertEqual(result, 0)
            command, options = self.launches[-1]
            self.assertEqual(command, self.harness.command(self.harness.models["coding"]))
            self.assertEqual(options["cwd"], self.root)
            self.assertIn(f"Nova sessão {self.harness.label} para T{number:03}", output)
            self.assertIn(f"session-{number}", output)
            self.assertIn("17", output)
            self.assertEqual(self.git("status", "--porcelain"), "")
