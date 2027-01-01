"""Describe the launchd and cron jobs that call tick, and check them without installing anything."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import platform
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from typing import Sequence

from providers.contract import Harness, HarnessError, stop

from runner.install import data_folder
from runner.records.telemetry import DIRECTORY, mask

MINUTES = 15
SYSTEM_PATH = ("/usr/bin", "/bin", "/usr/sbin", "/sbin")
# Vixie cron reads at most this many bytes of a command and cuts or rejects the rest.
CRON_COMMAND = 999
# A signing program that needs a person may wait forever.
SIGN_TIMEOUT = 20
# A query of the installed jobs only informs, so it does not hold the cycle for long.
QUERY_TIMEOUT = 10
PRESENT, ABSENT, UNKNOWN = "present", "absent", "unknown"
OK, WARNING, FAILURE = "OK", "AVISO", "FALHA"
# Status, item and detail.
Finding = tuple[str, str, str]


def environment(executables: Sequence[str]) -> dict[str, str]:
    """Declare only PATH and HOME. The PATH of the terminal may not fit in a cron command."""
    chosen = {name: shutil.which(name) for name in ("git", "node", *executables)}
    # The current order makes each name resolve to the same file as in the terminal.
    directories = [os.path.abspath(entry) for entry in os.environ.get("PATH", "").split(os.pathsep)
                   if any(path and path == shutil.which(name, path=entry) for name, path in chosen.items())]
    return {"PATH": os.pathsep.join(dict.fromkeys((*directories, *SYSTEM_PATH))), "HOME": str(Path.home())}


def require_tools(declared: dict[str, str], executables: Sequence[str]) -> None:
    missing = [name for name in ("git", *executables) if not shutil.which(name, path=declared["PATH"])]
    if missing:
        raise RuntimeError(f"Não encontrado no PATH: {', '.join(missing)}. Nenhuma definição foi gerada.")


def script(tick: Sequence[str], common: Path) -> str:
    """Open the private log and become tick, so that a signal of the scheduler reaches it.

    The umask stays in a subshell. Otherwise the files created by the sessions would be private too.
    """
    return (f'd={shlex.quote(str(common / DIRECTORY))}; l="$d/tick.log"; '
            '[ ! -L "$d" ] && { [ -d "$d" ] || mkdir -m 700 "$d"; } && chmod 700 "$d" && '
            '[ ! -L "$l" ] && { [ -f "$l" ] || [ ! -e "$l" ]; } && (umask 077; : >>"$l") && chmod 600 "$l" && '
            f'exec {shlex.join(tick)} >>"$l" 2>&1')


def label(root: Path) -> str:
    name = re.sub(r"[^A-Za-z0-9]+", "-", root.name).strip("-") or "projeto"
    return f"flexus.tick.{name}.{hashlib.sha256(os.fsencode(root)).hexdigest()[:8]}"


def launchd(root: Path, declared: dict[str, str], command: str) -> str:
    # StartInterval would miss the runs that fall during sleep. This one runs once on wake.
    return plistlib.dumps({
        "Label": label(root),
        "ProgramArguments": ["/bin/sh", "-c", command],
        "EnvironmentVariables": declared,
        "WorkingDirectory": str(root),
        "StartCalendarInterval": [{"Minute": minute} for minute in range(0, 60, MINUTES)],
    }, sort_keys=False).decode("utf-8")


def cron(root: Path, declared: dict[str, str], command: str) -> str:
    variables = " ".join(f"{name}={shlex.quote(value)}" for name, value in declared.items())
    line = f"export {variables}; cd {shlex.quote(str(root))} && {{ {command}; }}"
    # Cron versions disagree about a backslash before another one, and a line break ends the entry.
    if "\\" in line or not line.isprintable():
        raise RuntimeError("O cron não aceita barra invertida nem caractere de controle nos caminhos. Use launchd.")
    line = line.replace("%", "\\%")
    if len(os.fsencode(line)) > CRON_COMMAND:
        raise RuntimeError(f"O comando passa de {CRON_COMMAND} bytes, o limite do cron. Use launchd.")
    return f"*/{MINUTES} * * * * {line}"


def ask(name: str, *args: str) -> subprocess.CompletedProcess | None:
    """Run a query of a scheduler. None means that the tool does not exist here."""
    path = shutil.which(name)
    if not path:
        return None
    return subprocess.run([path, *args], capture_output=True, text=True, errors="replace", stdin=subprocess.DEVNULL,
                          env={**os.environ, "LC_ALL": "C"}, timeout=QUERY_TIMEOUT)


def launchd_job(development: Path, entry: Path) -> str:
    result = ask("launchctl", "print", f"gui/{os.getuid()}/{label(development)}")
    if result is None:
        return ABSENT
    # 113 is the answer for a service that is not loaded.
    return {0: PRESENT, 113: ABSENT}.get(result.returncode, UNKNOWN)


def cron_job(development: Path, entry: Path) -> str:
    result = ask("crontab", "-l")
    if result is None:
        return ABSENT
    if result.returncode:
        return ABSENT if result.returncode == 1 and "no crontab for" in result.stderr else UNKNOWN
    # A job of one consumer does not visit the others, so only the tick of every project counts.
    # A job installed before the data folder keeps calling the old path, now a link.
    old = data_folder.previous(development) / "scripts/flexus-worktree.py"
    calls = [f"{shlex.quote(str(path))} tick" for path in (entry, old)]
    found = any(any(call in line for call in calls) and "--project-dir" not in line and not line.lstrip().startswith("#")
                for line in result.stdout.replace("\\%", "%").splitlines())
    return PRESENT if found else ABSENT


def installed(development: Path, entry: Path) -> str:
    """Tell whether a job of this machine calls the tick of every project. It reads and changes nothing."""
    answers = []
    for query in (launchd_job, cron_job):
        try:
            answers.append(query(development, entry))
        except (OSError, subprocess.TimeoutExpired):
            answers.append(UNKNOWN)
    return next(answer for answer in (PRESENT, UNKNOWN, ABSENT) if answer in answers)


def advice(development: Path, entry: Path, harness: str | None) -> list[str]:
    """Lines to show when the authorized resumptions may have nobody to make them."""
    found = installed(development, entry)
    problem = None
    if sys.platform == "linux":
        # import interno: linux importa este módulo, e no topo os dois fariam um ciclo
        from runner.machine import linux

        # A line in the crontab does nothing while cron is stopped.
        problem = linux.cron_problem()
    stopped = [f"AVISO: {problem[0]} Para ligar:", f"  {problem[1]}"] if problem else []
    if found == PRESENT:
        return stopped
    if found == UNKNOWN:
        return [*stopped,
                "AVISO: não foi possível verificar o agendador do Flexus. Confira com launchctl print ou crontab -l."]
    generate = (f"{shlex.join([sys.executable, str(entry)])} schedule {{}} "
                f"--harness {shlex.quote(harness) if harness else 'NOME'}")
    if shutil.which("launchctl"):
        plist = f"~/Library/LaunchAgents/{label(development)}.plist"
        commands = [f"{generate.format('launchd')} > {plist}", f"launchctl bootstrap gui/$(id -u) {plist}"]
    else:
        commands = [generate.format("cron"), "crontab -e  # acrescente a linha impressa"]
    return [*stopped, "AVISO: nenhum agendador do Flexus reconhecido nesta máquina. Sem ele, as retomadas automáticas só "
            "acontecem quando alguém chama tick. Para instalar:", *(f"  {command}" for command in commands)]


def check_python() -> Finding:
    """The cycle runs isolated, so packages of the user site or of PYTHONPATH do not count."""
    result = subprocess.run([sys.executable, "-I", "-B", "-c", "import jsonschema, yaml"], capture_output=True)
    if result.returncode:
        return FAILURE, "Python", f"{sys.executable} não importa jsonschema e yaml. Use o ambiente virtual do guia."
    return OK, "Python", f"{platform.python_version()} · {sys.executable}"


def check_version(name: str) -> tuple[bool, str]:
    path = shutil.which(name)
    if not path:
        return False, "não encontrado"
    try:
        result = subprocess.run([path, "--version"], capture_output=True, text=True, errors="replace")
    except OSError as exc:
        return False, f"{path} não iniciou: {exc.strerror}"
    if result.returncode:
        return False, f"{path} --version saiu com {result.returncode}"
    return True, f"{result.stdout.strip()} · {path}"


def sign(root: Path, common: Path, extra: dict[str, str]) -> str | None:
    """Sign a commit with no terminal and return the problem, if any. Its objects go to a temporary directory."""
    with tempfile.TemporaryDirectory(prefix="flexus-sign-") as temporary, tempfile.TemporaryFile() as stderr:
        objects = Path(temporary, "objects")
        objects.mkdir()
        variables = {**os.environ, "TMPDIR": temporary, "GIT_OBJECT_DIRECTORY": str(objects),
                     "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(common / "objects"), **extra}
        process = subprocess.Popen(["git", "commit-tree", "-S", "HEAD^{tree}"], cwd=root, env=variables,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=stderr,
                                   start_new_session=True)
        try:
            code = process.wait(SIGN_TIMEOUT)
        except subprocess.TimeoutExpired:
            stop(process)
            return f"sem resposta em {SIGN_TIMEOUT} s, provável espera por uma pessoa"
        except BaseException:
            stop(process)
            raise
        stderr.seek(0)
        text = mask(stderr.read().decode("utf-8", errors="replace"))
        return " ".join(text.split()) or f"código {code}" if code else None


def check_signature(root: Path, common: Path, agent: str | None) -> Finding:
    item = "Assinatura"
    setting = subprocess.run(["git", "config", "--type=bool", "--get", "commit.gpgsign"], cwd=root,
                             capture_output=True, text=True)
    if setting.returncode not in (0, 1):
        return FAILURE, item, "commit.gpgsign não pôde ser lido."
    if setting.stdout.strip() != "true":
        return OK, item, "commit.gpgsign desligado. Os commits não são assinados."
    problem = sign(root, common, {})
    if problem is None:
        return OK, item, "um commit foi assinado sem terminal nem agente de chaves."
    if agent and sign(root, common, {"SSH_AUTH_SOCK": agent}) is None:
        return WARNING, item, ("depende do agente de chaves deste terminal. O cron não tem acesso a ele. No launchd, só "
                               "funciona se o agente da sessão gráfica tiver a chave.")
    return FAILURE, item, f"não funciona sem uma pessoa: {problem}"


def check(declared: dict[str, str], harnesses: Sequence[Harness], root: Path, common: Path) -> list[Finding]:
    """Check each tool as the job would find it. This process keeps only the declared environment."""
    agent = os.environ.get("SSH_AUTH_SOCK")
    os.environ.clear()
    os.environ.update(declared)
    has_git, detail = check_version("git")
    if not has_git and sys.platform == "linux":
        detail += ". Instale: sudo apt-get install git"
    findings = [(OK if has_git else FAILURE, "Git", detail)]
    has_node, detail = check_version("node")
    findings.append((OK, "Node", detail) if has_node else
                    (WARNING, "Node", f"{detail}. Só é necessário se o harness ou os gates dependerem dele."))
    for harness in harnesses:
        try:
            harness.check()
        except (HarnessError, OSError) as exc:
            findings.append((FAILURE, harness.label, str(exc)))
        else:
            findings.append((OK, harness.label, f"{shutil.which(harness.executable)} · login não verificado"))
    findings.append(check_signature(root, common, agent) if has_git else
                    (WARNING, "Assinatura", "não verificada, porque depende do Git."))
    if sys.platform == "linux":
        # import interno: linux importa este módulo, e no topo os dois fariam um ciclo
        from runner.machine import linux

        findings += linux.findings(harnesses, root)
    return findings
