"""Controlled execution of the context experiment: protocol, record, comparison, interval and disposable repository.

Each execution runs one accepted task from its initial commit in a repository of its own, which holds only that
commit, so it sees no ref, handoff or record of another execution. The record lives in the shared Git directory of
the project, apart from the telemetry, and keeps only ids, commits, times, counts and metrics.
"""
from __future__ import annotations

from dataclasses import dataclass
import datetime
import json
import os
from pathlib import Path
import secrets
import shutil
import stat
import subprocess

from flexus_config.configuration import ConfigError
from runner.delivery.handoffs import read_handoff, review_counts
from runner.delivery.roles import REVIEWER

DIRECTORY = "flexus-experiment"
EXECUTIONS = "executions.jsonl"
PROTOCOL = Path("experiments/contexto.json")
VERSION = "0.1.0"
CONDITIONS = ("A", "B")
BRANCH = "experiment"
MOMENT = "%Y-%m-%dT%H:%M:%SZ"
# Git settings copied to the disposable repository, so its commits keep the author and the signature of the project.
COPIED = ("user.name", "user.email", "user.signingkey", "gpg.format", "gpg.ssh.program",
          "gpg.ssh.allowedSignersFile", "commit.gpgsign", "tag.gpgSign")
# Severities that count as a finding of the additional review. A note does not.
SEVERITIES = ("high", "medium", "low")


class ExperimentError(RuntimeError):
    """The execution is refused before any session."""


@dataclass(frozen=True)
class Protocol:
    tasks: dict[str, str]
    order: tuple[str, ...]
    interval_hours: float
    additional_review: bool


def _git(root: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)
    if result.returncode:
        raise ExperimentError(f"git {' '.join(args)}: {(result.stderr or result.stdout).strip()}")
    return result.stdout.strip()


def load_protocol(root: Path, path: Path = PROTOCOL) -> Protocol:
    """Read the protocol and resolve each initial commit to its full id."""
    try:
        document = json.loads((root / path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ExperimentError(f"Protocolo ausente: {path}.") from None
    except ValueError:
        raise ExperimentError(f"Protocolo inválido: {path} não é JSON.") from None
    try:
        if document.get("version") != VERSION:
            raise ExperimentError(f"Protocolo {path}: versão {document.get('version')} desconhecida; use {VERSION}.")
        order = tuple(document["order"])
        interval = document["interval_hours"]
        review = document["additional_review"]
        entries = document["tasks"]
        if (not order or set(order) - set(CONDITIONS) or isinstance(interval, bool)
                or not isinstance(interval, (int, float)) or interval < 0 or not isinstance(review, bool)
                or not entries):
            raise ExperimentError(f"Protocolo {path}: ordem, intervalo, revisão ou tarefas inválidos.")
        tasks = {}
        for entry in entries:
            task, base = entry["id"], entry["base"]
            if task in tasks:
                raise ExperimentError(f"Protocolo {path}: {task} repetida.")
            try:
                tasks[task] = _git(root, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{base}^{{commit}}")
            except ExperimentError:
                raise ExperimentError(f"Protocolo {path}: commit inicial {base} de {task} inexistente ou ambíguo.") from None
    except (AttributeError, KeyError, TypeError):
        raise ExperimentError(f"Protocolo {path}: campos obrigatórios ausentes ou inválidos.") from None
    return Protocol(tasks, order, float(interval), review)


def executions(common: Path) -> list[dict]:
    """Recorded executions. A cut last line, left by a stop, is ignored."""
    path = common / DIRECTORY / EXECUTIONS
    if path.is_symlink():
        raise ExperimentError(f"Registro do experimento recusado: {path} é um link simbólico.")
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    recorded = []
    for number, line in enumerate(lines, 1):
        try:
            recorded.append(json.loads(line))
        except ValueError:
            if number == len(lines):
                break
            raise ExperimentError(f"Registro do experimento recusado: linha {number} inválida.") from None
    return recorded


def append(common: Path, record: dict) -> None:
    """Add one line to a private file, without following a link."""
    directory = common / DIRECTORY
    directory.mkdir(mode=0o700, exist_ok=True)
    if directory.is_symlink() or not stat.S_ISDIR(directory.lstat().st_mode):
        raise ExperimentError(f"Registro do experimento recusado: {directory} não é um diretório.")
    directory.chmod(0o700)
    descriptor = os.open(directory / EXECUTIONS, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "a", encoding="utf-8") as file:
        file.write(json.dumps(record, sort_keys=True) + "\n")
        file.flush()
        os.fsync(file.fileno())


def effective(runtime: str, harness: str | None, agents: dict, required: list[str], base: str) -> dict:
    """Values that must be the same in every execution. Only the Context Builder changes with the condition."""
    return {"runtime": runtime, "harness": harness, "agents": agents, "gates": sorted(required), "base": base}


def differences(expected: dict, actual: dict) -> list[dict]:
    """Each field that differs from the reference, with both values."""
    found = []
    for field in sorted(set(expected) | set(actual)):
        if field == "agents":
            roles = sorted(set(expected.get(field) or {}) | set(actual.get(field) or {}))
            found += [{"field": f"agents.{role}", "expected": (expected.get(field) or {}).get(role),
                       "actual": (actual.get(field) or {}).get(role)}
                      for role in roles if (expected.get(field) or {}).get(role) != (actual.get(field) or {}).get(role)]
        elif expected.get(field) != actual.get(field):
            found.append({"field": field, "expected": expected.get(field), "actual": actual.get(field)})
    return found


def reference(history: list[dict], base: str) -> dict | None:
    """Values of the first recorded execution. Without one, the initial commit of the protocol is the reference."""
    for record in history:
        if record.get("effective"):
            return {**record["effective"], "base": base}
    return None


def _moment(text: str) -> datetime.datetime:
    return datetime.datetime.strptime(text, MOMENT).replace(tzinfo=datetime.timezone.utc)


def now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)


def moment(value: datetime.datetime) -> str:
    return value.strftime(MOMENT)


def check_interval(history: list[dict], task: str, hours: float, at: datetime.datetime | None = None) -> None:
    """Refuse an execution of the task before the interval since the end of the previous one, or its start."""
    at = at or now()
    previous = [_moment(record.get("ended_at") or record["started_at"]) for record in history if record["task"] == task]
    if previous:
        allowed = max(previous) + datetime.timedelta(hours=hours)
        if at < allowed:
            raise ExperimentError(f"Intervalo do protocolo: {task} só pode rodar de novo a partir de "
                                  f"{moment(allowed)}.")


def repetition(history: list[dict], task: str, condition: str) -> int:
    return 1 + sum(record["task"] == task and record["condition"] == condition for record in history)


def estimate(sessions: list[dict], tasks: list[str], runs: int) -> dict:
    """Baseline cost of each task times its executions, plus the mean reviewer session for each additional review.

    Sessions are those of runner.report, and the ones of an experiment never count as baseline.
    """
    def cost(session: dict) -> float | None:
        # The report shows each number with its origin.
        value = session.get("estimated_cost_usd")
        return value.get("value") if isinstance(value, dict) else value

    baseline = [session for session in sessions if session.get("purpose") != "experiment"]
    by_task = {}
    for task in tasks:
        known = [cost(session) for session in baseline if session.get("task") == task and cost(session) is not None]
        by_task[task] = round(sum(known) * runs, 4) if known else None
    reviews = [cost(session) for session in baseline
               if session.get("role") == "reviewer" and cost(session) is not None]
    review = round(sum(reviews) / len(reviews) * runs * len(tasks), 4) if reviews else None
    total = None if None in by_task.values() else round(sum(by_task.values()) + (review or 0), 4)
    return {"tasks": by_task, "review": review, "total": total}


def plan(protocol: Protocol, history: list[dict], cost: dict) -> list[str]:
    """Lines shown without the cost authorization."""
    lines = [f"Ordem por tarefa: {', '.join(protocol.order)} · intervalo {protocol.interval_hours:g} h · revisão "
             f"adicional {'sim' if protocol.additional_review else 'não'}"]
    for task, base in protocol.tasks.items():
        done = [record for record in history if record["task"] == task]
        following = protocol.order[len(done)] if len(done) < len(protocol.order) else "concluída"
        value = cost["tasks"].get(task)
        lines.append(f"{task} · commit inicial {base} · execuções registradas {len(done)} "
                     f"({', '.join(record['condition'] for record in done) or 'nenhuma'}) · próxima {following} · "
                     f"estimativa {'indisponível' if value is None else f'US$ {value:.2f}'}")
    review, total = cost["review"], cost["total"]
    lines.append(f"Revisões adicionais: {'indisponível' if review is None else f'US$ {review:.2f}'} · total: "
                 f"{'indisponível' if total is None else f'US$ {total:.2f}'}")
    lines.append("Nada foi executado. Repita com --authorize-cost para executar uma tarefa numa condição.")
    return lines


def destination(development: Path) -> Path:
    """A random path beside the development checkout, which does not reveal the condition."""
    parent = development.with_name(f"{development.name}-experiment")
    parent.mkdir(mode=0o700, exist_ok=True)
    return parent / secrets.token_hex(8)


def prepare(development: Path, base: str, root: Path) -> None:
    """A new repository with only the initial commit on its own branch, without remotes or other refs."""
    root.mkdir(mode=0o700)
    _git(root, "init", "-q", "-b", BRANCH)
    for key in COPIED:
        result = subprocess.run(["git", "config", "--get", key], cwd=development, capture_output=True, text=True)
        if not result.returncode:
            _git(root, "config", key, result.stdout.strip())
    _git(root, "config", "maintenance.auto", "false")
    _git(root, "fetch", "-q", "--no-tags", "--no-write-fetch-head", str(development),
         f"{base}:refs/heads/{BRANCH}-base")
    _git(root, "checkout", "-q", "-B", BRANCH, f"{BRANCH}-base")
    _git(root, "branch", "-q", "-D", f"{BRANCH}-base")
    _git(root, "reflog", "expire", "--expire=now", "--all")


def discard(root: Path) -> None:
    shutil.rmtree(root, ignore_errors=True)
    if root.parent.is_dir() and not any(root.parent.iterdir()):
        root.parent.rmdir()


def conceal(root: Path) -> None:
    """Remove the cycle records (.git/flexus-*) that would reveal the condition to the additional review."""
    for path in (root / ".git").glob("flexus-*"):
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink()


def review_result(text: str | None, task: str) -> dict:
    """Approval and findings above note of the additional review, without any text of the agent."""
    if text is None:
        return {"approved": False, "findings": None, "error": "handoff ausente"}
    try:
        handoff = read_handoff(text, REVIEWER, task, "revisão adicional")
    except ConfigError:
        return {"approved": False, "findings": None, "error": "handoff inválido"}
    severity = review_counts(handoff)["severity"]
    return {"approved": handoff["verdict"] == "approved",
            "findings": {name: severity.get(name, 0) for name in SEVERITIES}, "error": None}
