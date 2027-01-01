"""Configuration of a cycle: the settings, the agents of each role and the facts that its record keeps."""
from __future__ import annotations

import argparse
from pathlib import Path

from flexus_config.configuration import resolve_config
from providers import resolve_agents
from runner.cycle import attempts
from runner.cycle.checkouts import git, tracked
from runner.cycle.cycle_resume import Stop
from runner.delivery.delivery import TRACKING
from runner.delivery.resumption import configuration_commits
from runner.install import releases
from runner.machine import state
from runner.records import telemetry


def check_consumer(worktrees, revision: str, settings: dict) -> None:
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


def _committed(root: Path, stop: Stop) -> str | None:
    """The configuration of the commit of the stop. None when the project keeps the file out of Git."""
    text = tracked(root, stop.configured, "flexus.yaml")
    if text is None:
        ignored = attempts.paths(attempts.git(root, "ls-files", "--others", "--ignored",
                                             "--exclude-standard", "-z", "--", "flexus.yaml"))
        if b"flexus.yaml" not in ignored:
            return "{}"
    return text


def read_settings(worktrees, revision: str, target, stop: Stop | None, experiment: bool) -> dict:
    """The effective configuration. An experiment uses that of the development, and a resumption that of its stop."""
    source = worktrees.development if experiment else target.root
    if not stop:
        return resolve_config(source)
    settings = resolve_config(source, committed_config=_committed(target.root, stop), profile_override=[])
    if target.consumer:
        check_consumer(worktrees, revision, settings)
    return settings


def recorded_profile(stop: Stop | None) -> str | None:
    """The record is compared with the agents of its own profile. A record from before T038 names none."""
    return stop.document["task"].get("workflow", {}).get("name") if stop else None


def announced_agents(settings: dict, harness: str | None, profile: str | None) -> dict:
    agents = resolve_agents(settings, harness, profile)
    for role, agent in agents.items():
        print(f"Papel {role}: {agent}", flush=True)
    return agents


def accept_configuration(root: Path, document: dict, described: dict,
                         authorized: bool, refs: str | None = None) -> tuple[list[str], list[str]] | None:
    """Compare the agents with the record and, when authorized, adopt the configuration commits made after the stop.

    The document is updated in memory only, so the first write of the resumption records the change with the rest.
    Return the accepted commits and the roles that changed, or None when there was nothing to accept.
    """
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


def resumed_facts(document: dict, authorizations: dict, scheduled: bool) -> dict:
    facts = {**state.fixed_cycle(document), "authorizations": authorizations}
    if scheduled:
        # Written with the adoption, so a killed Runner does not give the unit back.
        facts["auto_resume"] = {**facts["auto_resume"], "used": facts["auto_resume"]["used"] + 1}
    return facts


def new_facts(root: Path, revision: str, args: argparse.Namespace, authorizations: dict, automatic: int,
              package: bool) -> dict:
    """Automatic is the limit of automatic resumptions, 0 for none. Package says if the sessions get the context."""
    facts = {
        "project": str(root), "branch": git(root, "rev-parse", "--abbrev-ref", "HEAD"),
        "purpose": args.purpose or telemetry.PURPOSE,
        "base": git(root, "rev-parse", "HEAD"), "runtime": revision, "harness": args.harness,
        "authorizations": authorizations}
    if package:
        facts["context_builder"] = True
    if args.previous_attempts:
        facts["previous_attempts"] = True
    if automatic:
        facts["auto_resume"] = {"limit": automatic, "used": 0}
    return facts
