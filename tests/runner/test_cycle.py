"""Run the legacy runner contract against the harness-independent cycle."""
import contextlib
import io
import subprocess
from unittest.mock import patch

import test_task_runner as legacy_suite

from providers import HARNESSES, Agent, HarnessError
from providers.contract import Metrics, Session
from runner.cycle.cycle import BASELINE, run
from runner.delivery.delivery import open_session


class OneSession:
    """The smallest executor: one session that concludes the task. It isolates the cycle from the role flow."""

    def __init__(self, root, agent):
        self.root = root
        self.agent = agent

    def check(self):
        self.agent.harness.check()

    def __call__(self, task):
        open_session(self.agent, "developer", task.id, BASELINE["make_prompt"](task), self.root)


class CycleTests(legacy_suite.RunnerTests):
    """Inherit every legacy case. Only the launch boundary is replaced."""

    def setUp(self):
        super().setUp()
        # Detached maintenance can write to .git while the temporary directory is removed.
        self.git("config", "maintenance.auto", "false")
        self.harness = HARNESSES["codex"]
        self.help_output = " ".join(self.harness.capabilities)

    def simulate(self, action=None, maximum=1, dry_run=False, selected=None):
        harness = self.harness

        def execute(args, **kwargs):
            if "--help" in args:
                return subprocess.CompletedProcess(args, self.help_code, self.help_output, "")
            return legacy_suite.REAL_RUN(args, **kwargs)

        def launch(prompt, cwd, model, report, effort):
            self.launches.append((harness.command(model, effort), {"input": prompt, "cwd": cwd}))
            code = action(len(self.launches)) if action else 0
            if code:
                raise HarnessError(f"{harness.label} terminou com erro ({code}).")
            return Session(f"session-{len(self.launches)}", Metrics(1.5, 17, 4, 2))

        with patch("subprocess.run", side_effect=execute), \
                patch("shutil.which", return_value="/test/tool"), \
                patch.object(harness, "launch", launch, create=True), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            result = run(self.root, maximum, dry_run, selected, check_clean_git=BASELINE["check_clean_git"],
                         delivery=OneSession(self.root, Agent(harness, harness.models["coding"])))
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

    def backlog(self, *rows):
        self.task_file.write_text("".join(f"| {row} |\n" for row in rows))
        self.commit("docs: preparar backlog")

    def deliver(self, *changes, task="T001"):
        """Return a session that edits the backlog and commits."""
        def session(_):
            text = self.task_file.read_text()
            for old, new in changes:
                self.assertIn(old, text)
                text = text.replace(old, new)
            self.task_file.write_text(text)
            self.commit(f"feat({task}): simulated delivery")
            return 0
        return session

    def test_pending_acceptance_releases_only_technical_and_independent_work(self):
        self.backlog("T001 | TODO + ACEITE_PENDENTE | — | first | evidence",
                     "T002 | TODO | T001 | complete | evidence",
                     "T003 | TODO | T001:aceite | accepted | evidence",
                     "T004 | TODO | T001:tecnica | technical | evidence",
                     "T005 | TODO | — | independent | evidence")
        steps = {1: self.deliver(("T001 | TODO +", "T001 | DONE +"), ("first | evidence", "first | [AGUARDA_HUMANO] ouvir")),
                 2: self.deliver(("T004 | TODO", "T004 | DONE"), task="T004"),
                 3: self.deliver(("T005 | TODO", "T005 | DONE"), task="T005")}
        result, output = self.simulate(lambda number: steps[number](number), maximum=5)
        self.assertEqual(result, 2)
        self.assertEqual(len(self.launches), 3)
        self.assertIn("aguardam ação humana: T001", output)
        _, output = self.simulate(dry_run=True)
        self.assertIn("Nenhuma tarefa elegível", output)
        for dependent in ("T002", "T003"):
            for dry_run in (True, False):
                with self.assertRaisesRegex(RuntimeError, f"{dependent} possui dependências pendentes.*T001:aceite"):
                    self.simulate(dry_run=dry_run, selected=[dependent])
        self.assertEqual(len(self.launches), 3)

        # A person records the acceptance between cycles.
        (self.root / "docs/evidence").mkdir()
        (self.root / "docs/evidence/T001.md").write_text("Ensaio aprovado\n")
        self.deliver(("DONE + ACEITE_PENDENTE", "DONE + ACEITO"),
                     ("[AGUARDA_HUMANO] ouvir", "[Aceite](evidence/T001.md)"))(None)
        _, output = self.simulate(dry_run=True, maximum=2, selected=["T002", "T003"])
        self.assertIn("T002, T003", output)

    def test_acceptance_found_during_session_skips_selected_dependent(self):
        self.backlog("T001 | TODO | — | first | evidence", "T002 | TODO | T001 | second | evidence")
        result, output = self.simulate(
            self.deliver(("T001 | TODO", "T001 | DONE + ACEITE_PENDENTE"), ("first | evidence", "first | [AGUARDA_HUMANO] ouvir")),
            maximum=2, selected=["T001", "T002"])
        self.assertEqual((result, len(self.launches)), (2, 1))
        self.assertIn("T002: aguardando dependências T001:aceite", output)

    def test_selection_anticipates_declared_acceptance(self):
        self.backlog("T001 | TODO + ACEITE_PENDENTE | — | first | evidence",
                     "T002 | TODO | T001 | second | evidence",
                     "T003 | TODO | T001:tecnica | third | evidence")
        with self.assertRaisesRegex(RuntimeError, "T002 possui dependências pendentes"):
            self.simulate(maximum=2, selected=["T001", "T002"])
        self.simulate(maximum=2, dry_run=True, selected=["T001", "T003"])
        self.assertEqual(self.launches, [])

    def test_permission_or_security_wait_blocks_technical_dependents(self):
        for action in ("autorizar captura de áudio", "revisar exposição de credencial"):
            with self.subTest(action=action):
                self.launches.clear()
                self.backlog("T001 | TODO | — | first | evidence",
                             "T002 | TODO | T001:tecnica | second | evidence",
                             "T003 | TODO | — | independent | evidence")
                steps = {1: self.deliver(("T001 | TODO", "T001 | BLOCKED"),
                                         ("first | evidence", f"first | [AGUARDA_HUMANO] {action}")),
                         2: self.deliver(("T003 | TODO", "T003 | DONE"), task="T003")}
                result, output = self.simulate(lambda number: steps[number](number), maximum=3,
                                               selected=["T001", "T002", "T003"])
                self.assertEqual((result, len(self.launches)), (2, 2))
                self.assertIn("T002: aguardando dependências T001", output)
                self.assertIn("T003: DONE", output)

    def test_session_cannot_grant_acceptance_or_weaken_dependencies(self):
        (self.root / "docs/evidence").mkdir()
        (self.root / "docs/evidence/T001.md").write_text("Escrito pela sessão\n")
        done = ("T001 | TODO +", "T001 | DONE +"), ("first | evidence", "first | [AGUARDA_HUMANO] ouvir")
        for changes, message in (
            ((("T001 | TODO + ACEITE_PENDENTE", "T001 | DONE"),), "T001.*aceite"),
            ((("T001 | TODO + ACEITE_PENDENTE", "T001 | DONE + ACEITO"),
              ("first | evidence", "first | [Aceite](evidence/T001.md)")), "T001.*aceite"),
            ((*done, ("| T001 | complete", "| T001:tecnica | complete")), "T002.*T001"),
            ((*done, ("| T001 | complete", "| — | complete")), "T002.*T001"),
            ((*done, ("| T001:aceite |", "| T001:tecnica |")), "T003.*T001"),
        ):
            with self.subTest(changes=changes):
                self.launches.clear()
                self.backlog("T001 | TODO + ACEITE_PENDENTE | — | first | evidence",
                             "T002 | TODO | T001 | complete | evidence",
                             "T003 | TODO | T001:aceite | accepted | evidence")
                with self.assertRaisesRegex(RuntimeError, message):
                    self.simulate(self.deliver(*changes), maximum=3)
                self.assertEqual(len(self.launches), 1)

    def test_session_cannot_remove_task_awaiting_acceptance(self):
        pending = "T001 | DONE + ACEITE_PENDENTE | — | first | [AGUARDA_HUMANO] ouvir"
        self.backlog(pending, "T002 | TODO | T001 | second | evidence", "T003 | TODO | — | independent | evidence")
        with self.assertRaisesRegex(RuntimeError, "T001.*removeu"):
            self.simulate(self.deliver((f"| {pending} |\n", ""), ("| T001 | second", "| — | second"),
                                       ("T003 | TODO", "T003 | DONE"), task="T003"), maximum=2)
        self.assertEqual(len(self.launches), 1)

    def test_split_cannot_rewire_dependent_as_technical(self):
        self.backlog("T001 | TODO | — | first | evidence", "T002 | TODO | T001 | second | evidence")
        with self.assertRaisesRegex(RuntimeError, "T002.*T050"):
            self.simulate(self.deliver(
                ("T001 | TODO", "T001 | DONE"), ("first | evidence", "first | [CONTINUA:T050] residual"),
                ("| T001 | second | evidence |\n",
                 "| T050:tecnica | second | evidence |\n| T050 | TODO | T001 | rest | [AGUARDA_HUMANO] fones |\n")))

    def test_split_of_task_with_pending_acceptance_still_rewires_dependents(self):
        self.backlog("T001 | TODO + ACEITE_PENDENTE | — | first | evidence", "T002 | TODO | T001 | second | evidence")
        with self.assertRaisesRegex(RuntimeError, "dependência da continuação"):
            self.simulate(self.deliver(
                ("T001 | TODO", "T001 | DONE"),
                ("first | evidence |\n", "first | [CONTINUA:T050] [AGUARDA_HUMANO] ouvir |\n"
                                         "| T050 | TODO | T001 | rest | [AGUARDA_HUMANO] fones |\n")))

    def test_recorded_acceptance_requires_existing_evidence(self):
        self.backlog("T001 | DONE + ACEITO | — | first | [Aceite](evidence/T001.md)",
                     "T002 | TODO | T001:aceite | second | evidence")
        for dry_run in (True, False):
            with self.assertRaisesRegex(RuntimeError, "T001.*evidence/T001.md"):
                self.simulate(dry_run=dry_run)
        self.assertEqual(self.launches, [])
