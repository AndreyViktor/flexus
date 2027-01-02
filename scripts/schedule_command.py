"""The command that prints or checks the scheduled job that calls tick."""
from __future__ import annotations

import argparse
import sys

from runner.machine import scheduler
from runner.machine.targets import locate_target


def schedule_command(worktrees, args: argparse.Namespace) -> int:
    """Print a job that calls tick, or check its environment. It takes no lock, writes nothing and installs nothing."""
    checking = args.action == "check"
    if checking:
        findings = [scheduler.check_python()]
        # Nothing else can be resolved without the configuration dependencies.
        if findings[0][0] == scheduler.FAILURE:
            print(" · ".join(findings[0]))
            return 1
    # import interno: só depois da conferência do Python, que vale mesmo sem as dependências
    from flexus_config.configuration import resolve_config
    # import interno: só depois da conferência do Python, que vale mesmo sem as dependências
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
    tick = [sys.executable, str(worktrees.runtime / "scripts/flexus-worktree.py"), "tick",
            *(["--project-dir", str(target.root)] if target.consumer else [])]
    write = {"launchd": scheduler.launchd, "cron": scheduler.cron}[args.action]
    print(write(target.root, declared, scheduler.script(tick, target.common)).rstrip("\n"))
    return 0
