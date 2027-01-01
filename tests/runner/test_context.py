"""Rehearse the Context Builder: a deterministic package by role, the limit, references and refusals (T035)."""
import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from delivery_case import DeliveryCase, DEVELOPER, OLD_TEST, PLAN_LISTS, PLANNER, REVIEWER, TESTER

PLAN = "docs/handoffs/T001/1-technical_planner.json"
MARK = "total soma a lista"
TOKEN = "ghp_" + "a" * 36


class ContextBuilderTests(DeliveryCase):
    """The package that runner.context.build gives each role, read from Git commits only (T035)."""

    def setUp(self):
        super().setUp()
        self.base = self.git("rev-parse", "HEAD")

    def plan(self, files):
        """Commit a planner handoff 0.3.0 that cites the given files, and return its commit."""
        self.write(PLAN, json.dumps({
            "version": "0.3.0", "task": "T001", "role": PLANNER,
            "criteria": [{"id": "C1", "criterion": MARK, "verification": OLD_TEST}],
            "steps": ["testar", "implementar"], "files": files, **dict.fromkeys(PLAN_LISTS, []),
        }))
        self.commit("docs: plano")
        return self.git("rev-parse", "HEAD")

    def build(self, role, plan, **fields):
        from runner import context
        stages = [{"role": PLANNER, "base": self.base, "handoff": PLAN, "commit": plan}]
        return context.build(root=self.root, commit=plan, task_id="T001", role=role, base=self.base,
                             stages=stages, rules=[], **fields)

    def blob(self, plan, path):
        return subprocess.run(["git", "show", f"{plan}:{path}"], cwd=self.root, capture_output=True,
                              check=True).stdout

    def test_same_input_gives_same_package_with_hashes(self):
        plan = self.plan([{"path": "product.py", "symbols": ["total"], "reason": "soma", "new": False}])
        first = self.build(DEVELOPER, plan)
        self.assertEqual(first, self.build(DEVELOPER, plan))
        self.assertIn(hashlib.sha256(self.blob(plan, PLAN)).hexdigest(), first)

    def test_item_line_names_project_commit_and_hash(self):
        plan = self.plan([])
        text = self.build(DEVELOPER, plan)
        line = next(line for line in text.splitlines() if line.startswith(f"- projeto · {PLAN} · "))
        self.assertTrue(str(self.root) in line, "raiz do projeto ausente na linha do manifesto")
        self.assertIn(plan, line)
        self.assertIn(hashlib.sha256(self.blob(plan, PLAN)).hexdigest(), line)

    def test_tester_package_has_plan_and_test_files_but_not_code(self):
        plan = self.plan([{"path": "product.py", "symbols": [], "reason": "soma", "new": False},
                          {"path": OLD_TEST, "symbols": [], "reason": "RED", "new": False}])
        text = self.build(TESTER, plan)
        self.assertIn(PLAN, text)
        self.assertIn("product.NAME, 'flexus'", text)
        self.assertNotIn("return 0", text)

    def test_item_over_limit_becomes_reference_and_exact_fit_is_included(self):
        plan = self.plan([])
        size = len(self.blob(plan, PLAN))
        self.assertIn(MARK, self.build(TESTER, plan, limit=size))
        reduced = self.build(TESTER, plan, limit=size - 1)
        self.assertNotIn(MARK, reduced)
        self.assertIn(f"{size} bytes · handoff do plano aceito · referência", reduced)
        self.assertIn(f"{PLAN}: referência: linhas 1-", reduced)
        self.assertIn(f"{size} bytes acima do limite restante de {size - 1} bytes", reduced)

    def test_refused_paths_never_reach_the_package(self):
        outside = tempfile.TemporaryDirectory(prefix="flexus-fora-")
        self.addCleanup(outside.cleanup)
        absolute = str(Path(outside.name, "fora.txt"))
        Path(absolute).write_text("SEGREDO-ABSOLUTO\n", encoding="utf-8")
        self.write(".gitignore", "ignorado.txt\n")
        self.write(".env", "SEGREDO-ENV\n")
        self.write("config/.env.local", "SEGREDO-LOCAL\n")
        self.write("ignorado.txt", "SEGREDO-IGNORADO\n")
        self.write("secret.txt", "SEGREDO-LINK\n")
        os.symlink("secret.txt", self.root / "link.txt")
        self.git("add", "-f", ".gitignore", ".env", "config/.env.local", "ignorado.txt", "secret.txt", "link.txt")
        self.git("commit", "-qm", "docs: arquivos recusados")
        refused = [absolute, ".env", "config/.env.local", "ignorado.txt", "link.txt"]
        plan = self.plan([{"path": path, "symbols": [], "reason": "entrega", "new": False}
                          for path in [*refused, "product.py"]])
        text = self.build(DEVELOPER, plan)
        for secret in ("SEGREDO-ABSOLUTO", "SEGREDO-ENV", "SEGREDO-LOCAL", "SEGREDO-IGNORADO", "SEGREDO-LINK"):
            self.assertNotIn(secret, text)
        for path in refused:
            self.assertIn(path, text)
        self.assertIn("NAME = 'flexus'", text)

    def test_included_text_is_masked(self):
        self.write("notes.txt", f"token {TOKEN}\n")
        self.commit("docs: notas")
        plan = self.plan([{"path": "notes.txt", "symbols": [], "reason": "entrega", "new": False}])
        text = self.build(DEVELOPER, plan)
        self.assertIn("token", text)
        self.assertNotIn(TOKEN, text)

    def test_rules_stay_whole_outside_the_limit_for_every_role(self):
        from runner import context
        plan = self.plan([{"path": "product.py", "symbols": [], "reason": "soma", "new": False}])
        rule = context.Rule(context.RUNTIME, "AGENTS.md", plan, "REGRA " * 50)
        stages = [{"role": PLANNER, "base": self.base, "handoff": PLAN, "commit": plan}]
        for role in (PLANNER, TESTER, DEVELOPER, REVIEWER):
            text = context.build(root=self.root, commit=plan, task_id="T001", role=role, base=self.base,
                                 stages=stages, rules=[rule], limit=10)
            self.assertIn(f"AGENTS.md · {plan} · sha256", text, role)
            self.assertIn("regra obrigatória", text, role)
            self.assertIn("referência", text, role)
            self.assertNotIn("NAME = 'flexus'", text, role)

    def test_developer_items_follow_the_plan_once_and_symbols_become_excerpts(self):
        plan = self.plan([{"path": "product.py", "symbols": ["total", "falta"], "reason": "soma", "new": False},
                          {"path": "product.py", "symbols": ["total"], "reason": "soma", "new": False},
                          {"path": "novo.py", "symbols": [], "reason": "novo", "new": True}])
        text = self.build(DEVELOPER, plan)
        self.assertEqual(text.count("### product.py#total"), 1)
        self.assertIn("def total(values):\n    return 0", text)
        self.assertNotIn("NAME = 'flexus'", text)
        self.assertIn("product.py#falta: símbolo não encontrado", text)
        self.assertIn("novo.py: ausente no commit", text)
        self.assertLess(text.index(f"### {PLAN}"), text.index("### product.py#total"))

    def test_reviewer_gets_the_diff_and_planner_gets_backlog_and_progress(self):
        plan = self.plan([])
        review = self.build(REVIEWER, plan)
        self.assertIn(f"git diff {self.base}..{plan}", review)
        self.assertIn("docs/evidence/T001.md: ausente no commit", review)
        planning = self.build(PLANNER, plan)
        self.assertIn("| T001 | TODO |", planning)
        self.assertIn("### docs/PROGRESS.md", planning)
        self.assertNotIn(f"### {PLAN}", planning)

    def test_planner_gets_adrs_cited_in_the_row_and_in_spec_sections(self):
        self.write("docs/adr/0001-linha.md", "ADR-DA-LINHA\n")
        self.write("docs/adr/0002-secao.md", "ADR-DA-SECAO\n")
        self.write("docs/specs/total.md", "# Total\n\n## Soma\n\nVer [ADR](../adr/0002-secao.md) e "
                   "[fora](../../../fora/adr/x.md).\n")
        self.backlog("T001 | TODO | — | somar valores | [Soma](specs/total.md#soma), [ADR](adr/0001-linha.md)")
        plan = self.plan([])
        text = self.build(PLANNER, plan)
        self.assertIn("### docs/specs/total.md#soma", text)
        self.assertIn("ADR-DA-LINHA", text)
        self.assertIn("ADR-DA-SECAO", text)
        self.assertIn("caminho fora do projeto recusado", text)

    def test_row_and_section_keep_their_file_lines_and_a_repeated_link_enters_once(self):
        self.write("docs/specs/total.md", "# Total\n\nIntro.\n\n## Soma\n\nSomar.\n\n## Outra\n")
        self.backlog("T000 | DONE | — | antes | —",
                     "T001 | TODO | — | somar | [Soma](specs/total.md#soma), [de novo](specs/total.md#soma)")
        plan = self.plan([])
        text = self.build(PLANNER, plan)
        self.assertIn("### docs/TASKS.md (linhas 2-2)", text)
        self.assertIn("### docs/specs/total.md#soma (linhas 5-8)", text)
        self.assertEqual(text.count("### docs/specs/total.md#soma"), 1)
        small = self.build(PLANNER, plan, limit=0)
        self.assertIn("docs/TASKS.md: referência: linhas 2-2", small)
        self.assertIn("docs/specs/total.md#soma: referência: linhas 5-8", small)

    def test_reviewer_diff_leaves_out_refused_paths_and_warns(self):
        self.write(".gitignore", "ignorado.txt\n")
        self.commit("docs: ignorar")
        self.base = self.git("rev-parse", "HEAD")
        self.write(".env", "SEGREDO-ENV\n")
        self.write("config/.env.local", "SEGREDO-LOCAL\n")
        self.write("ignorado.txt", "SEGREDO-IGN\n")
        self.write("product.py", "NAME = 'flexus'\n\n\ndef total(values):\n    return sum(values)\n")
        self.git("add", "-f", ".env", "config/.env.local", "ignorado.txt", "product.py")
        self.git("commit", "-qm", "feat: entrega com segredos")
        plan = self.plan([])
        text = self.build(REVIEWER, plan)
        for secret in ("SEGREDO-ENV", "SEGREDO-LOCAL", "SEGREDO-IGN"):
            self.assertNotIn(secret, text)
        self.assertIn(".env: arquivo .env recusado; fora do diff", text)
        self.assertIn("config/.env.local: arquivo .env recusado; fora do diff", text)
        self.assertIn("ignorado.txt: arquivo ignorado pelo Git recusado; fora do diff", text)
        self.assertIn("return sum(values)", text)

    def test_rule_and_item_lines_carry_runtime_and_package_version(self):
        from runner import context, validity
        plan = self.plan([])
        rule = context.Rule(context.RUNTIME, "AGENTS.md", plan, "REGRA")
        text = context.build(root=self.root, commit=plan, task_id="T001", role=DEVELOPER, base=self.base,
                             stages=[{"role": PLANNER, "base": self.base, "handoff": PLAN, "commit": plan}],
                             rules=[rule], runtime="f" * 40)
        lines = [line for line in text.splitlines() if line.startswith(("- runtime · ", "- projeto · "))]
        self.assertEqual(len(lines), 2)
        for line in lines:
            self.assertIn(f"projeto {self.root} · runtime {'f' * 40} · pacote {validity.VERSION}", line)

    def test_plan_file_changed_since_the_plan_comes_current_and_marked(self):
        self.write("velho.py", "X = 1\n")
        self.commit("feat: velho")
        plan = self.plan([{"path": "product.py", "symbols": ["total"], "reason": "soma", "new": False},
                          {"path": "velho.py", "symbols": [], "reason": "igual", "new": False},
                          {"path": "novo.py", "symbols": [], "reason": "novo", "new": True}])
        before = hashlib.sha256(b"def total(values):\n    return 0\n").hexdigest()
        self.write("product.py", "NAME = 'flexus'\n\n\ndef total(values):\n    return sum(values)\n")
        self.write("novo.py", "Y = 2\n")
        self.commit("feat: entrega")
        head = self.git("rev-parse", "HEAD")
        from runner import context
        stages = [{"role": PLANNER, "base": self.base, "handoff": PLAN, "commit": plan}]
        for role in (DEVELOPER, REVIEWER):
            text = context.build(root=self.root, commit=head, task_id="T001", role=role, base=self.base,
                                 stages=stages, rules=[])
            self.assertIn("return sum(values)", text, role)
            self.assertNotIn("return 0", text.split("### product.py#total")[1].split("###")[0], role)
            mark = f"alterado desde o plano em {plan}, sha256 anterior {before}"
            self.assertIn(f"### product.py#total (linhas 4-5) · {mark}", text, role)
            self.assertRegex(text, rf"- projeto · product.py#total · .* · {mark}")
            self.assertIn("### velho.py (linhas 1-1)\n", text, role)
            self.assertIn(f"### novo.py (linhas 1-1) · ausente no plano em {plan}", text, role)
        review = context.build(root=self.root, commit=head, task_id="T001", role=REVIEWER, base=self.base,
                               stages=stages, rules=[])
        self.assertLess(review.index("### git diff"), review.index("### product.py#total"))

    def test_abandoned_attempt_never_reaches_the_package(self):
        old = "docs/handoffs/T001/3-developer.json"
        self.write(old, json.dumps({"role": DEVELOPER, "summary": "TENTATIVA-VELHA"}))
        self.write("docs/PROGRESS.md", f"estado\nver [velho](handoffs/T001/3-developer.json)\n"
                                       "ref refs/flexus/attempts/T001-1\n")
        self.commit("docs: tentativa 1")
        self.git("update-ref", "refs/flexus/attempts/T001-1", "HEAD")
        self.base = self.git("rev-parse", "HEAD")
        plan = self.plan([{"path": old, "symbols": [], "reason": "antigo", "new": False},
                          {"path": "docs/PROGRESS.md", "symbols": [], "reason": "estado", "new": False}])
        # An indented handoff, as the roles write it: only the line that cites the old handoff is omitted.
        self.write(PLAN, json.dumps(json.loads(self.blob(plan, PLAN)), indent=2))
        self.commit("docs: plano indentado")
        plan = self.git("rev-parse", "HEAD")
        from runner import context
        stages = [{"role": PLANNER, "base": self.base, "handoff": PLAN, "commit": plan}]
        for role, omitted in ((PLANNER, 2), (DEVELOPER, 3)):
            text = context.build(root=self.root, commit=plan, task_id="T001", role=role, base=self.base,
                                 stages=stages, rules=[], attempt=2)
            self.assertNotIn("TENTATIVA-VELHA", text, role)
            self.assertNotIn("refs/flexus/attempts/T001-1", text, role)
            self.assertNotIn("handoffs/T001/3-developer.json)", text, role)
            self.assertIn(f"{omitted} linha(s) omitida(s) por citarem outra tentativa", text, role)
        self.assertIn("### docs/PROGRESS.md", text)
        self.assertIn(f"{old}: handoff de tentativa abandonada; fora do pacote",
                      context.build(root=self.root, commit=plan, task_id="T001", role=DEVELOPER, base=self.base,
                                    stages=stages, rules=[], attempt=2))
        self.write(old, json.dumps({"role": DEVELOPER, "summary": "TENTATIVA-ATUAL"}))
        self.commit("docs: tentativa 2")
        head = self.git("rev-parse", "HEAD")
        text = context.build(root=self.root, commit=head, task_id="T001", role=DEVELOPER, base=self.base,
                             stages=stages, rules=[], attempt=2)
        self.assertIn("TENTATIVA-ATUAL", text)
        authorized = context.build(root=self.root, commit=plan, task_id="T001", role=DEVELOPER, base=self.base,
                                   stages=stages, rules=[], attempt=2, previous_attempts=True)
        self.assertIn("TENTATIVA-VELHA", authorized)
        self.assertIn("refs/flexus/attempts/T001-1: tentativa anterior, consulta autorizada", authorized)

    def test_omitted_lines_keep_the_file_range_and_never_mark_an_equal_file(self):
        """R1 and R2 of the review: the range is the file's, and an unchanged file is not marked."""
        old = "docs/handoffs/T001/3-developer.json"
        self.write(old, json.dumps({"role": DEVELOPER}))
        self.write("product.py", f"# ver {old}\n\ndef total(values):\n    return 0\n")
        self.write("igual.py", f"def soma(v):\n    # ver {old}\n    return 1\n")
        self.write("docs/evidence/T001.md", f"a\nb {old}\nc\nd\n")
        self.commit("docs: tentativa 1")
        self.base = self.git("rev-parse", "HEAD")
        plan = self.plan([{"path": "product.py", "symbols": ["total"], "reason": "soma", "new": False},
                          {"path": "igual.py", "symbols": ["soma"], "reason": "igual", "new": False}])
        text = self.build(REVIEWER, plan, attempt=2)
        self.assertIn("### product.py#total (linhas 3-4)\n", text)
        self.assertIn("### igual.py#soma (linhas 1-3) · 1 linha(s) omitida(s)\n", text)
        self.assertIn("### docs/evidence/T001.md (linhas 1-4) · 1 linha(s) omitida(s)\n", text)
        self.assertNotIn("alterado desde o plano", text)


if __name__ == "__main__":
    unittest.main()
