"""Options of run that cannot go together, refused before anything is read or written."""
from __future__ import annotations

import argparse


def refuse(args: argparse.Namespace, scheduled: bool) -> None:
    """scheduled is a run that tick started, without a person."""
    fixed = [name for name, value in (("--tasks", args.tasks), ("--max-tasks", args.max_tasks),
                                      ("--recoveries", args.recoveries), ("--harness", args.harness),
                                      ("--auto-resume", args.auto_resume), ("--purpose", args.purpose),
                                      ("--context-builder", args.context_builder or None),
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
