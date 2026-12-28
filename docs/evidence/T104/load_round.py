"""Run every worktrees-* group of the catalog at the same time, with artificial CPU load (T104 C4).

Run it from the root of a temporary clone of the commit, with the Python of the project environment:
    /caminho/.venv/bin/python -B docs/evidence/T104/load_round.py <pasta das saídas, fora do Git>
It prints the commit, the load, the CPUs, the uptime and the result of each group, with no other test output.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, os.getcwd())
from runner import gates  # noqa: E402

# Each load process keeps one CPU busy and ends by itself if this script dies.
BUSY = "import os\nparent = os.getppid()\nwhile os.getppid() == parent:\n    for _ in range(10**6): pass"


def uptime() -> str:
    return subprocess.run(["uptime"], capture_output=True, text=True, check=True).stdout.strip()


def main() -> int:
    outputs = Path(sys.argv[1])
    outputs.mkdir(parents=True, exist_ok=True)
    catalog = json.loads(Path("quality-gates/dogfood.json").read_text(encoding="utf-8"))["gates"]
    groups = [gate for gate in catalog if gate["id"].startswith("worktrees-")]
    cpus = os.cpu_count()
    commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    print(f"commit {commit} · {len(groups)} grupos · {2 * cpus} processos de carga · {cpus} CPUs")
    print(f"uptime no início: {uptime()}", flush=True)
    load, running, results = [], {}, {}
    started = time.monotonic()
    try:
        load = [subprocess.Popen([sys.executable, "-c", BUSY]) for _ in range(2 * cpus)]
        for gate in groups:
            with (outputs / f"{gate['id']}.log").open("w") as output:
                running[gate["id"]] = subprocess.Popen([sys.executable, *gate["python"]], stdout=output,
                                                       stderr=subprocess.STDOUT)
        while running:
            for name, process in list(running.items()):
                if process.poll() is None:
                    continue
                del running[name]
                results[name] = process.returncode
                text = (outputs / f"{name}.log").read_text(encoding="utf-8", errors="replace")
                counted = [line for line in text.splitlines() if line.startswith(("Ran ", "OK", "FAILED"))]
                print(f"{name}: código {process.returncode} · {' · '.join(counted)} · "
                      f"terminou em {time.monotonic() - started:.0f} s", flush=True)
                if process.returncode:
                    print(f"  testes que falharam: {', '.join(gates.failed_tests(text)) or 'nenhum identificado'}")
            time.sleep(0.5)
    finally:
        for process in [*running.values(), *load]:
            process.kill()
            process.wait()
    print(f"uptime no fim: {uptime()}")
    print(f"duração total: {time.monotonic() - started:.0f} s")
    return int(any(results.values()))


if __name__ == "__main__":
    raise SystemExit(main())
