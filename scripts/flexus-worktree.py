#!/usr/bin/env python3
"""Gerencie o worktree estável que executa o backlog do Flexus ou de um consumidor."""
from __future__ import annotations

import argparse
from dataclasses import dataclass, replace
from functools import cache
import json
import os
from pathlib import Path
import shlex
import signal
import subprocess
import sys
import time
from typing import Callable

ENTRY = Path("scripts/flexus-worktree.py")
LEGACY = Path("scripts/run-codex-tasks.py")
CATALOG = "quality-gates/dogfood.json"
CONSUMER_CATALOG = "quality-gates/project.json"
METHODOLOGY = "quality-gates/methodology.json"
INSTRUCTIONS = (
    "agents/codex-executor.md",
    "AGENTS.md",
    "docs/WORKFLOW.md",
    "docs/ENGINEERING-STANDARDS.md",
    "methodology/ENGINEERING-STANDARDS.md",
)
# Rules owned by the project whose backlog runs. The other instructions always come from the runtime.
LOCAL_INSTRUCTIONS = ("AGENTS.md", "docs/ENGINEERING-STANDARDS.md")
ROLE_INSTRUCTIONS = {role: f"agents/{role}.md" for role in ("technical_planner", "tester", "developer", "reviewer")}
# The second review of a critical profile follows the instructions of the reviewer, with an agent of its own.
ROLE_INSTRUCTIONS["second_reviewer"] = ROLE_INSTRUCTIONS["reviewer"]
VALIDATED = "refs/flexus/validated"
# The cycle ended in a wait for quota or provider. 2 already reports pending items.
WAITING_EXIT = 3
# The value of limits --executions that removes the maximum.
NO_MAXIMUM = "none"
# Seconds that an immediate request waits for the signaled cycle. Its harness alone may take 10 to end.
SIGNAL_WAIT = 30


def git(root: Path, *args: str, strip: bool = True) -> str:
    result = subprocess.run(
        ["git", *args], cwd=root, capture_output=True,
    )
    if result.returncode:
        message = (result.stderr.strip() or result.stdout.strip()).decode("utf-8", errors="replace")
        raise RuntimeError(f"git {' '.join(args)}: {message}")
    output = result.stdout.decode("utf-8")
    return output.strip() if strip else output


@dataclass(frozen=True)
class Worktrees:
    development: Path
    runtime: Path
    common: Path

    @classmethod
    def locate(cls, source: Path) -> Worktrees:
        fields = git(source, "worktree", "list", "--porcelain", "-z").split("\0")
        development = Path(fields[0].removeprefix("worktree ")).resolve()
        common = Path(git(source, "rev-parse", "--path-format=absolute", "--git-common-dir"))
        from runner import home

        runtime = home.stable(development, common)
        if source not in (development, runtime):
            from runner.runtimes import is_version_worktree

            # A migration interrupted halfway leaves worktrees on both sides.
            home.data(common)
            if not is_version_worktree(runtime, source):
                raise RuntimeError("Use o checkout principal do Flexus ou seu worktree de execução.")
            # The worker of a version treats its own worktree as the runtime.
            runtime = source
        return cls(development, runtime, common)

    @property
    def lock_path(self) -> Path:
        """Lock of Flexus itself. A consumer has its own, in its Git directory."""
        from runner.runtimes import lock_path

        return lock_path(self.common)

    def approved(self, revision: str) -> bool:
        return git(self.development, "for-each-ref", "--format=%(objectname)",
                   f"{VALIDATED}/{revision}") == revision

    def active(self) -> str:
        registered = git(self.development, "worktree", "list", "--porcelain", "-z").split("\0")
        if self.runtime.is_symlink() or f"worktree {self.runtime}" not in registered:
            raise RuntimeError("Runtime ausente ou inválido. Confira `status` e `init`.")
        from runner import reading

        state = reading.checkout(self.runtime, "--ignored")
        revision = state.head or git(self.runtime, "rev-parse", "HEAD")
        if state.branch != "HEAD" or not self.approved(revision):
            raise RuntimeError("O runtime deve estar em um commit validado e com HEAD destacado.")
        if state.dirty:
            raise RuntimeError("O worktree de execução contém alterações locais. Revise o runtime.")
        return revision

    def require_active(self, expected: str) -> None:
        if self.active() != expected:
            raise RuntimeError("O commit do runtime mudou durante a operação.")

    def resolve(self, reference: str) -> str:
        return git(self.development, "rev-parse", "--verify", "--end-of-options", f"{reference}^{{commit}}")


@dataclass(frozen=True)
class Target:
    """Project whose backlog the cycle runs. Base is the commit whose gates, profiles and local rules stay valid."""
    root: Path
    common: Path
    base: str
    consumer: bool = False
    # Directory with the state and the lock: the shared Git directory, or that of an execution in a worktree.
    home: Path | None = None
    # Identifier and principal checkout of an execution in a worktree.
    execution: str | None = None
    origin: Path | None = None

    def __post_init__(self) -> None:
        if self.home is None:
            object.__setattr__(self, "home", self.common)

    @property
    def project(self) -> Path:
        return self.origin or self.root


def require_commit(root: Path, revision: str) -> None:
    from runner import reading

    state = reading.checkout(root)
    head = state.head or git(root, "rev-parse", "HEAD")
    if state.branch == "HEAD" or head != revision:
        raise RuntimeError(f"Valide o HEAD de uma branch em {root}.")
    if state.dirty:
        raise RuntimeError(f"{root} contém alterações locais. Confira git status.")


def locate_consumer(worktrees: Worktrees, root: Path) -> Target:
    if not root.is_dir():
        raise RuntimeError(f"--project-dir não é um diretório: {root}")
    if not root.samefile(git(root, "rev-parse", "--show-toplevel")):
        raise RuntimeError(f"Informe a raiz do repositório Git em --project-dir: {root}")
    common = Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    if common.samefile(worktrees.common):
        raise RuntimeError("--project-dir aponta para o próprio Flexus. Execute o backlog dele sem a opção.")
    return Target(root, common, git(root, "rev-parse", "--verify", "HEAD^{commit}"), consumer=True)


def resumed_target(target: Target, revision: str, document: dict) -> Target:
    """Check that the record belongs here. A consumer keeps the gates and local rules of the initial commit of the cycle.

    The Runner compares that commit with its own ref before any gate or session.
    """
    recorded = document["cycle"]
    branch = git(target.root, "rev-parse", "--abbrev-ref", "HEAD")
    if branch == "HEAD":
        raise RuntimeError(f"Retomada recusada: valide o HEAD de uma branch em {target.root}.")
    for name, then, current in (
            ("projeto", recorded["project"], str(target.root)),
            ("branch", recorded["branch"], branch),
            ("runtime", recorded["runtime"], revision)):
        if then != current:
            raise RuntimeError(f"Retomada recusada: o ciclo registrado usa {name} {then}, e o atual é {current}.")
    return replace(target, base=recorded["base"]) if target.consumer else target


def check_consumer(worktrees: Worktrees, revision: str, settings: dict) -> None:
    from runner import releases
    from runner.delivery import TRACKING

    declared, required = settings.get("runtime"), settings.get("flexus")
    releases.check_fields(declared, required)
    if declared not in (None, revision):
        raise RuntimeError(f"O projeto declara o runtime {declared} em flexus.yaml, e o ciclo usa {revision}. Troque "
                           "o campo runtime pelo campo flexus.")
    if required is not None and not releases.satisfies(required, releases.number(worktrees.development, revision)):
        raise releases.refusal(worktrees, required, revision)
    for document, expected in zip(("tasks", "progress"), TRACKING):
        if settings["paths"][document] != expected:
            raise RuntimeError(f"O ciclo ainda exige paths.{document} igual a {expected}.")


def tracked(root: Path, revision: str, path: str) -> str | None:
    """Return a regular file of a commit, or None when it is absent there."""
    entry = git(root, "ls-tree", revision, "--", path)
    if not entry:
        return None
    if not entry.startswith("100"):
        raise RuntimeError(f"{revision[:12]}:{path} precisa ser um arquivo regular.")
    return git(root, "show", f"{revision}:{path}", strip=False)


def project_catalog(root: Path, revision: str, path: str, stages: tuple[str, ...]) -> gates.Catalog:
    from runner import gates

    text = tracked(root, revision, path)
    if text is None:
        raise RuntimeError(f"{revision[:12]} não contém o catálogo de gates {path}.")
    project = gates.read_catalog(text, f"{revision[:12]}:{path}", gates.PROJECT)
    for stage in stages:
        if not any(gate.required and stage in gate.stages for gate in project.gates):
            raise RuntimeError(f"{revision[:12]}:{path} não tem gate obrigatório na etapa {stage}.")
    return project


def catalog(worktrees: Worktrees, revision: str, consumer: Target | None = None) -> gates.Catalog:
    """Join the methodology of a Flexus commit with its own project gates or with those of a consumer."""
    from runner import gates
    from runner.runtime_files import runtime_files

    # Verify that the runtime entry points, instruction sources and declared packages are tracked regular files.
    refused = f"{revision[:12]} não contém os arquivos do runtime de dogfooding"
    try:
        runtime_files(worktrees.development, revision)
    except RuntimeError as error:
        raise RuntimeError(f"{refused}: {error}") from None
    for path in map(str, (ENTRY, LEGACY, CATALOG, *INSTRUCTIONS, *ROLE_INSTRUCTIONS.values())):
        entry = git(worktrees.development, "ls-tree", revision, "--", path)
        if not entry.startswith("100"):
            raise RuntimeError(f"{refused}: {path} precisa ser um arquivo regular rastreado.")
    methodology = gates.read_catalog(git(worktrees.development, "show", f"{revision}:{METHODOLOGY}"),
                                     f"{revision[:12]}:{METHODOLOGY}", gates.METHODOLOGY)
    if consumer:
        return methodology.joined(project_catalog(consumer.root, consumer.base, CONSUMER_CATALOG, ("task",)))
    return methodology.joined(project_catalog(worktrees.development, revision, CATALOG, ("task", "release")))


def read_instructions(worktrees: Worktrees, revision: str, target: Target) -> dict[str, str]:
    """Return the text of each instruction. A consumer brings its own local rules, which are optional."""
    texts = {}
    for path in (*INSTRUCTIONS, *ROLE_INSTRUCTIONS.values()):
        local = target.consumer and path in LOCAL_INSTRUCTIONS
        text = tracked(target.root, target.base, path) if local else git(worktrees.runtime, "show", f"{revision}:{path}")
        if text is not None:
            texts[path] = f"## {path}\n{text}"
    return texts


def gate_context(root: Path, trusted: str | None, previous: str | None,
                 initial: str | None = None) -> gates.Context:
    """Compare the project with the previous commit. Trusted is the commit whose profiles remain applicable."""
    from runner import gates

    empty = git(root, "hash-object", "-t", "tree", "/dev/null")
    return gates.Context(root, previous or empty, gates.profiles_since(root, trusted or empty),
                         initial=initial)


def task_reference(root: Path, document: dict | None, refs: str | None) -> str | None:
    """Commit that the limits of the code compare with, or None before the first task."""
    from runner.refs import compared_base

    task = (document or {}).get("task")
    return compared_base(root, task["id"], task["base"], refs) if task else None


def run_gates(root: Path, revision: str, stage: str, selected: gates.Catalog,
              *, trusted: str | None = None, previous: str | None = None,
              capture: gates.Capture | None = None, report: Callable | None = None,
              reuse: Callable | None = None, turn: gates.Turn | None = None,
              opened: Callable | None = None, ended: Callable | None = None,
              begun: Callable | None = None, repeat: bool = False, initial: str | None = None) -> None:
    from runner import gates

    require_commit(root, revision)
    context = gate_context(root, trusted, previous, initial)
    print(f"Gates da etapa {stage} em {revision[:12]}", flush=True)
    results = gates.execute(context, stage, selected, capture, report, reuse, turn, opened, ended, begun, repeat)
    gates.conclude(results, stage)
    require_commit(root, revision)


def activate(worktrees: Worktrees, revision: str, *, data: Path | None = None) -> None:
    """Data is the folder of a first installation. Without it, the installed runtime changes version."""
    from runner import home

    if (data or home.data(worktrees.common)) and not home.supported(worktrees.development, revision):
        raise RuntimeError(f"A versão {revision[:12]} não conhece a pasta de dados e não pode ser ativada.")
    git(worktrees.development, "update-ref", f"{VALIDATED}/{revision}", revision)
    if data:
        # Recorded first, so that an interrupted init can be repeated on the same folder.
        home.save(worktrees.common, home.Record(data, False, False))
        home.prepare(worktrees.common, data)
        worktrees = replace(worktrees, runtime=data / home.STABLE)
    if data and not worktrees.runtime.exists():
        git(worktrees.development, "worktree", "add", "--detach", str(worktrees.runtime), revision)
    else:
        git(worktrees.runtime, "switch", "--detach", revision)
    worktrees.require_active(revision)
    if data:
        home.save(worktrees.common, home.Record(data, True, False))
    print(f"Runtime ativo: {revision} · {worktrees.runtime}")


def validate_and_activate(worktrees: Worktrees, reference: str, *, initialize: bool,
                          folder: Path | None = None) -> None:
    from runner import home

    revision = worktrees.resolve(reference)
    require_commit(worktrees.development, revision)
    data = None
    if initialize:
        recorded = home.record(worktrees.common)
        old = home.previous(worktrees.development)
        if recorded and recorded.migrated and not recorded.complete:
            raise home.incomplete(recorded)
        if old.exists() or old.is_symlink():
            hint = "" if recorded else ". Para movê-lo para a pasta de dados, use migrate"
            raise RuntimeError(f"O destino do runtime já existe: {old}{hint}")
        data = home.destination(worktrees.development, worktrees.common, folder)
        target = data / home.STABLE
        if (target.exists() or target.is_symlink()) and not (recorded and not recorded.complete):
            raise RuntimeError(f"O destino do runtime já existe: {target}")
        active = None
    else:
        active = worktrees.active()
        if revision == active:
            raise RuntimeError("O candidato já é a versão ativa.")
    candidate = catalog(worktrees, revision)
    selected = catalog(worktrees, active).revised(candidate) if active else candidate
    promote_gates(worktrees, revision, selected, active)
    if active:
        worktrees.require_active(active)
    activate(worktrees, revision, data=data)


def promote_gates(worktrees: Worktrees, revision: str, selected: gates.Catalog, active: str | None) -> None:
    """Run the release stage and record its results, failed ones too, for the start of later cycles."""
    from runner import gates, reuse, telemetry

    environment = reuse.environment()
    with telemetry.Telemetry(worktrees.common / reuse.PROMOTIONS) as records:
        def report(result: gates.Result) -> None:
            records.gate("release", revision, result, getattr(selected.waivers.get(result.gate.id), "expires", None),
                         gates.definition(result.gate, revision, environment))

        try:
            run_gates(worktrees.development, revision, "release", selected, trusted=active, previous=active,
                      report=report)
        finally:
            records.save()


def run_scheduled(worktrees: Worktrees, revision: str, args: argparse.Namespace) -> int:
    from runner.cycle import Schedule

    schedule = Schedule()
    try:
        return run_cycle(worktrees, revision, args, schedule)
    except Exception as exc:
        schedule.refuse(exc)
        raise


def describe_schedule(event: dict | None) -> str:
    from runner import cycle

    if event is None:
        return "Nenhuma execução com retomada automática autorizada."
    used = f"{event['used']} de {event['limit']} retomadas automáticas"
    return f"{event['task']} · {event['stage']} · " + {
        cycle.WAIT: f"espera por {event['cause']} até {event['due']} · {used}.",
        cycle.RESUME: f"espera por {event['cause']} vencida em {event['due']} · {used}.",
        cycle.LIMIT: f"limite da retomada automática atingido · {used}. Continue com run --resume.",
        cycle.REFUSED: f"execução {event['state']}, causa {event['cause'] or 'não registrada'}: exige uma pessoa.",
    }[event["event"]]


def configuration_revision(root: Path, document: dict, refs: str | None, head: str) -> str:
    """Commit whose configuration a resumed cycle reads: without what an integration brought from the source branch.

    That is HEAD, or the parent of the first update and, after it, the last commit that only changes the agents.
    """
    from runner.refs import update_commits
    from runner.resumption import config_commit

    task = document["task"]
    updates = update_commits(root, task["id"], refs)
    chain = git(root, "rev-list", "--first-parent", "--reverse", f"{task['base']}..{head}").split()
    first = next((index for index, commit in enumerate(chain) if commit in updates), None)
    if first is None:
        return head
    configured = [commit for commit in chain[first:] if config_commit(root, task["id"], commit)]
    return configured[-1] if configured else git(root, "rev-parse", f"{chain[first]}^1")


def accept_configuration(root: Path, document: dict, described: dict,
                         authorized: bool, refs: str | None = None) -> tuple[list[str], list[str]] | None:
    """Compare the agents with the record and, when authorized, adopt the configuration commits made after the stop.

    The document is updated in memory only, so the first write of the resumption records the change with the rest.
    Return the accepted commits and the roles that changed, or None when there was nothing to accept.
    """
    from runner.resumption import configuration_commits

    record = document["task"]
    commits = configuration_commits(root, record["id"], document, refs)
    # A record from before the second review has no agent for it, and its task never opens one.
    described = {role: agent for role, agent in described.items() if role in record["agents"]}
    changed = [role for role in described if described[role] != record["agents"][role]]
    if not commits:
        if changed:
            raise RuntimeError(f"Retomada recusada: os agentes de {', '.join(changed)} diferem dos registrados.")
        return None
    listed = ", ".join(commit[:12] for commit in commits)
    if not authorized:
        raise RuntimeError(f"Retomada recusada: os agentes de {', '.join(changed) or 'nenhum papel'} diferem dos "
                           f"registrados pelos commits de configuração {listed}. Use --accept-config para aceitá-los.")
    print(f"Configuração aceita dos commits {listed}:", flush=True)
    for role in described:
        before, after = record["agents"][role], described[role]
        if before != after:
            print(f"  {role}: {before['harness']} · {before['model']} · {before['effort']} → "
                  f"{after['harness']} · {after['model']} · {after['effort']}", flush=True)
    if not changed:
        print("  nenhum papel muda de harness, modelo ou esforço", flush=True)
    configurations = record.get("configurations") or [{"session": 1, "commits": [], "agents": record["agents"]}]
    record["configurations"] = [*configurations, {"session": record["sessions"] + 1, "commits": list(commits),
                                                  "agents": described}]
    record["agents"] = described
    return list(commits), changed


def resumption_limit(args: argparse.Namespace, document: dict | None, settings: dict) -> int:
    """A recorded cycle keeps what it has. A new one takes the option, 0 included, or else the project setting."""
    if document:
        return document["cycle"].get("auto_resume", {}).get("limit", 0)
    return settings["auto_resume"] if args.auto_resume is None else args.auto_resume


def recovery_limit(args: argparse.Namespace, document: dict | None, settings: dict, root: Path) -> tuple[int, str]:
    """The recoveries of the cycle and where the number came from, with the precedence of resumption_limit."""
    from flexus_config.configuration import project_declares

    if document:
        return document["cycle"]["authorizations"]["recoveries"], "ciclo registrado"
    if args.recoveries is not None:
        return args.recoveries, "--recoveries"
    return settings["recoveries"], "flexus.yaml" if project_declares(root, "recoveries") else "padrão"


def describe_recoveries(limit: int, origin: str, workflows: dict) -> str:
    """The line of the start and of the preview. A profile with a lower cap is named, as it allows fewer."""
    count = f"até {limit} por tarefa" if limit else "desligadas"
    caps = "".join(f"; até {profile['recoveries']} no perfil {name}"
                   for name, profile in workflows.items() if profile["recoveries"] < limit)
    return f"Recuperações automáticas: {count} ({origin}){caps}."


def run_cycle(worktrees: Worktrees, revision: str, args: argparse.Namespace, schedule: Schedule | None = None, *,
              experiment: Target | None = None, observe: Callable[[str], None] | None = None) -> int:
    """With a schedule, continue the recorded execution only if its wait is over and the operator authorized it.

    An experiment target is a disposable repository: its agents come from the development configuration and its
    sessions are recorded in the telemetry of the development. Observe receives the name of the telemetry cycle.
    """
    from runner import executions, runtimes

    if experiment:
        target = experiment
    elif args.project_dir or args.execution:
        target = locate_target(worktrees, args.project_dir, args.execution)
        if not target.consumer:
            target = replace(target, base=revision)
    else:
        target = Target(worktrees.development, worktrees.common, revision)
    # The controller passes its open file description, retaining the same lock in this process.
    # An experiment holds the lock of Flexus, not one of its disposable repository.
    lock_stat = runtimes.lock_path(worktrees.common if experiment else target.home).stat()
    inherited_stat = os.fstat(args.lease)
    if (lock_stat.st_dev, lock_stat.st_ino) != (inherited_stat.st_dev, inherited_stat.st_ino):
        raise RuntimeError("A execução requer o lock do controlador.")
    runtimes.acquire(args.lease, target.root)
    worktrees.require_active(revision)
    fixed = [name for name, value in (("--tasks", args.tasks), ("--max-tasks", args.max_tasks),
                                      ("--recoveries", args.recoveries), ("--harness", args.harness),
                                      ("--auto-resume", args.auto_resume), ("--purpose", args.purpose),
                                      ("--context-builder", args.context_builder or None),
                                      ("--previous-attempts", args.previous_attempts or None))
             if value is not None]
    if args.previous_attempts and not args.context_builder and not args.resume:
        raise RuntimeError("--previous-attempts exige --context-builder.")
    if args.confirm_partial and not args.resume:
        raise RuntimeError("--confirm-partial exige --resume.")
    if args.now and not args.resume:
        raise RuntimeError("--now exige --resume.")
    if args.accept_config and not args.resume:
        raise RuntimeError("--accept-config exige --resume.")
    if args.accept_config and schedule:
        raise RuntimeError("--accept-config exige uma pessoa e não vale para tick.")
    if args.resume and fixed:
        raise RuntimeError(f"--resume continua o ciclo registrado e não aceita {', '.join(fixed)}.")
    from flexus_config.configuration import resolve_config

    from runner import attempts, cycle, gates, limits, notices, reuse, state, telemetry

    # Read once, before any session, from a place that no delivery writes.
    policy = notices.load((target.root, target.project, target.common, worktrees.development, worktrees.common, worktrees.runtime,
                           Path(__file__).resolve().parents[1]))
    print(f"Notificações: {policy or 'desligadas'}.", flush=True)
    directory = (worktrees.common if experiment else target.common) / telemetry.DIRECTORY
    notifier = (notices.Notices(policy, directory, target.project.name, scheduled=schedule is not None)
                if policy and not args.dry_run else None)
    # One per process, created before the pending request so that its application is recorded too.
    records = (telemetry.Telemetry(directory, observer=notifier and notifier.observe)
               if not args.dry_run else telemetry.Telemetry())
    # A preview of --worktree belongs to no execution yet, so every one of them may keep its task.
    claims = executions.Claims(target.common, None if (args.worktree or args.parallel) and args.dry_run
                               else target.execution or executions.PRINCIPAL)
    recorded_state = state.Execution(target.home / state.DIRECTORY, settled=records.request)
    if not args.dry_run:
        recorded_state.apply_request()
    elif request := recorded_state.requested():
        print(f"Pedido pendente: {request['action']}. A execução sem --dry-run o aplica primeiro.", flush=True)
    if schedule:
        # Only after the pending request. A later one is attended before the session.
        event = schedule.decide(recorded_state.load(), telemetry.Events(target.common / telemetry.DIRECTORY),
                                notifier and notifier.decided)
        print(describe_schedule(event), flush=True)
        if not event or event["event"] != cycle.RESUME:
            return 0
    if not args.resume:
        cycle.refuse_paused(recorded_state)
    if args.project_dir:
        if not args.resume:
            check_consumer(worktrees, revision, resolve_config(target.root))
        if not args.dry_run and not args.resume:
            require_commit(target.root, target.base)
    if experiment:
        require_commit(target.root, target.base)

    # Only a cycle of an execution in a worktree integrates its task into the source branch.
    isolated = None
    if target.execution and target.execution != executions.PRINCIPAL:
        from runner import integration as integrations

        integrations.require_git()
        isolated = executions.find(target.common, target.execution)

    document = None
    prepare_resume = None
    if args.resume:
        document = cycle.recorded_execution(recorded_state, early=args.now)
        target = resumed_target(target, revision, document)
        state.require_idle(document, "Retomada recusada")
        if isolated and not args.dry_run:
            integrations.complete(target.root, document, claims.refs)
        head = git(target.root, "rev-parse", "HEAD")
        configured = configuration_revision(target.root, document, claims.refs, head) if isolated else head

        def prepare_resume(role: str | None) -> None:
            resumed_target(target, revision, document)
            if git(target.root, "rev-parse", "HEAD") != head:
                raise RuntimeError("Retomada recusada: HEAD mudou depois da conferência do ciclo.")
            attempts.preserve(target.root, head, document, execution, role=role, confirmed=args.confirm_partial,
                              dry_run=args.dry_run)
            if not args.dry_run:
                # After an integration, the files of the worktree also hold what the source branch brought.
                restored = resolve_config(target.root, **({} if configured == head else {
                    "committed_config": tracked(target.root, configured, "flexus.yaml") or "{}",
                    "profile_override": []}))
                if resolve_agents(restored, harness, recorded_profile) != agents:
                    raise RuntimeError("Retomada recusada: os agentes mudaram durante a preparação do checkout.")
    pinned = catalog(worktrees, revision, target if target.consumer else None)
    required = ", ".join(gate.id for gate in pinned.gates if gate.required and "task" in gate.stages)
    instructions = read_instructions(worktrees, revision, target)
    from providers import resolve_agents
    from runner.delivery import MAX_RECOVERIES, Delivery

    verified_head = target.base
    sources = ([f"Regras locais: {', '.join(LOCAL_INSTRUCTIONS)} do projeto em {target.base}",
                f"Demais instruções: Flexus em {revision}"] if target.consumer else [])

    def pinned_prompt(task, role: str, details: list[str]) -> str:
        worktrees.require_active(revision)
        check = shlex.join([sys.executable, "-I", "-B", str(Path(__file__).resolve()), "_check", str(target.root),
                            git(target.root, "rev-parse", "HEAD")])
        header = (f"Tarefa: {task.id}", f"Papel: {role}", f"Desenvolvimento: {target.root}",
                  f"Runtime: {revision}", f"Gates obrigatórios do runtime: {required}",
                  f"Conferência da entrega: {check}", *sources, *details)
        selected = (INSTRUCTIONS[0], ROLE_INSTRUCTIONS[role], *INSTRUCTIONS[1:])
        texts = [instructions[path] for path in selected if path in instructions]
        recorded = execution.document if execution.document else document
        if not ((recorded or {}).get("cycle") or {}).get("context_builder"):
            return "\n\n".join(("\n".join(header), *texts))
        from runner import context

        local = {path for path in LOCAL_INSTRUCTIONS if target.consumer}
        rules = [context.Rule(context.PROJECT if path in local else context.RUNTIME, path,
                              target.base if path in local else revision, instructions[path])
                 for path in selected if path in instructions]
        stages = recorded.get("task") or {}
        # Rebuilt from the current HEAD at every prompt, so a resume never offers the commit of the stop.
        package = context.build(target.root, git(target.root, "rev-parse", "HEAD"), task.id, role,
                                stages.get("base") or target.base, stages.get("roles") or [], rules,
                                runtime=revision, attempt=stages.get("attempt") or 1,
                                previous_attempts=bool(recorded["cycle"].get("previous_attempts")))
        return "\n\n".join(("\n".join(header), *texts, package))

    def gate_turn(stage: str, commit: str) -> gates.Turn | None:
        """The turn of a round of gates among the executions of the machine. A dry run takes none."""
        if args.dry_run:
            return None
        return lambda: limits.gate_turn(worktrees.common,
                                        lambda since, seconds: records.gate_wait(stage, commit, since, seconds),
                                        lambda: records.gates_waiting(stage, commit))

    def round_progress(stage: str, commit: str) -> dict:
        """Callbacks that record a round of gates while it runs."""
        return {"opened": lambda names, reused: records.gates_open(stage, commit, False, names, reused),
                "begun": lambda name: records.gate_start(stage, commit, name),
                "ended": lambda name, status, seconds, tests: records.gate_provisional(stage, commit, name, status,
                                                                                      seconds, tests)}

    def confirm_red(red: dict) -> None:
        worktrees.require_active(revision)
        head = git(target.root, "rev-parse", "HEAD")

        def opened(names: list[str], reused: list[str]) -> None:
            # The only gate of a RED starts as the round opens.
            records.gates_open("task", head, True, names, reused)
            records.gate_start("task", head, red["gate"])

        gates.confirm_failure(gate_context(target.root, target.base, verified_head), "task", pinned,
                              red["gate"], (red["test"], red["cause"]), records.log,
                              lambda result, confirmed: records.red("task", head, result, confirmed),
                              gate_turn("task", head), opened, repeat=execution.document is None)
        worktrees.require_active(revision)

    def report_gate(commit: str, environment: str, stage: str = "task"):
        return lambda result: records.gate(stage, commit, result, getattr(pinned.waivers.get(result.gate.id),
                                                                           "expires", None),
                                           gates.definition(result.gate, revision, environment))

    def reuse_pass(root: Path, environment: str, only: str | None = None):
        """Only restricts the wider list of the case to the passes of one commit."""
        # On a resume, the gates repeated before the session run before the recorded attempt is adopted.
        task = (execution.document or document or {}).get("task") or {}
        before = execution.document is None
        recorded = None
        if before:
            # An experiment measures its own runs. An unreadable record could hide the last result, so all run.
            if experiment or (recorded := reuse.recorded_gates(target.common, records.events)) is None:
                return None
        if task.get("id"):
            events = gates.task_passes(reuse.cycle_events(target.common, records.events, bool(document)),
                                       task["id"], task.get("attempt"))
            changeable = gates.tracking_files(task["id"])
        elif before:
            # Only a new cycle of Flexus may start from another commit, since its planning documents are known.
            events = [] if args.resume or target.consumer else recorded
            changeable = reuse.PLANNING_FILES, reuse.PLANNING_DIRECTORIES
        else:
            return None
        if only:
            events = [event for event in events if event.get("commit") == only]

        def decide(gate: gates.Gate) -> str | None:
            signature = gates.definition(gate, revision, environment)
            if before:
                return reuse.before_session(root, gate, signature, recorded, events, *changeable)
            return gates.last_pass(root, gate, signature, events, *changeable)

        return decide

    def check_with_gates(root: Path) -> None:
        nonlocal verified_head
        from runner import reading

        state = reading.clean_checkout(root)
        worktrees.require_active(revision)
        if state.branch == "HEAD":
            raise RuntimeError(f"Valide o HEAD de uma branch em {root}.")
        head = state.head
        if head != verified_head:
            # An update of the source branch joins two changes, so only a PASS of this same commit counts for it.
            merged = len(git(root, "rev-list", "--parents", "-n", "1", head).split()) > 2
            environment = reuse.environment()
            run_gates(root, head, "task", pinned, trusted=target.base, previous=verified_head,
                      capture=records.log, report=report_gate(head, environment),
                      reuse=reuse_pass(root, environment, head if merged else None),
                      turn=gate_turn("task", head), repeat=execution.document is None,
                      initial=task_reference(root, execution.document or document, claims.refs),
                      **round_progress("task", head))
            worktrees.require_active(revision)
            verified_head = head

    verified_feature = None

    def check_feature(root: Path) -> None:
        """The feature stage of a profile that requires it, on the commit that already passed the task stage."""
        nonlocal verified_feature
        from runner import reading

        state = reading.clean_checkout(root)
        worktrees.require_active(revision)
        if state.branch == "HEAD":
            raise RuntimeError(f"Valide o HEAD de uma branch em {root}.")
        head = state.head
        if head != verified_feature:
            environment, before = reuse.environment(), execution.document is None
            run_gates(root, head, "feature", pinned, trusted=target.base, previous=target.base,
                      capture=records.log, report=report_gate(head, environment, "feature"),
                      reuse=reuse_pass(root, environment, head) if before else None,
                      turn=gate_turn("feature", head), repeat=before,
                      **round_progress("feature", head))
            worktrees.require_active(revision)
            verified_feature = head

    if document:
        # The record says what the operator chose. Sessions can write it, so it never authorizes cost or capture:
        # --allow-overage and --logs count only when this command repeats them.
        recorded = document["cycle"]
        harness, selected, maximum = recorded["harness"], recorded["selection"], recorded["limit"]
        authorizations = {"recoveries": recorded["authorizations"]["recoveries"], "logs": args.logs,
                          "overage": args.allow_overage}
    else:
        harness, selected = args.harness, args.tasks
        maximum = args.max_tasks if args.max_tasks is not None else (len(args.tasks or ()) or args.parallel or 1)
        authorizations = {"recoveries": args.recoveries, "logs": args.logs, "overage": args.allow_overage}
    if not 1 <= maximum <= 35:
        raise RuntimeError("--max-tasks deve estar entre 1 e 35.")
    recoveries, logs, allow_overage = (authorizations[name] for name in ("recoveries", "logs", "overage"))
    # An absent option is resolved after the configuration is read. A given one is refused before that.
    if recoveries is not None and not 0 <= recoveries <= MAX_RECOVERIES:
        raise RuntimeError(f"--recoveries deve estar entre 0 e {MAX_RECOVERIES}.")
    if not 0 <= (args.auto_resume or 0) <= cycle.MAX_AUTO_RESUMES:
        raise RuntimeError(f"--auto-resume deve estar entre 0 e {cycle.MAX_AUTO_RESUMES}.")
    print(f"Runtime: {revision} · Desenvolvimento: {target.root}", flush=True)
    if document:
        # These limits do come from the record, so the person who resumes sees them.
        print(f"Ciclo registrado: {', '.join(selected) if selected else 'ordem do backlog'} · limite {maximum} · "
              f"recuperações {recoveries}", flush=True)
    integration = None
    after_plan = None
    if isolated:
        from runner import parallel

        files = parallel.Files(target.common, isolated)
        if files.reserved:
            def after_plan(planned: set[str], plan: str) -> None:
                """Only an execution of run --parallel waits for files and receives the source after its plan."""
                files.wait(planned, execution.attend, records.files_wait, records.files_waiting)
                integration.refresh(plan)

    delivery = None
    execution = state.Execution(target.home / state.DIRECTORY, claims=claims)
    workflows = None
    if harness or document or not args.dry_run:
        # Resolved once, so a delivery cannot change the agents of the sessions that follow it.
        committed_config = tracked(target.root, configured, "flexus.yaml") if document else None
        if document and committed_config is None:
            ignored = attempts.paths(attempts.git(target.root, "ls-files", "--others", "--ignored",
                                                 "--exclude-standard", "-z", "--", "flexus.yaml"))
            if b"flexus.yaml" not in ignored:
                committed_config = "{}"
        settings = resolve_config(worktrees.development if experiment else target.root,
                                  committed_config=committed_config,
                                  profile_override=[] if document else None)
        if document and target.consumer:
            check_consumer(worktrees, revision, settings)
        workflows = settings["workflows"]
        recoveries, origin = recovery_limit(args, document, settings, target.root)
        authorizations["recoveries"] = recoveries
        # The record is compared with the agents of its own profile. A record from before T038 names none.
        recorded_profile = document["task"].get("workflow", {}).get("name") if document else None
        agents = resolve_agents(settings, harness, recorded_profile)
        for role, agent in agents.items():
            print(f"Papel {role}: {agent}", flush=True)
        described = {role: agent.described() for role, agent in agents.items()}
        if document:
            accepted = accept_configuration(target.root, document, described, args.accept_config, claims.refs)
            if accepted:
                records.configuration(*accepted)
            facts = {**state.fixed_cycle(document), "authorizations": authorizations}
            if schedule:
                # Written with the adoption, so a killed Runner does not give the unit back.
                facts["auto_resume"] = {**facts["auto_resume"], "used": facts["auto_resume"]["used"] + 1}
        else:
            facts = {
                "project": str(target.root), "branch": git(target.root, "rev-parse", "--abbrev-ref", "HEAD"),
                "purpose": args.purpose or telemetry.PURPOSE,
                "base": git(target.root, "rev-parse", "HEAD"), "runtime": revision, "harness": harness,
                "authorizations": authorizations}
            if args.context_builder:
                facts["context_builder"] = True
            if args.previous_attempts:
                facts["previous_attempts"] = True
            if automatic := resumption_limit(args, document, settings):
                facts["auto_resume"] = {"limit": automatic, "used": 0}
        execution = state.Execution(target.home / state.DIRECTORY, facts, described,
                                    schedule.adopt if schedule else None, settled=records.request, claims=claims)
        if not args.dry_run:
            if logs:
                records.logging()
            if observe:
                observe(records.name)
        delivery = Delivery(target.root, agents, pinned_prompt, check_with_gates, confirm_red,
                            recoveries=recoveries, allow_overage=allow_overage, records=records, execution=execution, lease=args.lease,
                            workflows=workflows, check_feature=check_feature,
                            agents_of=cache(lambda name: resolve_agents(settings, harness, name)),
                            after_plan=after_plan)
    else:
        # The dry-run without harness also shows and checks the profiles of the configuration.
        settings = resolve_config(worktrees.development if experiment else target.root)
        workflows = settings["workflows"]
        recoveries, origin = recovery_limit(args, document, settings, target.root)
    print(describe_recoveries(recoveries, origin, workflows), flush=True)
    automatic = resumption_limit(args, document, settings)
    print(f"Retomadas automáticas: {f'até {automatic} no ciclo' if automatic else 'desligadas'}.", flush=True)
    if automatic and not schedule:
        from runner import home, scheduler

        # The job belongs to the stable runtime. The worker of a consumer runs from the worktree of its version.
        stable = home.stable(worktrees.development, worktrees.common)
        for line in scheduler.advice(worktrees.development, stable / ENTRY, harness):
            print(line, flush=True)

    def check_base() -> None:
        # A consumer commit is not validated by a promotion, so it must pass before any session starts.
        environment = reuse.environment()
        run_gates(target.root, target.base, "task", pinned, trusted=target.base, previous=target.base,
                  capture=records.log, report=report_gate(target.base, environment),
                  reuse=reuse_pass(target.root, environment), turn=gate_turn("task", target.base), repeat=True,
                  **round_progress("task", target.base))

    if isolated:
        integration = integrations.Integration(isolated, target.common, execution, check_with_gates, records)
    with records, execution:
        try:
            result = cycle.run(target.root, maximum, args.dry_run, selected, delivery=delivery,
                               check_clean_git=check_with_gates, execution=execution, resume=document,
                               check_base=check_base if target.consumer or experiment else None,
                               prepare_resume=prepare_resume, records=records, workflows=workflows,
                               integration=integration, parallel=None if args.resume else args.parallel)
        except gates.GateError as exc:
            # A second excess before the session of a resumption keeps its gates and spends a scheduled unit, so
            # that tick stops at the limit instead of repeating without end.
            if exc.exceeded and document and execution.document is None and not args.dry_run:
                records.save(document["task"]["id"])
                if schedule:
                    execution.spend()
                    schedule.spend()
            raise
    worktrees.require_active(revision)
    return result


def experiment_plan(worktrees: Worktrees) -> int:
    """Show the protocol, the recorded executions and the estimate. No lock, no session, nothing written."""
    from runner import experiment, report

    protocol = experiment.load_protocol(worktrees.development)
    history = experiment.executions(worktrees.common)
    sessions = report.build(report.collect(worktrees.development))["sessions"]
    cost = experiment.estimate(sessions, list(protocol.tasks), len(protocol.order))
    for line in experiment.plan(protocol, history, cost):
        print(line)
    return 0


def check_experiment_task(worktrees: Worktrees, task: str, base: str) -> Task:
    """The task is accepted in the current backlog and was still to do at its initial commit, which is returned."""
    from runner.backlog import parse_tasks
    from runner.experiment import ExperimentError

    current = {item.id: item for item in parse_tasks((worktrees.development / "docs/TASKS.md").read_text("utf-8"))}
    initial = {item.id: item for item in parse_tasks(git(worktrees.development, "show", f"{base}:docs/TASKS.md"))}
    if task not in current or current[task].state != "DONE" or current[task].acceptance is not None:
        raise ExperimentError(f"{task} precisa estar DONE sem aceite pendente no backlog de desenvolvimento.")
    if task not in initial or initial[task].state != "TODO":
        raise ExperimentError(f"{task} precisa estar TODO no commit inicial {base}.")
    return initial[task]


def additional_review(worktrees: Worktrees, revision: str, root: Path, task: str, base: str, agent,
                      lease: int) -> dict:
    """One reviewer session over the final commit, without the package and without the condition."""
    from runner import experiment, session as sessions

    final = git(root, "rev-parse", "HEAD")
    path = f"docs/handoffs/{task}/revisao-adicional.json"
    instructions = read_instructions(worktrees, revision, Target(root, root / ".git", base))
    selected = (INSTRUCTIONS[0], ROLE_INSTRUCTIONS["reviewer"], *INSTRUCTIONS[1:])
    required = ", ".join(gate.id for gate in catalog(worktrees, revision).gates
                         if gate.required and "task" in gate.stages)
    header = (f"Tarefa: {task}", "Papel: reviewer", f"Desenvolvimento: {root}", f"Runtime: {revision}",
              f"Gates obrigatórios do runtime: {required}", f"Handoff a gravar: {path}",
              "Revisão adicional: dê um parecer independente sobre a entrega concluída, sem alterar backlog nem "
              "handoffs anteriores nem docs/FINDINGS.md.",
              f"Commit inicial da tarefa: {base}", f"Commit final: {final}")
    prompt = "\n\n".join(("\n".join(header), *(instructions[name] for name in selected if name in instructions)))
    worktrees.require_active(revision)
    opened = sessions.open_session(agent, "reviewer", task, prompt, root, lease=lease)
    handoff = root / path
    text = handoff.read_text(encoding="utf-8") if handoff.is_file() and not handoff.is_symlink() else None
    metrics = {key: value for key, value in vars(opened.metrics).items()
               if isinstance(value, (int, float)) and not isinstance(value, bool)}
    return {**experiment.review_result(text, task), "commit": final, "metrics": metrics}


def run_experiment(worktrees: Worktrees, revision: str, args: argparse.Namespace) -> int:
    """Run one task of the protocol in a disposable repository and record the execution."""
    from flexus_config.configuration import resolve_config
    from flexus_config.workflows import selected
    from providers import resolve_agents
    from runner import experiment
    from runner.backlog import parse_tasks

    protocol = experiment.load_protocol(worktrees.development)
    if args.task not in protocol.tasks:
        raise experiment.ExperimentError(f"{args.task} não está no protocolo {experiment.PROTOCOL}.")
    base = protocol.tasks[args.task]
    profile, _, _ = selected(check_experiment_task(worktrees, args.task, base))
    history = experiment.executions(worktrees.common)
    started = experiment.now()
    experiment.check_interval(history, args.task, protocol.interval_hours, started)
    settings = resolve_config(worktrees.development)
    agents = resolve_agents(settings, args.harness, profile)
    # The second reviewer enters only when the profile has it, so that earlier records stay comparable.
    described = {role: agent.described() for role, agent in agents.items()
                 if role != "second_reviewer" or role in settings["workflows"][profile]["roles"]}
    required = [gate.id for gate in catalog(worktrees, revision).gates if gate.required and "task" in gate.stages]
    values = experiment.effective(revision, args.harness, described, required, base)
    expected = experiment.reference(history, base)
    found = experiment.differences(expected, values) if expected else []
    if found and not args.accept_difference:
        fields = ", ".join(item["field"] for item in found)
        raise experiment.ExperimentError(f"Configuração diferente da primeira execução registrada: {fields}. "
                                         "Use --accept-difference para registrar a diferença.")
    cycle_parser = argparse.ArgumentParser()
    add_cycle_options(cycle_parser, ("experiment",))
    cycle_args = cycle_parser.parse_args(["--tasks", args.task, "--purpose", "experiment", "--auto-resume", "0",
                                          "--recoveries", "0",
                                          *(["--harness", args.harness] if args.harness else []),
                                          *(["--context-builder"] if args.condition == "B" else [])])
    cycle_args.lease = args.lease
    root = experiment.destination(worktrees.development)
    names = []
    record = {"version": experiment.VERSION, "task": args.task, "base": base, "condition": args.condition,
              "repetition": experiment.repetition(history, args.task, args.condition),
              "started_at": experiment.moment(started), "ended_at": None, "cycle": None, "commit": None,
              "state": None, "cause": None, "reason": None, "code": None, "effective": values,
              "differences": found, "review": None}
    try:
        experiment.prepare(worktrees.development, base, root)
        target = Target(root, root / ".git", base)
        try:
            record["code"] = run_cycle(worktrees, revision, cycle_args, experiment=target, observe=names.append)
        finally:
            state_path = root / ".git/flexus-state/current.json"
            document = json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else {}
            record.update(cycle=names[0] if names else None, commit=git(root, "rev-parse", "HEAD"),
                          state=document.get("state"), cause=document.get("cause"), reason=document.get("reason"))
            tasks = {item.id: item.state for item in parse_tasks((root / "docs/TASKS.md").read_text("utf-8"))}
            record["task_state"] = tasks.get(args.task)
        if protocol.additional_review and record["task_state"] == "DONE":
            experiment.conceal(root)
            record["review"] = additional_review(worktrees, revision, root, args.task, base, agents["reviewer"],
                                                 args.lease)
        return record["code"]
    finally:
        record["ended_at"] = experiment.moment(experiment.now())
        try:
            experiment.append(worktrees.common, record)
        finally:
            experiment.discard(root)


def execution_target(worktrees: Worktrees, record: executions.Record) -> Target:
    common = record.directory.parent.parent
    return Target(record.worktree, common, record.base, not common.samefile(worktrees.common), record.directory,
                  record.id, record.project)


def locate_target(worktrees: Worktrees, root: Path | None, execution: str | None = None) -> Target:
    """Locate the project and execution of a command. The worktree of an execution stands for that execution."""
    from runner import executions

    common = worktrees.common
    if root:
        root = root.resolve()
        if root.is_dir():
            common = Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir"))
            if found := executions.at(common, root):
                if execution not in (None, found.id):
                    raise RuntimeError(f"{root} é o worktree da execução {found.id}, e não de {execution}.")
                return execution_target(worktrees, found)
    if execution and execution != executions.PRINCIPAL:
        if root:
            common = Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir"))
        return execution_target(worktrees, executions.find(common, execution))
    if root:
        return locate_consumer(worktrees, root)
    return Target(worktrees.development, worktrees.common, git(worktrees.development, "rev-parse", "HEAD"))


def chosen_target(worktrees: Worktrees, args: argparse.Namespace) -> Target:
    """The execution asked for, or the only one of the project that has not ended."""
    from runner import executions

    root = args.project_dir
    target = locate_target(worktrees, root)
    # The worktree of an execution already names it.
    name = args.execution if target.execution else executions.choose(target.common, args.execution)
    return locate_target(worktrees, root, name)


def run_target(worktrees: Worktrees, args: argparse.Namespace) -> Target:
    """Project of run, tick or experiment. A new cycle starts on the principal checkout, even with --worktree."""
    if (number := getattr(args, "parallel", None)) is not None:
        if args.command != "run" or args.resume or args.worktree:
            raise RuntimeError("--parallel vale só em run, sem --resume nem --worktree.")
        if not 1 <= number <= 35:
            raise RuntimeError("--parallel deve estar entre 1 e 35.")
    if args.command == "tick" or args.command == "run" and args.resume:
        if getattr(args, "worktree", False):
            raise RuntimeError("--worktree começa um ciclo novo e não vale com --resume.")
        return chosen_target(worktrees, args)
    if getattr(args, "execution", None):
        raise RuntimeError("--execution exige --resume.")
    if getattr(args, "worktree", False) and len(args.tasks or ()) != 1:
        raise RuntimeError("--worktree exige exatamente uma tarefa em --tasks.")
    if not getattr(args, "project_dir", None):
        return Target(worktrees.development, worktrees.common, "")
    target = locate_target(worktrees, args.project_dir)
    if target.execution:
        raise RuntimeError(f"{target.root} é o worktree da execução {target.execution}. Continue com run --resume.")
    return target


def schedule(worktrees: Worktrees, args: argparse.Namespace) -> int:
    """Print a job that calls tick, or check its environment. It takes no lock, writes nothing and installs nothing."""
    from runner import scheduler

    checking = args.action == "check"
    if checking:
        findings = [scheduler.check_python()]
        # Nothing else can be resolved without the configuration dependencies.
        if findings[0][0] == scheduler.FAILURE:
            print(" · ".join(findings[0]))
            return 1
    from flexus_config.configuration import resolve_config
    from providers import resolve_agents

    target = locate_target(worktrees, args.project_dir)
    settings = resolve_config(target.root)
    # The job may run a task of any profile, so its PATH covers the harnesses of all of them.
    harnesses = list(dict.fromkeys(agent.harness for profile in (None, *settings["workflows"])
                                   for agent in resolve_agents(settings, args.harness, profile).values()))
    executables = [harness.executable for harness in harnesses]
    declared = scheduler.environment(executables)
    if checking:
        findings += scheduler.check(declared, harnesses, target.root, target.common)
        for finding in findings:
            print(" · ".join(finding))
        return int(any(status == scheduler.FAILURE for status, *_ in findings))
    scheduler.require_tools(declared, executables)
    tick = [sys.executable, str(worktrees.runtime / ENTRY), "tick",
            *(["--project-dir", str(target.root)] if target.consumer else [])]
    write = {"launchd": scheduler.launchd, "cron": scheduler.cron}[args.action]
    print(write(target.root, declared, scheduler.script(tick, target.common)).rstrip("\n"))
    return 0


def show_runtime(worktrees: Worktrees) -> None:
    if not worktrees.runtime.exists() and not worktrees.runtime.is_symlink():
        print(f"Runtime ainda não inicializado: {worktrees.runtime}")
    else:
        print(f"Runtime ativo: {worktrees.active()} · {worktrees.runtime}")
    versions = git(worktrees.development, "for-each-ref", "--format=%(objectname)", VALIDATED)
    if versions:
        print(f"Commits validados:\n{versions}")


def show_versions(worktrees: Worktrees) -> None:
    """List the installed versions with their use, and the projects that are running. Nothing is locked or written."""
    from runner import installations

    if not worktrees.runtime.exists():
        return
    active = worktrees.active()
    uses, problems = installations.usage(worktrees)
    print("Versões instaladas:")
    for revision, paths in installations.installed(worktrees).items():
        notes = ["ativa"] if revision == active else []
        notes += [f"em execução em {use.root}" if use.state is None else f"execução pendente ({use.state}) em {use.root}"
                  for use in uses if use.revision == revision]
        if not notes:
            recorded = installations.records_use(worktrees.development, revision)
            notes = ["sem uso" if recorded else "uso desconhecido"]
        print(f"  {revision[:12]} · {', '.join(map(str, paths))} · {' · '.join(notes)}")
    running = [use for use in uses if use.state is None]
    if running:
        print("Projetos em execução:")
        for use in running:
            print(f"  {use.root} · {use.revision[:12]}")
    for problem in problems:
        print(f"Aviso: uso de versão não conferido: {problem}", file=sys.stderr, flush=True)


def show_execution(worktrees: Worktrees, target: Target, args: argparse.Namespace) -> int:
    """Describe the recorded execution. It takes no lock and writes nothing, so a cycle may be running."""
    import datetime
    from runner import executions, status

    runtime = {"commit": worktrees.active() if worktrees.runtime.exists() else None}

    def read() -> dict:
        inputs = status.collect(target.common, target.home, target.execution or executions.PRINCIPAL)
        found = status.snapshot(inputs, datetime.datetime.now(datetime.timezone.utc))
        return {**found, "runtime": runtime}

    key = None
    if args.json:
        def render(found: dict) -> str:
            return json.dumps(found, sort_keys=True, ensure_ascii=False, indent=None if args.follow else 2)

        def key(found: dict) -> str:
            # The time of the query alone does not make a new line of --follow.
            return render({**found, "at": None})
    else:
        show_runtime(worktrees)
        show_versions(worktrees)
        render = status.text
    if args.follow:
        return status.follow(read, render, args.interval, key=key, write=lambda line: print(line, flush=True))
    if rendered := render(read()):
        print(rendered)
    return 0


def panel_command(worktrees: Worktrees, args: argparse.Namespace) -> int:
    """Open, end or filter the panel of the machine. It takes no lock of a project and no slot."""
    from runner import home, projects, releases, runtimes

    if args.hide or args.show:
        root = (args.hide or args.show).resolve()
        (projects.hide if args.hide else projects.show)(worktrees.common, root)
        print(f"Projeto {'oculto no' if args.hide else 'de volta ao'} painel: {root}")
        return 0
    from panel import single

    if args.stop:
        print("Painel encerrado." if single.stop(worktrees.common) else "Não há painel aberto.")
        return 0
    data = home.data(worktrees.common)
    if args.project_dir:
        projects.remember(worktrees.common, locate_target(worktrees, args.project_dir).project)
    # The internal repository of a package installation is not a project of the person.
    elif not (data and worktrees.development == data / releases.SOURCE):
        projects.remember(worktrees.common, worktrees.development)
    revision = worktrees.active()
    found, reused = single.open_panel(worktrees.common, runtimes.install(worktrees, revision), revision, args.port,
                                      args.allow_actions, args.enable_chat)
    address = single.address(found)
    print(f"Painel em {address} · {'já estava aberto' if reused else 'aberto agora'}")
    print(f"Ações: {'ligadas' if found['actions'] else 'desligadas'} · "
          f"Assistente: {'ligado' if found['chat'] else 'desligado'}. Encerre com panel --stop.")
    # Scripts and tests read the address without opening a window.
    if sys.stdout.isatty():
        import webbrowser

        webbrowser.open(address)
    return 0


def show_decisions(target: Target, document: dict) -> None:
    """After a cancellation, list what the cycle left for a person to review."""
    from runner.backlog import parse_tasks
    from runner.delivery import BACKLOG
    from runner.telemetry import mask

    task = document["task"]
    if not target.root.is_dir():
        print(f"O worktree {target.root} já foi removido, sem trabalho a revisar.")
        return
    try:
        found = {item.id: item.state for item in parse_tasks(git(target.root, "show", f"HEAD:{BACKLOG}"))}
        backlog = found.get(task["id"], "ausente")
    except (RuntimeError, ValueError):
        backlog = "ilegível no HEAD"
    print(f"Estado no backlog: {backlog}")
    for title, lines in (
            (f"Commits desde o início da tarefa, em {task['base'][:12]}",
             git(target.root, "log", "--no-show-signature", "--format=%h %s", f"{task['base']}..HEAD")),
            ("Alterações locais", git(target.root, "status", "--short", "--untracked-files=all", strip=False))):
        print(f"{title}:\n{mask(lines.rstrip())}" if lines else f"{title}: nenhum registro")
    print("Nada foi removido. Revise e mantenha os commits e as alterações, ou reverta-os, antes de deixar "
          f"{task['id']} em TODO para um novo ciclo.")


def control(worktrees: Worktrees, target: Target, action: str, immediate: bool, reason: str | None = None) -> None:
    """Apply a pause or a cancellation, or request it from the cycle that holds the lock."""
    from runner import state, telemetry

    from runner.runtimes import Busy, exclusive

    records = telemetry.Telemetry(target.common / telemetry.DIRECTORY)
    execution = state.Execution(target.home / state.DIRECTORY, settled=records.request)
    label = {state.PAUSE: "Pausa", state.CANCEL: "Cancelamento"}[action]
    wanted = state.REQUESTED[action]

    def conclude(requested: bool) -> None:
        """Runs with the lock. The cycle may have attended the request already."""
        document = execution.load()
        if document and immediate and document["state"] not in state.ENDED:
            state.require_idle(document, f"{label} recusado" if action == state.CANCEL else f"{label} recusada")
        before = document["state"] if document else None
        execution.apply_request()
        changed = execution.apply(action, reason)
        document = execution.load()
        if document is None:
            raise RuntimeError("Não há execução registrada neste projeto.")
        # Without a request of this command, an execution that was already there is not a success.
        if document["state"] != wanted or not (changed or requested or before != wanted):
            raise RuntimeError(f"{label} sem efeito: a execução de {document['task']['id']} está {document['state']}.")
        print(f"Execução {wanted}: {document['task']['id']} · etapa {document['task']['stage']}")
        if action == state.CANCEL:
            show_decisions(target, document)
        else:
            print("Continue com run --resume ou encerre com cancel.")

    # Closes the file of the events that this command writes.
    with records:
        try:
            with exclusive(target.home, target.root):
                return conclude(False)
        except Busy:
            pass
        document = execution.load()
        runner = document.get("runner") if document else None
        active = state.recorded_process_active(runner)
        if document and immediate and not active and document["state"] not in state.ENDED:
            # The cycle died and its session may be what keeps the lock.
            state.require_idle(document, f"{label} recusado" if action == state.CANCEL else f"{label} recusada")
        # Before the signal, so the cycle finds the request when it closes.
        execution.request(action, reason)
        signaled = immediate and active
        if signaled:
            os.kill(runner["pid"], signal.SIGTERM)
        deadline = time.monotonic() + (SIGNAL_WAIT if signaled else 0)
        while True:
            try:
                # The cycle may also have ended between the first attempt and the request.
                with exclusive(target.home, target.root):
                    return conclude(True)
            except Busy:
                if time.monotonic() >= deadline:
                    break
            time.sleep(0.1)
        if immediate:
            raise RuntimeError(f"{label}: pedido registrado e ainda não atendido, porque o projeto "
                               f"{target.root} continua ocupado. Consulte status.")
        print(f"{label}: pedido registrado. Vale antes da próxima sessão. Consulte status.")


def maximum(text: str) -> int | str:
    return text if text == NO_MAXIMUM else int(text)


def show_limits(worktrees: Worktrees, args: argparse.Namespace) -> int:
    from runner import limits

    changes = {name: value for name, value in (("executions", args.executions), ("gates", args.gates),
                                               ("excess", args.excess)) if value is not None}
    if changes.get("executions") == NO_MAXIMUM:
        changes["executions"] = None
    values = (limits.configure(worktrees.common, **changes) if changes else limits.settings(worktrees.common))
    print(f"Execuções simultâneas: {values['executions'] or 'sem máximo'} · "
          f"rodadas de gates simultâneas: {values['gates']} · excedente: {values['excess']}")
    return 0


def interval(text: str) -> float:
    seconds = float(text)
    if not seconds >= 1:
        raise argparse.ArgumentTypeError("o intervalo mínimo é 1 segundo")
    return seconds


def close_executions(worktrees: Worktrees, target: Target) -> None:
    """Remove what a cancellation left without work."""
    from runner import executions, installations

    for root in executions.sweep(target.common):
        installations.forget(worktrees.common, root)


def add_execution_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--execution", metavar="ID",
                        help="execução do projeto, como T079-2 ou principal. Padrão: a única não encerrada")


def add_project_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--project-dir", type=Path, metavar="CAMINHO",
                        help="raiz Git do consumidor. Padrão: o próprio Flexus")


def add_harness_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--harness", metavar="NOME",
                        help="harness de origem, codex ou claude-code, herdado por provider: default")


def add_panel_permissions(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--allow-actions", action="store_true", help="permite pausar e cancelar pelo painel")
    parser.add_argument("--enable-chat", action="store_true",
                        help="permite enviar mensagens ao Claude Code, que consomem cota ou custo")


def add_cycle_options(parser: argparse.ArgumentParser, purposes: tuple[str, ...]) -> None:
    add_project_option(parser)
    add_execution_option(parser)
    parser.add_argument("--worktree", action="store_true",
                        help="executa a única tarefa de --tasks num worktree e numa branch próprios, ao lado de outras "
                             "execuções do projeto")
    parser.add_argument("--parallel", type=int, metavar="N",
                        help="executa ao mesmo tempo até N tarefas sem dependência, separação nem arquivos em comum "
                             "nos planos, cada uma em worktree")
    parser.add_argument("--purpose", choices=purposes,
                        help="finalidade do ciclo, registrada no estado e nos eventos. Padrão: implementation")
    parser.add_argument("--context-builder", action="store_true",
                        help="acrescenta ao prompt de cada papel o pacote de contexto com manifesto, gravado no "
                             "estado do ciclo")
    parser.add_argument("--previous-attempts", action="store_true",
                        help="com --context-builder, autoriza o pacote a oferecer as tentativas anteriores da tarefa; "
                             "a tarefa fica marcada como não comparável")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--resume", action="store_true",
                        help="continua o ciclo interrompido, com a seleção, os limites e o harness dele. "
                             "--allow-overage e --logs precisam ser repetidos")
    parser.add_argument("--confirm-partial", action="store_true",
                        help="confirma a preservação de alterações posteriores à parada ou sem horário comprovado")
    parser.add_argument("--now", action="store_true",
                        help="com --resume, tenta antes do fim da espera registrada")
    parser.add_argument("--accept-config", action="store_true",
                        help="com --resume, aceita commits posteriores à parada que mudam só agents, do projeto ou "
                             "de workflows.<perfil>, em flexus.yaml e continua o papel pendente com a nova configuração")
    parser.add_argument("--tasks", nargs="+", metavar="TNNN")
    parser.add_argument("--max-tasks", type=int)
    add_harness_option(parser)
    parser.add_argument("--recoveries", type=int, metavar="N",
                        help="sessões extras autorizadas por tarefa para falhas corrigíveis, de 0 a 3. "
                             "Padrão: recoveries de flexus.yaml, ou 2")
    parser.add_argument("--auto-resume", type=int, metavar="N",
                        help="retomadas que tick pode fazer sozinho no ciclo, de 0 a 20. "
                             "Padrão: auto_resume de flexus.yaml, ou 5")
    parser.add_argument("--allow-overage", action="store_true",
                        help="autoriza novas sessões depois que o harness informar uso excedente pago. Padrão: parar")
    parser.add_argument("--logs", action="store_true",
                        help="grava mensagens dos agentes e saídas de gates em arquivo privado, com segredos mascarados")


def add_experiment_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--task", required=True, metavar="TNNN", help="tarefa do protocolo experiments/contexto.json")
    parser.add_argument("--condition", required=True, choices=("A", "B"),
                        help="A sem o Context Builder, B com ele. Nada mais muda")
    parser.add_argument("--authorize-cost", action="store_true",
                        help="autoriza as sessões do modelo. Sem ela, só mostra o plano")
    parser.add_argument("--accept-difference", action="store_true",
                        help="aceita configuração diferente da primeira execução e grava a diferença no registro")
    add_harness_option(parser)


def main() -> int:
    try:
        # The runner depends on it. The launcher repeats this message, because it imports nothing of the runtime.
        import fcntl  # noqa: F401
    except ImportError:
        print(("ERRO: o Flexus não roda no Windows nativo, porque o sandbox dos agentes não funciona nele. Instale o "
              "WSL2 e use o Flexus dentro dele, conforme o guia: "
              "https://github.com/AndreyViktor/flexus/blob/main/docs/INSTALLATION.md#windows-pelo-wsl2"), file=sys.stderr)
        return 1
    source = Path(__file__).resolve().parents[1]
    # Modules come from the checkout of this file, which must stay free of bytecode when it is the runtime.
    # The cycle starts in isolated mode, so no other checkout is importable there.
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(source))
    # Private entry that a session runs on its own delivery. It takes no lock and needs no runtime to be located.
    if sys.argv[1:2] == ["_check"]:
        from runner import checking

        return checking.main(sys.argv[2:])
    from runner import controller, limits
    from runner.runtimes import Busy, exclusive, is_version_worktree
    from runner.telemetry import PURPOSES, REASONS

    parser = argparse.ArgumentParser(description=__doc__)
    number = source / "VERSION"
    parser.add_argument("--version", action="version",
                        version=f"flexus {number.read_text().strip() if number.is_file() else 'sem número'}")
    commands = parser.add_subparsers(dest="command", required=True)
    query = commands.add_parser(
        "status", help="mostra o runtime e o andamento da execução registrada, mesmo durante um ciclo, sem gravar")
    add_project_option(query)
    add_execution_option(query)
    query.add_argument("--json", action="store_true", help="imprime o andamento no formato de status-0.5.0")
    query.add_argument("--follow", action="store_true",
                       help="reimprime o andamento quando ele muda e termina com 0 no fim do ciclo")
    query.add_argument("--interval", type=interval, default=5, metavar="SEGUNDOS",
                       help="intervalo entre as leituras de --follow. Padrão: 5, mínimo 1")
    pause = commands.add_parser("pause", help="pausa a execução antes da próxima sessão")
    add_project_option(pause)
    add_execution_option(pause)
    pause.add_argument("--now", action="store_true", help="encerra a sessão atual e preserva o trabalho parcial")
    cancel = commands.add_parser(
        "cancel", help="encerra a execução registrada e preserva commits, refs, backlog e alterações locais")
    add_project_option(cancel)
    add_execution_option(cancel)
    cancel.add_argument("--reason", required=True, choices=tuple(REASONS),
                        help="motivo do cancelamento. Somente quality conta como falha de qualidade")
    first = commands.add_parser("init", help="valida e instala o primeiro runtime")
    first.add_argument("ref", nargs="?", default="HEAD")
    migration = commands.add_parser(
        "migrate", help="mostra o que sai de perto do desenvolvimento para a pasta de dados. Com --apply, move")
    migration.add_argument("--apply", action="store_true", help="move o que foi mostrado")
    for command in (first, migration):
        command.add_argument("--home", type=Path, metavar="CAMINHO", help="pasta de dados. Padrão: ~/.flexus")
    commands.add_parser("promote", help="valida e ativa o HEAD de desenvolvimento").add_argument("ref", nargs="?", default="HEAD")
    commands.add_parser("rollback", help="reativa um commit validado").add_argument("ref")
    removal = commands.add_parser(
        "remove", help="remove o worktree de uma versão instalada e sem uso. O commit continua validado")
    removal.add_argument("ref", metavar="COMMIT")
    removal.add_argument("--confirm-unknown", action="store_true",
                         help="remove uma versão anterior ao registro de uso, cujo uso não pode ser conferido")
    packaging = commands.add_parser(
        "release", help="empacota um commit promovido e cria a tag local da versão. Não publica")
    packaging.add_argument("ref", metavar="COMMIT")
    packaging.add_argument("--output", type=Path, required=True, metavar="PASTA", help="onde gravar o pacote")
    add_cycle_options(commands.add_parser("run", help="executa o backlog do Flexus ou do projeto indicado"), PURPOSES)
    scheduled = commands.add_parser(
        "tick", help="continua as execuções com espera vencida e retomada automática autorizada, do Flexus e dos "
                     "projetos registrados. Para agendadores")
    add_project_option(scheduled)
    add_execution_option(scheduled)
    planned = commands.add_parser(
        "schedule", help="imprime a definição de launchd ou cron que chama tick, ou verifica o ambiente dela. Não instala")
    planned.add_argument("action", choices=("launchd", "cron", "check"))
    add_project_option(planned)
    add_harness_option(planned)
    trial = commands.add_parser(
        "experiment", help="executa uma tarefa do protocolo do experimento num repositório descartável. "
                           "Sem --authorize-cost, só mostra o plano")
    add_experiment_options(trial)
    board = commands.add_parser(
        "panel", help="abre o painel local desta máquina em segundo plano, ou reaproveita o que já está aberto")
    add_project_option(board)
    board.add_argument("--port", type=int, help="porta do painel ao iniciá-lo. Padrão: 8790")
    add_panel_permissions(board)
    only = board.add_mutually_exclusive_group()
    only.add_argument("--stop", action="store_true", help="encerra o painel e as sessões que ele abriu")
    only.add_argument("--hide", type=Path, metavar="CAMINHO", help="oculta um projeto do painel")
    only.add_argument("--show", type=Path, metavar="CAMINHO", help="volta a mostrar um projeto oculto")
    machine = commands.add_parser(
        "limits", help="mostra ou altera os limites da máquina, comuns a todos os projetos e versões")
    machine.add_argument("--executions", type=maximum, metavar=f"N|{NO_MAXIMUM}",
                         help=f"máximo de execuções simultâneas, ou {NO_MAXIMUM} para retirá-lo. Padrão: sem máximo")
    machine.add_argument("--gates", type=int, metavar="N", help="rodadas de gates simultâneas. Padrão: 1")
    machine.add_argument("--excess", choices=(limits.WAIT, limits.REFUSE),
                         help="o que a execução além do máximo faz. Padrão: wait")
    # Private entry for the child process launched with the controller's lease.
    if sys.argv[1:2] == ["_cycle"]:
        worker = argparse.ArgumentParser()
        worker.add_argument("revision")
        worker.add_argument("lease", type=int)
        worker.add_argument("--scheduled", action="store_true")
        add_cycle_options(worker, PURPOSES)
        args = worker.parse_args(sys.argv[2:])
        args.command = "_cycle"
    elif sys.argv[1:2] == ["_experiment"]:
        worker = argparse.ArgumentParser()
        worker.add_argument("revision")
        worker.add_argument("lease", type=int)
        add_experiment_options(worker)
        args = worker.parse_args(sys.argv[2:])
        args.command = "_experiment"
    elif sys.argv[1:2] == ["_adopt"]:
        # Private entry of the launcher of the package.
        worker = argparse.ArgumentParser()
        worker.add_argument("revision")
        args = worker.parse_args(sys.argv[2:])
        args.command = "_adopt"
    elif sys.argv[1:2] == ["_panel"]:
        # Private entry of the panel in the background, which runs from the worktree of its version.
        worker = argparse.ArgumentParser()
        worker.add_argument("revision")
        worker.add_argument("port", type=int)
        add_panel_permissions(worker)
        args = worker.parse_args(sys.argv[2:])
        args.command = "_panel"
    else:
        args = parser.parse_args()
    # SIGINT inherited as ignored, as in a launch in the background, would keep promote and the other commands
    # from stopping. The branches below that forward or handle it replace this handler.
    signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        worktrees = Worktrees.locate(source)
        from runner import home

        stable = home.stable(worktrees.development, worktrees.common)
        if args.command not in ("_cycle", "_panel") and is_version_worktree(stable, source):
            raise RuntimeError(f"Use a CLI fixada em {stable / ENTRY}.")
        if args.command not in ("init", "migrate", "_adopt"):
            # An interrupted installation or migration would create state on the wrong side.
            home.data(worktrees.common)
        if args.command == "_adopt":
            from runner import releases

            if source != worktrees.development:
                raise RuntimeError("A adoção de um pacote parte do repositório interno.")
            with exclusive(worktrees.common, worktrees.development):
                releases.adopt(worktrees, args.revision, activate)
            return 0
        if args.command == "migrate":
            if source != worktrees.development:
                raise RuntimeError("Migre pelo checkout de desenvolvimento.")
            if not args.apply:
                os.environ["GIT_OPTIONAL_LOCKS"] = "0"
                home.migrate(worktrees, args.home, False)
                return 0
            with exclusive(worktrees.common, worktrees.development):
                home.migrate(worktrees, args.home, True)
            return 0
        if args.command in ("_cycle", "_experiment"):
            if source != worktrees.runtime:
                raise RuntimeError("A execução interna deve partir do worktree estável.")
            from providers.contract import Waiting
            from runner.telemetry import MaskedStream

            # Errors, warnings and reasons may carry text of a session. The handler below also writes here.
            sys.stdout, sys.stderr = MaskedStream(sys.stdout), MaskedStream(sys.stderr)
            interrupted = False

            def interrupt(*_):
                nonlocal interrupted
                if not interrupted:
                    interrupted = True
                    raise KeyboardInterrupt

            for kind in (signal.SIGINT, signal.SIGTERM):
                signal.signal(kind, interrupt)
            try:
                if args.command == "_experiment":
                    return run_experiment(worktrees, args.revision, args)
                return (run_scheduled if args.scheduled else run_cycle)(worktrees, args.revision, args)
            except Waiting as exc:
                print(f"ESPERA: {exc}", file=sys.stderr)
                return WAITING_EXIT
        if args.command in ("panel", "_panel"):
            # The panel only reads the projects, whose index a session may be using.
            os.environ["GIT_OPTIONAL_LOCKS"] = "0"
            if args.command == "_panel":
                from panel import single

                single.run(worktrees.common, stable, args.revision, args.port, args.allow_actions, args.enable_chat)
                return 0
            if source != worktrees.runtime:
                raise RuntimeError(f"Use a CLI fixada em {worktrees.runtime / ENTRY}.")
            return panel_command(worktrees, args)
        if args.command == "experiment" and not args.authorize_cost:
            # Only the plan: no lock, no session and nothing written.
            os.environ["GIT_OPTIONAL_LOCKS"] = "0"
            return experiment_plan(worktrees)
        if args.command in ("status", "pause", "cancel", "schedule", "limits"):
            # A query must not refresh the index of a checkout that a session may be using.
            os.environ["GIT_OPTIONAL_LOCKS"] = "0"
            if args.command == "status":
                target = chosen_target(worktrees, args)
                return show_execution(worktrees, target, args)
            if source != worktrees.runtime:
                raise RuntimeError(f"Use a CLI fixada em {worktrees.runtime / ENTRY}.")
            if args.command == "schedule":
                return schedule(worktrees, args)
            if args.command == "limits":
                return show_limits(worktrees, args)
            target = chosen_target(worktrees, args)
            control(worktrees, target, args.command, args.command == "cancel" or args.now,
                    getattr(args, "reason", None))
            if args.command == "cancel":
                close_executions(worktrees, target)
            return 0
        if args.command in ("run", "tick", "experiment"):
            if source != worktrees.runtime:
                raise RuntimeError(f"Use a CLI fixada em {worktrees.runtime / ENTRY}.")
            signals = controller.Signals()
            for kind in (signal.SIGINT, signal.SIGTERM):
                signal.signal(kind, signals)
            if args.command == "tick" and not args.project_dir and not args.execution:
                return controller.tick_every_project(worktrees, args, signals,
                                                     lambda root: locate_target(worktrees, root))
            return controller.launch(worktrees, args, run_target(worktrees, args), signals)
        if args.command == "release":
            from runner import releases

            if source != worktrees.runtime:
                raise RuntimeError(f"Use a CLI fixada em {worktrees.runtime / ENTRY}.")
            releases.release(worktrees, args.ref, args.output)
            return 0
        if args.command == "remove":
            from runner import installations

            if source != worktrees.runtime:
                raise RuntimeError(f"Use a CLI fixada em {worktrees.runtime / ENTRY}.")
            # Without the lock of Flexus: each project, Flexus included, is checked under its own.
            revision = worktrees.resolve(args.ref)
            path = installations.remove(worktrees, revision, confirm_unknown=args.confirm_unknown)
            print(f"Versão removida: {revision} · {path}. O commit continua validado, e a versão é reinstalada "
                  "no próximo uso.")
            return 0
        with exclusive(worktrees.common, worktrees.development):
            if args.command == "init":
                if source != worktrees.development:
                    raise RuntimeError("Inicialize o runtime pelo checkout de desenvolvimento.")
                validate_and_activate(worktrees, args.ref, initialize=True, folder=args.home)
            elif source != worktrees.runtime:
                raise RuntimeError(f"Use a CLI fixada em {worktrees.runtime / ENTRY}.")
            else:
                worktrees.active()
                if args.command == "promote":
                    validate_and_activate(worktrees, args.ref, initialize=False)
                else:
                    revision = worktrees.resolve(args.ref)
                    if not worktrees.approved(revision):
                        raise RuntimeError("Rollback exige um commit anteriormente validado.")
                    activate(worktrees, revision)
        return 0
    except KeyboardInterrupt:
        print("Execução interrompida.", file=sys.stderr)
        return 130
    except Busy as exc:
        if args.command == "tick":
            # Whoever holds the lock does the work. The next tick looks again.
            print(exc)
            return 0
        print(f"ERRO: {exc}", file=sys.stderr)
        return 1
    except (RuntimeError, OSError, ValueError, ImportError) as exc:
        print(f"ERRO: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
