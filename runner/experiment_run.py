"""Commands of the context experiment: the plan and one execution of the protocol in a disposable repository."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
from typing import Callable

from flexus_config.configuration import resolve_config
from flexus_config.workflows import selected
from providers import resolve_agents
from runner import experiment, report
from runner.backlog import Task, parse_tasks
from runner.checkouts import git
from runner.command_line import add_cycle_options
from runner.gates import Catalog
from runner.pinned_prompt import Instructions
from runner.session import open_session


@dataclass(frozen=True)
class Runtime:
    """The active version and what the script of the commands provides, because runner does not import it."""
    worktrees: object
    revision: str
    # Target of the disposable repository, from its root and the initial commit of the task.
    target: Callable[[Path, str], object]
    # Read only when needed, so that an earlier refusal keeps its reason.
    catalog: Callable[[], Catalog]
    instructions: Callable[[object], Instructions]
    run_cycle: Callable[..., int]

    def required_gates(self) -> list[str]:
        return [gate.id for gate in self.catalog().gates if gate.required and "task" in gate.stages]


def experiment_plan(worktrees) -> int:
    """Show the protocol, the recorded executions and the estimate. No lock, no session, nothing written."""
    protocol = experiment.load_protocol(worktrees.development)
    history = experiment.executions(worktrees.common)
    sessions = report.build(report.collect(worktrees.development))["sessions"]
    cost = experiment.estimate(sessions, list(protocol.tasks), len(protocol.order))
    for line in experiment.plan(protocol, history, cost):
        print(line)
    return 0


def check_experiment_task(worktrees, task: str, base: str) -> Task:
    """The task is accepted in the current backlog and was still to do at its initial commit, which is returned."""
    current = {item.id: item for item in parse_tasks((worktrees.development / "docs/TASKS.md").read_text("utf-8"))}
    initial = {item.id: item for item in parse_tasks(git(worktrees.development, "show", f"{base}:docs/TASKS.md"))}
    if task not in current or current[task].state != "DONE" or current[task].acceptance is not None:
        raise experiment.ExperimentError(f"{task} precisa estar DONE sem aceite pendente no backlog de "
                                         "desenvolvimento.")
    if task not in initial or initial[task].state != "TODO":
        raise experiment.ExperimentError(f"{task} precisa estar TODO no commit inicial {base}.")
    return initial[task]


def additional_review(runtime: Runtime, root: Path, task: str, base: str, agent, lease: int) -> dict:
    """One reviewer session over the final commit, without the package and without the condition."""
    final = git(root, "rev-parse", "HEAD")
    path = f"docs/handoffs/{task}/revisao-adicional.json"
    instructions = runtime.instructions(runtime.target(root, base))
    required = ", ".join(runtime.required_gates())
    header = (f"Tarefa: {task}", "Papel: reviewer", f"Desenvolvimento: {root}", f"Runtime: {runtime.revision}",
              f"Gates obrigatórios do runtime: {required}", f"Handoff a gravar: {path}",
              "Revisão adicional: dê um parecer independente sobre a entrega concluída, sem alterar backlog nem "
              "handoffs anteriores nem docs/FINDINGS.md.",
              f"Commit inicial da tarefa: {base}", f"Commit final: {final}")
    prompt = "\n\n".join(("\n".join(header), *(instructions.texts[name] for name in instructions.of("reviewer"))))
    runtime.worktrees.require_active(runtime.revision)
    opened = open_session(agent, "reviewer", task, prompt, root, lease=lease)
    handoff = root / path
    text = handoff.read_text(encoding="utf-8") if handoff.is_file() and not handoff.is_symlink() else None
    metrics = {key: value for key, value in vars(opened.metrics).items()
               if isinstance(value, (int, float)) and not isinstance(value, bool)}
    return {**experiment.review_result(text, task), "commit": final, "metrics": metrics}


def run_experiment(runtime: Runtime, args: argparse.Namespace) -> int:
    """Run one task of the protocol in a disposable repository and record the execution."""
    worktrees, revision = runtime.worktrees, runtime.revision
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
    values = experiment.effective(revision, args.harness, described, runtime.required_gates(), base)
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
        target = runtime.target(root, base)
        try:
            record["code"] = runtime.run_cycle(worktrees, revision, cycle_args, experiment=target,
                                               observe=names.append)
        finally:
            state_path = root / ".git/flexus-state/current.json"
            document = json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else {}
            record.update(cycle=names[0] if names else None, commit=git(root, "rev-parse", "HEAD"),
                          state=document.get("state"), cause=document.get("cause"), reason=document.get("reason"))
            tasks = {item.id: item.state for item in parse_tasks((root / "docs/TASKS.md").read_text("utf-8"))}
            record["task_state"] = tasks.get(args.task)
        if protocol.additional_review and record["task_state"] == "DONE":
            experiment.conceal(root)
            record["review"] = additional_review(runtime, root, args.task, base, agents["reviewer"], args.lease)
        return record["code"]
    finally:
        record["ended_at"] = experiment.moment(experiment.now())
        try:
            experiment.append(worktrees.common, record)
        finally:
            experiment.discard(root)
