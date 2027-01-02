"""Resume interrupted cycles on the fixture of the role flow, with real Git, real gates and simulated sessions."""
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import unittest
from unittest.mock import patch

from providers import HARNESSES, Agent, HarnessError
from runner.cycle import cycle
from runner.delivery import handoff_checks
from runner.delivery.delivery import Delivery
from runner.machine import state
from runner.machine.state import StateError
from delivery_case import (BACKLOG, CAUSE, DEVELOPER, FULL, OLD_TEST, PLAN_LISTS, PLANNER, RED_TEST, REVIEWER, ROLES, TESTER,
                           DeliveryCase, case, declare, finding, judge)
from test_state import CYCLE, Recorder

CORRECTED = FULL + [DEVELOPER, REVIEWER]
POINTS = ("before", "during", "after")
# Fields of a handoff written before the version 0.3.0, over the defaults of the fixture.
EARLIER = {PLANNER: {"files": ["product.py"], **dict.fromkeys(PLAN_LISTS)},
           TESTER: dict.fromkeys(("tests", "fixtures", "limitations")),
           DEVELOPER: dict.fromkeys(("decisions", "deviations", "components", "tests_added"))}


def interrupt():
    raise KeyboardInterrupt


def number(session):
    return int(Path(session["handoff"]).name.split("-")[0])


class ResumeCase(DeliveryCase):
    """Fixture of interrupted cycles. It has no test of its own."""

    def setUp(self):
        super().setUp()
        self.directory = self.root / ".git" / state.DIRECTORY
        self.current = self.directory / state.CURRENT
        self.recoveries = 2

    def execute(self, stop=None, **overrides):
        """Start a cycle. Stop interrupts it at a session: before it is recorded, during it or after its commit."""
        self.execution = Recorder(self.directory, {**CYCLE, "base": self.git("rev-parse", "HEAD"), "authorizations": {
            "recoveries": self.recoveries, "logs": False, "overage": self.allow_overage}})
        self.before_action = self.after_commit = lambda: None
        if stop:
            self.arm(*stop)
        return self.run_task(**overrides)

    def arm(self, session, point):
        def at(reached):
            if reached == session:
                raise KeyboardInterrupt

        if point == "before":
            real = self.execution.open
            self.execution.open = lambda role, base, sessions, attempt: (at(sessions), real(role, base, sessions, attempt))
        elif point == "during":
            self.before_action = lambda: at(len(self.sessions))
        else:
            self.after_commit = lambda: at(len(self.sessions))

    def interrupted(self, stop, **overrides):
        with self.assertRaises(KeyboardInterrupt):
            self.execute(stop, **overrides)
        self.first = list(self.sessions)
        self.sessions.clear()

    def recorded(self):
        """Read the record as the controller of a new process does, with the authorizations of this one."""
        document = cycle.recorded_execution(state.Execution(self.directory))
        fixed = state.fixed_cycle(document)
        fixed["authorizations"] = {**fixed["authorizations"], "logs": False, "overage": self.allow_overage}
        return document, Recorder(self.directory, fixed)

    def resume(self, **overrides):
        document, self.execution = self.recorded()
        self.before_action = self.after_commit = lambda: None
        return self.run_task(resume=document, selected=document["cycle"]["selection"],
                             limit=document["cycle"]["limit"], **overrides)

    def preview(self):
        """Run --resume --dry-run, which may neither open a session nor repeat evidence."""
        def unused(*_):
            self.fail("o dry-run não abre sessão nem repete evidência")

        document, execution = self.recorded()
        agents = {role: Agent(HARNESSES["claude-code"], f"model-{role}") for role in ROLES}
        delivery = Delivery(self.root, agents, unused, unused, unused, recoveries=self.recoveries,
                            allow_overage=self.allow_overage, execution=execution)
        before = (self.current.read_bytes(), self.git("rev-parse", "HEAD"), self.git("status", "--porcelain"))
        with contextlib.redirect_stdout(io.StringIO()) as output:
            cycle.run(self.root, document["cycle"]["limit"], True, None, delivery=delivery, check_clean_git=unused,
                      execution=execution, resume=document)
        self.assertEqual((self.current.read_bytes(), self.git("rev-parse", "HEAD"), self.git("status", "--porcelain")),
                         before)
        return output.getvalue()

    def load(self):
        return json.loads(self.current.read_text())

    def forge(self, change):
        document = self.load()
        change(document["task"], document)
        self.current.write_text(json.dumps(document))

    def assertRefused(self, message, stopped=None, **overrides):
        """No session opens. Nothing is written, except the state and cause given in stopped."""
        before = self.current.read_bytes() if self.current.exists() else None
        self.sessions.clear()
        with self.assertRaisesRegex(RuntimeError, message):
            self.resume(**overrides)
        self.assertEqual(self.sessions, [])
        kept = self.current.read_bytes() if self.current.exists() else None
        self.assertEqual((self.load()["state"], self.load()["cause"]) if stopped else kept, stopped or before)

    def rewind(self, commit):
        """Return to a commit without any record, so the next case starts over."""
        self.git("reset", "-q", "--hard", commit)
        self.git("clean", "-fdq")
        shutil.rmtree(self.directory, ignore_errors=True)
        self.sessions.clear()

    # Sessions that decide from the project what is left to do, so a resumed one can repeat its role.
    def build(self):
        if "Correção dirigida:" in self.sessions[-1]["prompt"]:
            self.write("product.py", self.read("product.py").replace("sum(values)", "sum(values or ())"))
            self.hand(DEVELOPER, resolutions=[{"finding": "R1", "action": "trata vazio"}])
        else:
            self.implement()

    def correct_once(self):
        if "sum(values or ())" in self.read("product.py"):
            self.review()
        else:
            self.request_changes("R1")

    def ungreen(self):
        self.implement()
        self.replace("product.py", "sum(values)", "0")


class InterruptionTests(ResumeCase):
    def assertResumes(self, roles, sessions, flow=lambda: {}):
        """Interrupt the given sessions at every point. Only what no commit had delivered opens again."""
        start = self.git("rev-parse", "HEAD")
        for session in sessions:
            for point in POINTS:
                role = roles[session - 1]
                with self.subTest(role=role, session=session, point=point):
                    self.rewind(start)
                    self.interrupted((session, point), **flow())
                    self.assertEqual([item["role"] for item in self.first], roles[:session - (point == "before")])
                    result, output = self.resume(**flow())
                    opened = roles[session - (point != "after" or role == REVIEWER):]
                    self.assertEqual((result, self.roles()), (0, opened))
                    # A recorded session keeps its number, even when it left nothing behind.
                    numbers = [number(item) - session - (point != "before") for item in self.sessions]
                    self.assertEqual(numbers, list(range(len(opened))))
                    self.assertEqual(self.evidence(output), self.expected_evidence(roles, session, point))
                    document = self.load()
                    self.assertEqual((document["state"], document["cause"], document["task"]["stage"]),
                                     ("finished", None, "done"))
                    self.assertEqual(document["task"]["approved_commit"], self.git("rev-parse", "HEAD"))
                    self.assertIn("| T001 | DONE |", self.read(BACKLOG))

    @staticmethod
    def evidence(output):
        """RED and GREEN executions before the first resumed session."""
        before = output.split("Nova sessão", 1)[0]
        return before.count("RED · gate unit"), before.count("Gate unit · task")

    @staticmethod
    def expected_evidence(roles, session, point):
        role = roles[session - 1]
        if point == "after" and role == TESTER:
            return 1, 0  # RED judges what the commit delivered.
        if point != "after" and role == DEVELOPER and session > 1 and roles[session - 2] == TESTER:
            return 1, 0
        if session == 1 and point != "after":
            return 0, 0  # HEAD is the commit that the cycle already approved.
        return 0, 1

    def test_each_role_reopens_alone_and_accepted_stages_are_not_repeated(self):
        self.assertResumes(FULL, (1, 2, 3, 4))

    def test_directed_correction_reopens_at_the_pending_session(self):
        self.assertResumes(CORRECTED, (4, 5, 6), lambda: {DEVELOPER: [self.build] * 3, REVIEWER: [self.correct_once] * 3})

    def test_plan_0_1_0_accepted_before_the_promotion_is_numbered_by_position(self):
        criteria = [{"criterion": f"critério {number}", "verification": RED_TEST} for number in (1, 2)]
        judged = [{"criterion": f"C{number}", "status": "proven", "evidence": "e"} for number in (1, 2)]
        # The earlier runtime accepted a plan 0.1.0 and stopped before the review.
        with patch.object(handoff_checks, "HANDOFF_VERSION", "0.1.0"):
            self.interrupted((4, "before"), **{
                PLANNER: [lambda: self.plan(version="0.1.0", criteria=criteria, **EARLIER[PLANNER])],
                TESTER: [lambda: self.red(version="0.1.0", **EARLIER[TESTER])],
                DEVELOPER: [lambda: self.implement(version="0.1.0", **EARLIER[DEVELOPER])]})
        result, _ = self.resume(**{REVIEWER: [lambda: self.review(criteria=judged)]})
        self.assertEqual((result, self.roles()), (0, [REVIEWER]))
        self.assertEqual(self.fields("Critérios do plano"), ["C1, C2"])

    def test_review_0_3_0_accepted_before_the_promotion_returns_every_finding(self):
        earlier = {"version": "0.3.0"}  # C9: the recorded review keeps the rule of its version: a medium finding blocks.
        with patch.object(handoff_checks, "HANDOFF_VERSION", "0.3.0"):
            self.interrupted((5, "before"), **{
                PLANNER: [lambda: self.plan(**earlier, files=[{"path": "product.py", "symbols": [], "reason": "soma"}])],
                TESTER: [lambda: self.red(**earlier)],
                DEVELOPER: [lambda: self.implement(**earlier)],
                REVIEWER: [lambda: self.review(**earlier, verdict="changes_requested",
                                               findings=[finding("R1", "medium")])]})
        result, _ = self.resume(**{DEVELOPER: [self.correct]})
        self.assertEqual((result, self.roles()), (0, [DEVELOPER, REVIEWER]))
        self.assertIn("R1", self.fields("Achados da revisão anterior", 0)[0])

    def test_plan_0_2_0_accepted_before_the_promotion_keeps_its_ids(self):
        criteria = [{"id": f"C{number}", "criterion": f"critério {number}", "verification": RED_TEST} for number in (1, 2)]
        judged = [{"criterion": f"C{number}", "status": "proven", "evidence": "e"} for number in (1, 2)]
        # The runtime before T033 accepted handoffs 0.2.0 and stopped before the review.
        with patch.object(handoff_checks, "HANDOFF_VERSION", "0.2.0"):
            self.interrupted((4, "before"), **{
                PLANNER: [lambda: self.plan(version="0.2.0", criteria=criteria, **EARLIER[PLANNER])],
                TESTER: [lambda: self.red(version="0.2.0", **EARLIER[TESTER])],
                DEVELOPER: [lambda: self.implement(version="0.2.0", **EARLIER[DEVELOPER])]})
        result, _ = self.resume(**{REVIEWER: [lambda: self.review(criteria=judged)]})
        self.assertEqual((result, self.roles()), (0, [REVIEWER]))
        self.assertEqual(self.fields("Critérios do plano"), ["C1, C2"])
        self.assertEqual(self.fields("Arquivos fora do plano sem desvio declarado"), ["não verificado"])

    def test_waived_red_and_trivial_task_resume(self):
        accepted = {"approved": True, "reason": "procede"}

        def review():
            self.review(exception=accepted)

        start = self.git("rev-parse", "HEAD")
        self.assertResumes([PLANNER, DEVELOPER, REVIEWER], (2,), lambda: {
            PLANNER: [lambda: self.plan(exception="sem comportamento testável")], REVIEWER: [review] * 2})
        self.rewind(start)
        self.backlog("T001 | TODO | — | corrigir texto | [TRIVIAL] só texto. total soma a lista")
        self.assertResumes([DEVELOPER, REVIEWER], (1,), lambda: {REVIEWER: [review] * 2})

    def test_recovery_in_progress_keeps_its_count_and_the_initial_commit_of_the_role(self):
        missing = lambda name: lambda: self.implement(evidence=[f"docs/evidence/{name}.md"])
        start = self.git("rev-parse", "HEAD")
        for point in POINTS:
            with self.subTest(point=point):
                self.rewind(start)
                self.interrupted((4, point), developer=[missing("a")])
                initial = self.first[2]["before"]
                result, _ = self.resume()
                self.assertEqual((result, self.roles()), (0, [DEVELOPER, REVIEWER][point == "after":]))
                self.assertEqual(self.fields("Commit inicial do papel", 0), [initial][point == "after":])
                # The interruption spent no recovery.
                self.assertEqual(self.load()["task"]["recoveries_left"], 1)
        with self.subTest("a recuperação restante continua uma"):
            self.rewind(start)
            self.interrupted((4, "during"), developer=[missing("a")])
            with self.assertRaisesRegex(RuntimeError, "limite de 2 recuperações"):
                self.resume(developer=[missing("b"), missing("c")])
            self.assertEqual(self.roles(), [DEVELOPER, DEVELOPER])
            self.assertEqual(self.load()["task"]["recoveries_left"], 0)
            self.assertNotIn("Retomada do ciclo", self.sessions[-1]["prompt"])

    def test_wait_for_a_person_recorded_before_the_interruption_ends_without_sessions(self):
        def wait():
            self.state("BLOCKED")
            self.replace(BACKLOG, "total soma a lista", "[AGUARDA_HUMANO] autorizar captura")

        start = self.git("rev-parse", "HEAD")
        for name in ("depois do commit da sessão", "durante a verificação"):
            with self.subTest(name):
                self.rewind(start)
                if name == "depois do commit da sessão":
                    self.interrupted((1, "after"), technical_planner=[wait])
                else:
                    with patch.object(Recorder, "conclude", lambda *_: interrupt()):
                        self.interrupted(None, technical_planner=[wait])
                    self.assertEqual(self.load()["task"]["stage"], "verification")
                self.assertIn("Nenhuma sessão: a tarefa aguarda uma pessoa", self.preview())
                result, output = self.resume()
                self.assertEqual((result, self.roles()), (2, []))
                self.assertIn("aguardam ação humana: T001.", output.replace(";", "."))
                document = self.load()
                self.assertEqual((document["state"], document["cause"], document["task"]["stage"]),
                                 ("finished", "human", "human_wait"))

    def test_pendencies_of_earlier_tasks_survive_an_interruption(self):
        self.backlog("T002 | TODO | — | captura | autorizar microfone",
                     "T003 | TODO | T002 | transcrição | aceite",
                     "T001 | TODO | — | somar valores | total soma a lista")

        def wait():
            self.replace(BACKLOG, "| T002 | TODO |", "| T002 | BLOCKED |")
            self.replace(BACKLOG, "autorizar microfone", "[AGUARDA_HUMANO] autorizar microfone")
            self.commit("docs(T002): aguardar a autorização")
            # The session commit of the fixture needs a change of its own.
            self.write("docs/PROGRESS.md", "T002 aguarda uma pessoa\n")

        start = self.git("rev-parse", "HEAD")
        for name, selected, dependencies in (("com seleção", ["T002", "T003", "T001"], "T003 (depende de T002)"),
                                             ("sem seleção", None, "nenhuma")):
            with self.subTest(name):
                self.rewind(start)
                # T002 waits after its planner, so the fourth session is the developer of T001.
                self.interrupted((4, "during"), selected=selected, limit=3, technical_planner=[wait])
                result, output = self.resume()
                self.assertEqual((result, self.roles()), (2, [DEVELOPER, REVIEWER]))
                self.assertIn(f"Pendências: aguardam ação humana: T002; dependências: {dependencies}.", output)


class ConfirmationTests(ResumeCase):
    """A stage of the record counts as accepted only with the ref that the Runner wrote when it accepted it."""

    def weaken(self):
        """Change the test of the tester so that any total passes, while RED still fails for the declared cause."""
        self.write(RED_TEST, case("Total", "self.assertEqual(product.total([1, 2]) and 3, 3)"))

    def test_refused_delivery_marked_as_accepted_opens_no_review(self):
        def undeclared():
            self.implement(evidence=["docs/evidence/inexistente.md"])
            self.weaken()

        self.recoveries = 0
        with self.assertRaisesRegex(RuntimeError, "Testes sem justificativa"):
            self.execute(developer=[undeclared])
        head = self.git("rev-parse", "HEAD")

        def claim(task, _):
            task["roles"][-1].update(commit=head, handoff="docs/handoffs/T001/3-developer.json")
            task.update(stage=REVIEWER, approved_commit=head)

        self.forge(claim)
        self.assertRefused("o Runner não confirma o aceite de developer")

    def test_test_only_commit_of_the_developer_is_not_the_tester_stage(self):
        self.interrupted((3, "after"), developer=[self.weaken])
        head = self.git("rev-parse", "HEAD")

        def attribute(task, _):
            task["roles"][1]["commit"] = task["roles"][2]["base"] = head

        self.forge(attribute)
        self.assertRefused("o Runner não confirma o aceite de tester")

    def test_record_cannot_drop_an_accepted_stage(self):
        self.interrupted((3, "after"), developer=[self.weaken])

        def drop(task, _):
            task["roles"].pop()
            task["roles"][-1].update(handoff=None, commit=None)
            # The session number of the dropped stage, as if the Runner had stopped before recording its acceptance.
            task.update(stage=TESTER, sessions=2)

        self.forge(drop)
        self.assertRefused("o Runner confirmou um aceite que o estado não traz")

    def test_runner_stopped_between_the_confirmation_and_the_state_is_resumed(self):
        accept = Recorder.accept

        def stopped(session, written):
            def stop(execution, handoff, *args, **fields):
                reached = handoff.startswith(f"docs/handoffs/T001/{session}-")
                if written or not reached:
                    accept(execution, handoff, *args, **fields)
                if reached:
                    interrupt()

            return patch.object(Recorder, "accept", stop)

        flow = lambda: {DEVELOPER: [self.build] * 3, REVIEWER: [self.correct_once] * 3}
        start = self.git("rev-parse", "HEAD")
        for session in range(1, len(CORRECTED) + 1):
            for written in (False, True):
                with self.subTest(session=session, written=written):
                    self.rewind(start)
                    with stopped(session, written):
                        self.interrupted(None, **flow())
                    # The accepted session does not repeat, except for an approval, which is always reviewed again.
                    pending = CORRECTED[min(session, len(CORRECTED) - 1):]
                    self.assertIn(f"Próxima sessão: {pending[0]} · ", self.preview())
                    # A second interruption finds a record that agrees with the refs.
                    with self.assertRaises(KeyboardInterrupt):
                        self.resume(**{pending[0]: [interrupt]})
                    self.sessions.clear()
                    result, _ = self.resume(**flow())
                    self.assertEqual((result, self.roles()), (0, pending))
                    self.assertEqual(self.load()["task"]["stage"], "done")

    def test_state_and_refs_written_before_the_executions_are_resumed_as_they_are(self):
        base = self.git("rev-parse", "HEAD")
        roles = ("technical_planner", "tester", "developer", "reviewer")
        agents = {role: {"harness": "claude-code", "model": f"model-{role}", "effort": None} for role in roles}
        moment = "2026-12-20T10:00:00Z"
        document = {
            "version": "0.1.0", "state": "interrupted", "cause": "interrupted", "updated_at": moment,
            "cycle": {"project": "/projeto", "branch": "main", "base": base, "runtime": "b" * 40,
                      "harness": "claude-code",
                      "authorizations": {"recoveries": 2, "logs": False, "overage": False},
                      "selection": None, "queue": None, "limit": 1, "started": 1},
            "task": {"id": "T001", "attempt": 1, "started_at": moment, "base": base, "stage": "technical_planner",
                     "roles": [], "sessions": 0, "session": None, "red": None, "correction": None,
                     "approved_commit": base, "recoveries_left": 2, "corrections_left": 2, "agents": agents}}
        directory = self.root / ".git/flexus-state"
        directory.mkdir(mode=0o700)
        (directory / "current.json").write_text(json.dumps(document), encoding="utf-8")
        self.git("update-ref", "refs/flexus/cycle-base", base)
        self.git("update-ref", "refs/flexus/task-base/T001", base)
        self.sessions.clear()
        self.resume()
        self.assertEqual(json.loads((directory / "current.json").read_text())["task"]["stage"], "done")
        self.assertEqual(self.git("rev-parse", "refs/flexus/completed/T001"), self.git("rev-parse", "HEAD"))

    def test_new_attempt_does_not_inherit_the_confirmations_of_the_previous_one(self):
        start = self.git("rev-parse", "HEAD")
        self.recoveries = 0
        with self.assertRaisesRegex(RuntimeError, "Gate unit falhou"):
            self.execute(developer=[self.ungreen])
        # A person takes the delivery back without rewriting history, so its commits are still behind HEAD.
        self.git("rm", "-rq", ".")
        self.git("checkout", start, "--", ".")
        self.commit("docs(T001): devolver a tarefa")
        self.sessions.clear()
        self.interrupted((2, "during"))
        result, _ = self.resume()
        self.assertEqual((result, self.roles()), (0, list(ROLES[1:])))


class EvidenceTests(ResumeCase):
    def test_approved_commit_of_the_record_never_replaces_the_gates(self):
        self.interrupted((3, "after"), developer=[self.ungreen])
        head = self.git("rev-parse", "HEAD")

        def claim(task, _):
            task["roles"][-1].update(commit=head, handoff="docs/handoffs/T001/3-developer.json")
            task.update(stage=REVIEWER, approved_commit=head)

        self.forge(claim)
        self.assertRefused("o Runner não confirma o aceite de developer")
        self.git("update-ref", "refs/flexus/accepted/T001/3-developer", head)
        self.assertRefused("Gate unit falhou", stopped=("stopped", "delivery"))  # With the ref forged too, the gates judge HEAD.

    def test_red_that_passes_opens_no_developer(self):
        def red():
            self.red()
            self.write(RED_TEST, case("Total", "import os; self.assertEqual(product.total([1, 2]) or "
                                               "int(os.environ.get('FLEXUS_GREEN', '0')), 3)"))

        self.interrupted((3, "before"), tester=[red])
        with patch.dict(os.environ, FLEXUS_GREEN="3"):
            self.assertRefused("RED não confirmado: o gate unit passou", stopped=("stopped", "delivery"))

    def test_approval_that_no_process_confirmed_is_reviewed_again(self):
        self.interrupted((4, "after"))
        self.assertIn("| T001 | DONE |", self.read(BACKLOG))
        head, saved = self.git("rev-parse", "HEAD"), self.current.read_bytes()

        def accepted(task, _):
            task["roles"][-1].update(commit=head, handoff="docs/handoffs/T001/4-reviewer.json")
            task.update(stage="verification")

        for name, change in (("como foi gravado", lambda *_: None),
                             ("em verificação", lambda task, _: task.update(stage="verification")),
                             ("com a revisão aceita", accepted)):
            with self.subTest(name):
                self.git("reset", "-q", "--hard", head)
                self.current.write_bytes(saved)
                self.forge(change)
                self.sessions.clear()
                result, _ = self.resume()
                self.assertEqual((result, self.roles()), (0, [REVIEWER]))
                self.assertNotIn("4-reviewer.json", self.fields("Handoffs anteriores")[0])
                self.assertIn("\nBacklog em DONE por revisão não aceita", self.sessions[0]["prompt"])
        with self.subTest("concluída sem revisão registrada"):
            self.git("reset", "-q", "--hard", head)
            self.current.write_bytes(saved)
            self.forge(lambda task, _: (task["roles"].pop(), task.update(stage="done")))
            self.assertRefused("há commits sem papel aberto|não a confirmam")

    def test_unverified_done_reopens_review_and_checks_its_final_commit(self):
        self.interrupted((4, "after"))
        head = self.git("rev-parse", "HEAD")

        def claim(task, _):
            task["roles"][-1].update(commit=head, handoff="docs/handoffs/T001/4-reviewer.json")
            task.update(stage="done", approved_commit=head)

        self.forge(claim)
        self.assertIn("Próxima sessão: reviewer", self.preview())
        self.extra_gates = [{"id": "final", "python": ["-c", "from pathlib import Path; "
                             "assert not Path('docs/handoffs/T001/5-reviewer.json').exists()"]}]
        with self.assertRaisesRegex(RuntimeError, "Gate final falhou"):
            self.resume()
        self.assertEqual(self.roles(), [REVIEWER])
        self.assertEqual(self.fields("Commits não aceitos"), [head])
        self.assertEqual(self.load()["task"]["stage"], "verification")

        # The next interruption left an accepted verdict again, so another reviewer is needed.
        self.extra_gates = []
        self.sessions.clear()
        result, _ = self.resume()
        self.assertEqual((result, self.roles(), number(self.sessions[0])), (0, [REVIEWER], 6))
        self.assertEqual([stage["role"] for stage in self.load()["task"]["roles"]], FULL)

    def test_commit_of_one_role_is_never_accepted_as_another(self):
        self.interrupted((4, "before"))

        def attribute(task, _):
            developer = task["roles"].pop()
            task["roles"][-1]["commit"] = developer["commit"]
            task.update(stage=DEVELOPER)

        self.forge(attribute)
        self.assertRefused("a etapa aceita de tester alterou arquivos fora do papel: .*product.py")


class ConclusionTests(ResumeCase):
    def interrupt_after_conclusion(self, **options):
        conclude = Recorder.conclude

        def after(execution, outcome, head):
            conclude(execution, outcome, head)
            interrupt()

        with patch.object(Recorder, "conclude", after):
            self.interrupted(None, **options)

    def test_commits_after_a_verified_task_without_open_role_are_refused(self):
        self.interrupt_after_conclusion()
        self.write("docs/PROGRESS.md", "mudança posterior\n")
        self.commit("docs(T001): ajuste depois da revisão")
        self.assertRefused("há commits sem papel aberto")

    def test_concluded_task_finishes_cycle_without_opening_next_task(self):
        start = self.git("rev-parse", "HEAD")
        for options in ({}, {"limit": 2, "selected": ["T001"]}, {"limit": 2}):
            with self.subTest(options=options):
                self.rewind(start)
                self.interrupt_after_conclusion(**options)
                self.assertEqual(self.load()["task"]["stage"], "done")
                head = self.git("rev-parse", "HEAD")
                result, _ = self.resume()
                self.assertEqual((result, self.roles()), (0, []))
                self.assertEqual((self.load()["state"], self.load()["task"]["approved_commit"]), ("finished", head))
                self.assertFalse((self.directory / "T001-1.json").exists())
                self.assertRefused("a execução registrada está finished")

    def test_unverified_human_wait_preserves_state_when_gates_or_backlog_refuse(self):
        start = self.git("rev-parse", "HEAD")
        for gated, message in ((True, "Gate unit falhou"), (False, r"a sessão marcou \[TRIVIAL\]")):
            with self.subTest(gated=gated):
                self.rewind(start)

                def wait():
                    if not gated:
                        self.implement()
                    self.state("BLOCKED")
                    marker = "" if gated else "[TRIVIAL] escolha do papel. "
                    self.replace(BACKLOG, "total soma a lista",
                                 f"{marker}[AGUARDA_HUMANO] autorizar captura")

                self.interrupted((3, "after"), developer=[wait])
                self.assertRefused(message)


class DivergenceTests(ResumeCase):
    def setUp(self):
        super().setUp()
        self.backlog("T001 | TODO | — | somar valores | total soma a lista", "T002 | TODO | — | outra | aceite")

    def person(self, path, text, title="fix(T001): ajuste"):
        self.write(path, text)
        self.commit(title)

    def test_each_divergence_is_refused_with_its_cause(self):
        self.interrupted((3, "during"))
        head, saved = self.git("rev-parse", "HEAD"), self.current.read_bytes()
        planner, tester = (stage["commit"] for stage in self.load()["task"]["roles"][:2])
        plan, red = (f"docs/handoffs/T001/{name}.json" for name in ("1-technical_planner", "2-tester"))

        def other_branch():
            self.git("reset", "-q", "--hard", planner)
            self.person("docs/PROGRESS.md", "outro caminho\n")

        def removed():
            self.git("rm", "-q", plan)
            self.commit("fix(T001): remover plano")

        def forged(change):
            return lambda: self.forge(change)

        for name, change, message in (
            ("árvore suja", lambda: self.write("rascunho.txt", "x\n"), "não commitadas"),
            ("handoff removido", removed, "1-technical_planner.json foi removido ou alterado"),
            ("handoff alterado", lambda: self.person(red, self.read(red) + "\n"), "2-tester.json foi removido ou alterado"),
            ("HEAD fora da linha", other_branch, "o HEAD não descende do commit aceito de tester"),
            ("intervalo aceito", forged(lambda task, _: task["roles"][1].update(base=task["base"])),
             "não se encadeiam em tester"),
            ("intervalo pendente", forged(lambda task, _: task["roles"][2].update(base=planner)),
             "não se encadeiam em developer"),
            ("etapa pendente", forged(lambda task, _: task.update(stage=REVIEWER)), "não segue dos handoffs aceitos"),
            ("numeração", forged(lambda task, _: task.update(sessions=1)), "2-tester.json não segue a numeração"),
            ("commit inicial do ciclo", forged(lambda _, document: document["cycle"].update(base=head)),
             "não descende do commit inicial do ciclo"),
            ("base do ciclo trocada por uma anterior", forged(lambda _, document: document["cycle"].update(
                base=self.git("rev-parse", f"{document['cycle']['base']}^"))), "difere do que o Runner guardou"),
            ("commit inexistente", forged(lambda task, _: task["roles"][0].update(commit="f" * 40)),
             "não se encadeiam em technical_planner"),
            ("outra tarefa em andamento", lambda: self.person(
                BACKLOG, self.read(BACKLOG).replace("T002 | TODO", "T002 | IN_PROGRESS")), "IN_PROGRESS.*T002"),
            ("tarefa devolvida", lambda: self.person(
                BACKLOG, self.read(BACKLOG).replace("T001 | IN_PROGRESS", "T001 | TODO")), "a tarefa está TODO no backlog"),
            ("tarefa adiada", lambda: self.person(
                BACKLOG, self.read(BACKLOG).replace("T001 | IN_PROGRESS", "T001 | DEFERRED")), "está DEFERRED"),
        ):
            with self.subTest(name):
                self.git("reset", "-q", "--hard", head)
                self.git("clean", "-fdq")
                self.current.write_bytes(saved)
                change()
                self.assertRefused(message)

    def test_missing_ended_or_unreadable_records_are_refused(self):
        self.assertRefused("não há execução registrada")
        self.interrupted((3, "during"))
        document = self.load()
        for content, message in (("{", "JSON inválido"), (json.dumps({**document, "version": "0.2.0"}), "versão"),
                                 (json.dumps({**document, "state": "finished"}), "está finished"),
                                 (json.dumps({**document, "state": "cancelled"}), "está cancelled")):
            with self.subTest(message=message):
                self.current.write_text(content)
                self.assertRefused(message)

    def test_reading_the_record_changes_nothing(self):
        execution = state.Execution(self.directory)
        self.assertIsNone(execution.load())
        self.assertFalse(self.directory.exists())
        self.interrupted((1, "during"))
        self.directory.chmod(0o750)
        self.assertEqual(execution.load()["task"]["id"], "T001")
        self.assertEqual(self.directory.stat().st_mode & 0o777, 0o750)
        link = self.root / ".git/atalho"
        link.symlink_to(self.directory)
        with self.assertRaisesRegex(StateError, "link simbólico"):
            state.Execution(link).load()

    def test_invalid_accepted_handoff_is_refused(self):
        self.interrupted((1, "after"), technical_planner=[lambda: self.plan(extra=1)])
        head = self.git("rev-parse", "HEAD")
        self.forge(lambda task, _: (task["roles"][0].update(commit=head, handoff="docs/handoffs/T001/1-technical_planner.json"),
                                    task.update(stage=TESTER)))
        self.assertRefused("handoff aceito inválido")

    def test_stage_that_the_flow_does_not_reach_is_refused(self):
        self.interrupted((2, "before"), technical_planner=[lambda: self.plan(exception="sem comportamento")])
        planner = self.git("rev-parse", "HEAD")
        self.sessions.append({"handoff": "docs/handoffs/T001/2-tester.json"})
        self.red()
        self.commit("test(T001): etapa forjada")
        self.forge(lambda task, _: (task["roles"].append({
            "role": TESTER, "base": planner, "handoff": "docs/handoffs/T001/2-tester.json",
            "commit": self.git("rev-parse", "HEAD")}), task.update(stage=DEVELOPER, sessions=2)))
        # The order is checked even when the ref of the forged stage is there.
        self.git("update-ref", "refs/flexus/accepted/T001/2-tester", self.git("rev-parse", "HEAD"))
        self.assertRefused("etapas fora de ordem: tester registrado onde o fluxo exige developer")

    def test_exhausted_corrections_are_refused(self):
        with self.assertRaisesRegex(RuntimeError, "não aprovada após 2 correções"):
            self.execute(developer=[self.build] * 3, reviewer=[lambda: self.request_changes("R1")] * 3)
        self.assertRefused("as correções se esgotaram")


class StartingPointTests(ResumeCase):
    def partial(self):
        self.state("IN_PROGRESS")
        self.write("product.py", self.read("product.py").replace("return 0", "return sum(values)"))

    def test_commits_of_the_interrupted_session_are_not_a_delivery(self):
        self.interrupted((3, "after"), developer=[self.partial])
        partial = self.git("rev-parse", "HEAD")
        result, output = self.resume(developer=[lambda: self.write("docs/PROGRESS.md", "sem handoff\n")])
        self.assertEqual((result, self.roles()), (0, [DEVELOPER, DEVELOPER, REVIEWER]))
        self.assertIn("recuperação 1 de 2", output)
        self.assertEqual(self.fields("Commits não aceitos", 0), [partial])
        self.assertIn("não gravou docs/handoffs/T001/4-developer.json", self.sessions[1]["prompt"])
        self.assertEqual(self.fields("Commits não aceitos", 1), [])

    def test_commits_that_the_role_could_not_make_are_refused(self):
        start = self.git("rev-parse", "HEAD")

        def outside():
            self.plan()
            self.write("product.py", "alterado = True\n")

        for name, stop, title, message in (
            ("fora do escopo", (1, "after"), None, "não aceitos de technical_planner alteram.*: product.py"),
            ("sem o ID", (3, "during"), "wip", "commits sem T001 no título"),
            ("outra tarefa", (3, "during"), "feat(T002): outra", "commits sem T001 no título"),
            ("sem papel aberto", (2, "before"), "fix(T001): à mão", "há commits sem papel aberto"),
            ("outro handoff", (3, "during"), "fix(T001): reescrever", "removido ou alterado"),
        ):
            with self.subTest(name):
                self.rewind(start)
                self.interrupted(stop, **({PLANNER: [outside]} if title is None else {}))
                if title:
                    path = "docs/handoffs/T001/2-tester.json" if name == "outro handoff" else "docs/PROGRESS.md"
                    self.write(path, "à mão\n")
                    self.commit(title)
                self.assertRefused(message)

    def test_reverted_product_change_in_an_interrupted_tester_commit_is_refused(self):
        self.interrupted((2, "during"))
        before = self.read("product.py")
        self.write("product.py", "alterado = True\n")
        self.commit("test(T001): alteração fora do papel")
        bad = self.git("rev-parse", "--short=12", "HEAD")
        self.write("product.py", before)
        self.commit("test(T001): restaura produto")
        self.assertEqual(self.git("diff", self.load()["task"]["roles"][-1]["base"], "HEAD"), "")
        self.assertRefused(f"fora do papel em {bad}: product.py")

    def test_task_base_of_the_record_cannot_hide_commits_of_the_interrupted_session(self):
        def outside():
            self.plan()
            # Out of the scope of the planner, and no gate notices it.
            self.write("extra.py", "alterado = True\n")

        self.interrupted((1, "after"), technical_planner=[outside])
        head = self.git("rev-parse", "HEAD")
        self.forge(lambda task, _: (task.update(base=head), task["roles"][0].update(base=head)))
        self.assertRefused("commit inicial da tarefa no estado difere do que o Runner guardou")

    def test_merge_of_an_interrupted_session_counts_what_it_brings_to_the_role(self):
        start = self.git("rev-parse", "HEAD")
        for name, brought in (("dentro do papel", None), ("arquivo de produto no merge", "product.py")):
            with self.subTest(name):
                self.rewind(start)
                self.interrupted((2, "during"))
                branch = self.git("branch", "--show-current")
                # The other branch forked before the plan, which only the first parent of the merge has.
                self.git("switch", "-qC", "paralelo", self.load()["task"]["base"])
                self.write("tests/test_side.py", case("Side", "self.assertTrue(True)"))
                self.commit("test(T001): caso paralelo")
                self.git("switch", "-q", branch)
                self.git("merge", "-q", "--no-ff", "--no-commit", "paralelo")
                if brought:
                    self.write(brought, "alterado = True\n")
                self.commit("test(T001): juntar o caso paralelo")
                if brought:
                    self.assertRefused(f"fora do papel em {self.git('rev-parse', '--short=12', 'HEAD')}: {brought}")
                else:
                    result, _ = self.resume()
                    self.assertEqual((result, self.roles()), (0, list(ROLES[1:])))

    def test_test_changed_by_the_interrupted_session_needs_the_new_declaration(self):
        def weaken():
            self.partial()
            self.write(OLD_TEST, case("Name", "self.assertTrue(product.NAME)"))

        self.recoveries = 0
        self.interrupted((3, "after"), developer=[weaken])
        with self.assertRaisesRegex(RuntimeError, f"Testes sem justificativa: {OLD_TEST}"):
            self.resume()
        self.assertEqual(self.roles(), [DEVELOPER])

    def test_prompts_receive_the_cause_the_commits_and_the_history_of_tests(self):
        def weaken():
            self.partial()
            self.write(OLD_TEST, case("Name", "self.assertTrue(product.NAME)"))

        self.interrupted((3, "after"), developer=[weaken])
        partial, initial = self.git("rev-parse", "HEAD"), self.first[2]["before"]
        verdict = lambda: self.review(test_changes=judge(OLD_TEST))
        result, _ = self.resume(developer=[lambda: self.implement(test_changes=declare(OLD_TEST))], reviewer=[verdict])
        self.assertEqual((result, self.roles()), (0, [DEVELOPER, REVIEWER]))
        self.assertEqual({name: self.fields(name, 0) for name in (
            "Retomada do ciclo", "Commits não aceitos", "Commit inicial do papel",
            "Testes existentes alterados pelo papel")}, {
            "Retomada do ciclo": ["interrupted"], "Commits não aceitos": [partial],
            "Commit inicial do papel": [initial], "Testes existentes alterados pelo papel": [OLD_TEST]})
        # The line is the one of a cycle without interruption, from the initial commit of the role.
        self.assertEqual(self.fields("Mudança em teste existente"), [
            f"{OLD_TEST} · developer · alteração · {initial}..{self.sessions[1]['before']} · "
            f"{self.sessions[0]['handoff']}"])
        self.assertEqual(self.fields("Retomada do ciclo"), [])

    def test_reviewer_and_stopped_cycle_receive_their_cause(self):
        self.interrupted((4, "after"))
        review = self.git("rev-parse", "HEAD")
        # A killed Runner leaves the cycle running and records no cause.
        self.forge(lambda _, document: document.update(state="running", cause=None))
        self.resume()
        self.assertEqual({name: self.fields(name, 0) for name in (
            "Retomada do ciclo", "Commits não aceitos", "Commit inicial do papel",
            "Testes existentes alterados pelo papel")}, {
            "Retomada do ciclo": ["interrupted"], "Commits não aceitos": [review],
            "Commit inicial do papel": [self.first[-1]["before"]],
            "Testes existentes alterados pelo papel": ["nenhum"]})
        self.rewind(self.first[0]["before"])
        self.recoveries = 0
        with self.assertRaisesRegex(RuntimeError, "Gate unit falhou"):
            self.execute(developer=[self.ungreen])
        self.sessions.clear()
        self.resume(developer=[lambda: (self.replace("product.py", "return 0", "return sum(values)"),
                                        self.hand(DEVELOPER))])
        self.assertEqual(self.fields("Retomada do ciclo", 0), ["delivery"])


class OverageTests(ResumeCase):
    def test_recorded_overage_still_needs_authorization(self):
        def failed():
            error = HarnessError("cota", "quota")
            error.overage = True
            raise error

        start = self.git("rev-parse", "HEAD")
        for name, options, pending in (("sessão aceita", {"overage": {1: True}}, FULL[1:]),
                                       ("sessão com erro", {"technical_planner": [failed]}, FULL)):
            with self.subTest(name):
                self.rewind(start)
                self.allow_overage = False
                self.overage = options.pop("overage", {})
                with self.assertRaises(RuntimeError):
                    self.execute(**options)
                self.assertTrue(self.load()["cycle"]["overage"])
                self.overage = {}
                self.assertIn("exige --allow-overage", self.preview())
                self.assertRefused("--allow-overage")
                self.allow_overage = True
                result, _ = self.resume()
                self.assertEqual((result, self.roles()), (0, pending))
                self.assertTrue(self.load()["cycle"]["authorizations"]["overage"])

    def test_record_without_overage_stays_as_before(self):
        self.interrupted((2, "during"))
        self.assertNotIn("overage", self.load()["cycle"])
        self.assertNotIn("--allow-overage", self.preview())


class MessageTests(ResumeCase):
    def run_again(self):
        """Run without --resume on the same project."""
        with contextlib.redirect_stdout(io.StringIO()) as output:
            cycle.run(self.root, 1, True, None, delivery=None, check_clean_git=lambda _: None,
                      execution=state.Execution(self.directory))
        return output.getvalue()

    def test_refusal_names_the_resumable_execution_only_when_it_explains_the_task(self):
        self.backlog("T001 | TODO | — | somar valores | total soma a lista", "T002 | TODO | — | outra | aceite")
        self.interrupted((3, "during"))
        with self.assertRaisesRegex(RuntimeError, r"IN_PROGRESS.*\(T001\).*T001, etapa developer, causa interrupted.*"
                                                  "run --resume"):
            self.run_again()
        for name, change in (("ilegível", lambda: self.current.write_text("{")),
                             ("de outra tarefa", lambda: self.forge(lambda task, _: task.update(id="T002")))):
            with self.subTest(name):
                saved = self.current.read_bytes()
                change()
                with self.assertRaisesRegex(RuntimeError, "IN_PROGRESS") as refusal:
                    self.run_again()
                self.assertNotIn("retomável", str(refusal.exception))
                self.current.write_bytes(saved)

    def test_done_without_accepted_review_is_warned(self):
        self.interrupted((4, "after"))
        self.assertIn("Aviso: T001 está DONE no backlog sem revisão aceita pelo Runner: o ciclo parou na etapa reviewer",
                      self.run_again())
        self.resume()
        self.assertNotIn("Aviso", self.run_again())

    def test_preview_shows_what_opens_and_what_repeats(self):
        self.interrupted((3, "during"))
        output = self.preview()
        for expected in ("etapa developer · causa interrupted", "1-technical_planner.json", "2-tester.json",
                         "Commits não aceitos: nenhum", "repete o RED do tester",
                         "Próxima sessão: developer · Claude Code · model-developer · docs/handoffs/T001/4-developer.json"):
            self.assertIn(expected, output)


if __name__ == "__main__":
    unittest.main()
