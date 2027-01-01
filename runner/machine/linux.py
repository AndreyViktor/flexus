"""What the environment check needs to know about Linux and WSL. It only reads, and the person runs the commands."""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
from typing import Sequence

from providers.contract import Harness

from runner.machine.scheduler import FAILURE, OK, WARNING, Finding

PROC = Path("/proc")
# A drive of Windows, as WSL mounts it.
WINDOWS_DRIVE = re.compile(r"/mnt/[a-z](/|$)")
INSTALL = "sudo apt-get install"


def wsl_version(proc: Path | None = None) -> int | None:
    """None outside WSL. The kernel of WSL1 names Microsoft with a capital letter, and the one of WSL2 does not."""
    try:
        release = ((proc or PROC) / "sys/kernel/osrelease").read_text(errors="replace")
    except OSError:
        return None
    if "Microsoft" in release:
        return 1
    return 2 if "microsoft" in release.lower() else None


def cron_running(proc: Path | None = None) -> bool:
    for comm in (proc or PROC).glob("[0-9]*/comm"):
        try:
            if comm.read_text(errors="replace").strip() in ("cron", "crond"):
                return True
        except OSError:
            continue
    return False


def cron_problem(proc: Path | None = None) -> tuple[str, str] | None:
    """Why nobody calls tick on this machine and the command that solves it, or None."""
    if not shutil.which("crontab"):
        return ("O cron não está instalado, e a retomada automática está desligada.",
                f"{INSTALL} cron && sudo service cron start")
    if not cron_running(proc):
        return "O cron não está em execução, e a retomada automática está desligada.", "sudo service cron start"
    return None


def findings(harnesses: Sequence[Harness], root: Path, proc: Path | None = None) -> list[Finding]:
    """Items that only Linux and WSL have, with the environment of the job already in place."""
    version = wsl_version(proc)
    found: list[Finding] = []
    if version == 1:
        found.append((FAILURE, "WSL", "O WSL1 não tem sandbox. No PowerShell, converta a distribuição: "
                      "wsl --set-version <distribuição> 2"))
    elif version:
        found.append((OK, "WSL", "WSL2"))
    if version and WINDOWS_DRIVE.match(str(root)):
        found.append((FAILURE, "Projeto", f"{root} está em um disco do Windows, onde o acesso é lento e os arquivos "
                      "privados do Flexus não são protegidos. Clone o projeto em uma pasta do Linux, como ~/projetos."))
    else:
        found.append((OK, "Projeto", str(root)))
    for program, package in dict.fromkeys(pair for harness in harnesses for pair in harness.linux_sandbox):
        path = shutil.which(program)
        found.append((OK, package, path) if path else
                     (FAILURE, package, f"{program} não encontrado, e o sandbox depende dele. Instale: {INSTALL} {package}"))
    for harness in harnesses:
        path = shutil.which(harness.executable)
        if version and path and WINDOWS_DRIVE.match(os.path.realpath(path)):
            found.append((FAILURE, f"{harness.label} no WSL", f"{path} é a instalação do Windows. Instale o "
                          f"{harness.label} dentro do WSL e coloque-o antes no PATH."))
    problem = cron_problem(proc)
    detail = f"{problem[0]} Rode: {problem[1]}" if problem else "em execução"
    if version == 2:
        detail += " · O WSL encerra a instância ociosa: mantenha um terminal aberto ou veja o guia."
    found.append((WARNING if problem else OK, "Cron", detail))
    return found
