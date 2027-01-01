"""Options of run: the combinations refused before anything is read or written, the limits and the authorizations."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

from flexus_config.configuration import project_declares
from runner.cycle.cycle import MAX_AUTO_RESUMES
from runner.delivery.delivery import MAX_RECOVERIES


def refuse(args: argparse.Namespace, scheduled: bool) -> None:
    """scheduled is a run that tick started, without a person."""
    package_option = "--context-builder" if args.context_builder else "--no-context-builder"
    fixed = [name for name, value in (("--tasks", args.tasks), ("--max-tasks", args.max_tasks),
                                      ("--recoveries", args.recoveries), ("--harness", args.harness),
                                      ("--auto-resume", args.auto_resume), ("--purpose", args.purpose),
                                      (package_option, args.context_builder),
                                      ("--previous-attempts", args.previous_attempts or None))
             if value is not None]
    if args.previous_attempts and not args.context_builder and not args.resume:
        raise RuntimeError("--previous-attempts exige --context-builder.")
    for option, value in (("--confirm-partial", args.confirm_partial), ("--now", args.now),
                          ("--accept-config", args.accept_config)):
        if value and not args.resume:
            raise RuntimeError(f"{option} exige --resume.")
    if args.accept_config and scheduled:
        raise RuntimeError("--accept-config exige uma pessoa e não vale para tick.")
    if args.resume and fixed:
        raise RuntimeError(f"--resume continua o ciclo registrado e não aceita {', '.join(fixed)}.")


@dataclass(frozen=True)
class Choice:
    """What the operator chose for the cycle. Without recoveries, the configuration of the project gives them."""
    harness: str | None
    selected: list[str] | None
    maximum: int
    recoveries: int | None
    logs: bool
    overage: bool

    def authorizations(self, recoveries: int) -> dict:
        return {"recoveries": recoveries, "logs": self.logs, "overage": self.overage}


def choose(args: argparse.Namespace, document: dict | None) -> Choice:
    """The choice of the command, or that of the recorded cycle, within the limits."""
    if document:
        # The record says what the operator chose. Sessions can write it, so it never authorizes cost or capture:
        # --allow-overage and --logs count only when this command repeats them.
        recorded = document["cycle"]
        harness, selected, maximum = recorded["harness"], recorded["selection"], recorded["limit"]
        recoveries = recorded["authorizations"]["recoveries"]
    else:
        harness, selected, recoveries = args.harness, args.tasks, args.recoveries
        maximum = args.max_tasks if args.max_tasks is not None else (len(args.tasks or ()) or args.parallel or 1)
    if not 1 <= maximum <= 35:
        raise RuntimeError("--max-tasks deve estar entre 1 e 35.")
    # An absent option is resolved after the configuration is read. A given one is refused before that.
    if recoveries is not None and not 0 <= recoveries <= MAX_RECOVERIES:
        raise RuntimeError(f"--recoveries deve estar entre 0 e {MAX_RECOVERIES}.")
    if not 0 <= (args.auto_resume or 0) <= MAX_AUTO_RESUMES:
        raise RuntimeError(f"--auto-resume deve estar entre 0 e {MAX_AUTO_RESUMES}.")
    return Choice(harness, selected, maximum, recoveries, args.logs, args.allow_overage)


def resumption_limit(args: argparse.Namespace, document: dict | None, settings: dict) -> int:
    """A recorded cycle keeps what it has. A new one takes the option, 0 included, or else the project setting."""
    if document:
        return document["cycle"].get("auto_resume", {}).get("limit", 0)
    return settings["auto_resume"] if args.auto_resume is None else args.auto_resume


def recovery_limit(args: argparse.Namespace, document: dict | None, settings: dict, root: Path) -> tuple[int, str]:
    """The recoveries of the cycle and where the number came from, with the precedence of resumption_limit."""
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


def package_choice(args: argparse.Namespace, document: dict | None, settings: dict, root: Path) -> tuple[bool, str]:
    """Whether the sessions of the cycle get the context package and where that came from."""
    if document:
        # A cycle without the package records no key, as those recorded before it became the default.
        return bool(document["cycle"].get("context_builder")), "ciclo registrado"
    if args.context_builder is not None:
        return args.context_builder, "--context-builder" if args.context_builder else "--no-context-builder"
    return settings["context_builder"], "flexus.yaml" if project_declares(root, "context_builder") else "padrão"


def describe_package(enabled: bool, origin: str) -> str:
    return f"Pacote de contexto: {'ligado' if enabled else 'desligado'} ({origin})."
