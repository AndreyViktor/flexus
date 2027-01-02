"""Run one group of tests/runner, so the suite is split into gates that run at the same time.

Uso: python tests/run_group.py <grupo>. Todo grupo confere antes a divisão inteira: um arquivo test*.py de
tests/runner fora dos grupos, repetido ou inexistente reprova sem rodar teste.
"""
from collections import Counter
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
SUITE = ROOT / "tests/runner"
# Os nomes ficam aqui, e não no catálogo: o ciclo usa o catálogo da versão ativa, e um arquivo novo
# precisa rodar antes da promoção. Cada nome é test_<nome>.py.
GROUPS = {
    "resume": "code_limits code_rules committed_delivery doc_links duplicates import_cycles inner_imports resume resume_start unnoticed",
    "roles": "checking division escalation escalation_records escalation_resume facts file_sizes handoffs reading role_flow role_scope second_review "
             "test_declaration workflow_flow",
    "recovery": "causes gates recovery refusals requests resume_reuse reuse state status turn_reuse validity waits",
    "cycle": "backlog calibration context cycle events executions experiment experiment_decision experiment_report "
             "cycle_guards findings home installation_guards installations integration ledger limits linux notices opening parallel prices "
             "profile_agents_flow profile_marker profile_selection releases "
             "launcher report rereads runbook runbook_run runtime_files schedule scheduler task_runner telemetry token_divergence tracking versions",
}


def files(group):
    return [f"test_{name}.py" for name in GROUPS[group].split()]


def division_errors():
    listed = Counter(name for group in GROUPS for name in files(group))
    # O padrão do discover, para não deixar de fora um arquivo que ele rodaria.
    found = {path.name for path in SUITE.rglob("test*.py")}
    problems = (("fora dos grupos", found - set(listed)),
                ("inexistente", set(listed) - found),
                ("repetido", {name for name, count in listed.items() if count > 1}))
    return [f"{problem}: {', '.join(sorted(names))}" for problem, names in problems if names]


def load(group):
    loader = unittest.TestLoader()
    return unittest.TestSuite(loader.discover(str(SUITE), pattern=name) for name in files(group))


def main(arguments):
    if len(arguments) != 1 or arguments[0] not in GROUPS:
        print(f"Uso: run_group.py <{'|'.join(GROUPS)}>", file=sys.stderr)
        return 2
    errors = division_errors()
    if errors:
        print("Divisão de tests/runner inválida em tests/run_group.py. " + "; ".join(errors), file=sys.stderr)
        return 1
    # Como em `python -m unittest`: a raiz do repositório no caminho, no lugar de tests/, e os avisos visíveis.
    sys.path[0] = str(ROOT)
    runner = unittest.TextTestRunner(verbosity=2, warnings=None if sys.warnoptions else "default")
    return 0 if runner.run(load(arguments[0])).wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
