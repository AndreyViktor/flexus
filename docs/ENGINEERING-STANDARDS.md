# Gates do repositório Flexus

O [catálogo de dogfooding](../quality-gates/dogfood.json) define os comandos do projeto, e o [de metodologia](../quality-gates/methodology.json) define `diff-check` e `task-evidence`. No ciclo de dogfooding, a sessão roda só o teste do RED e os módulos de teste afetados, e o Runner roda os gates completos sobre o commit. Fora do ciclo, rode os dois catálogos com o ambiente virtual do [guia de configuração](CONFIGURATION.md):

```sh
.venv/bin/python -m runner.gates --project-dir . --stage task --base HEAD --catalog quality-gates/dogfood.json
```

A suíte `tests/runner` roda em [grupos](DOGFOODING.md#grupos-do-gate-runner), um gate por grupo. Um arquivo `test*.py` novo ali entra em um grupo de [tests/run_group.py](../tests/run_group.py), e sem isso os gates `runner-*` reprovam.

Em `tests/worktrees`, um arquivo `test*.py` novo, ou uma classe nova em `test_runtime_tick.py`, entra em [um gate do catálogo](DOGFOODING.md#gates-de-testsworktrees), e sem isso o gate `config` reprova.

O gate `code-limits` confere os [limites do código](GATES.md#limites-do-código) que a tarefa mexeu. Instale `requirements-dev.txt` no `.venv`. Antes do commit, o developer mede a própria entrega com o mesmo verificador, informando o commit inicial da tarefa:

```sh
.venv/bin/python -c 'import sys; from pathlib import Path; from runner.gates import code_limits, gates; print(code_limits.check(gates.Context(Path.cwd(), sys.argv[1], frozenset())) or "dentro dos limites")' <commit-inicial>
```

Para ver a complexidade de um arquivo, use `.venv/bin/ruff check --isolated --select C901 <arquivo>`.

Em `tests/worktrees`, um teste espera o evento que prova, nunca um tempo fixo. Use `until`, `ended`, `gone` ou `cli`, de [worktree_case.py](../tests/worktrees/worktree_case.py), cujo limite `HANG_SECONDS` só detecta travamento. Um processo preso de fixture sai quando o teste o solta, e `ORPHAN_SECONDS` só evita órfão. Todo bloco `with Popen` encerra o grupo do processo antes de sair, porque a saída do bloco espera sem limite. `tests/config/test_worktree_waits.py` reprova o tempo fixo que encontrar. A busca é estática e não vê tentativas contadas com `range`.

Nenhum gate de comando lê `docs/TASKS.md`, `docs/PROGRESS.md`, `docs/ROADMAP.md`, `docs/FINDINGS.md`, `docs/specs/` ou `docs/design/` do próprio checkout: o ciclo novo [reaproveita os gates](GATES.md#conferência-inicial) quando só esses documentos mudaram. Um teste que precise de um deles usa uma cópia na fixture.

No gate [`code-limits`](GATES.md#outras-regras), as fronteiras entre os pacotes e os nomes chamados de fora do Flexus ficam em [code-rules.json](../quality-gates/code-rules.json), cada um com o motivo.

Um módulo novo de `runner` vai para a pasta do assunto no [mapa de pastas](ARCHITECTURE.md#pastas-do-runner).

O [guia de gates](GATES.md) descreve etapas, resultados e exceções. Inclua os gates do consumidor, a CLI e seus códigos de saída quando a integração fizer parte do aceite.

Em mudanças na configuração, valide a CLI de inspeção com um checkout consumidor e compare o Runner e a suíte legada com o baseline `v0.1.0`. Use o [workflow](WORKFLOW.md#condução-da-tarefa) para registrar a execução e a [metodologia](../methodology/ENGINEERING-STANDARDS.md) para avaliar a evidência.

## Commits assinados

A pessoa responsável autorizou as sessões a preparar os arquivos da tarefa com `git add` e criar commits locais assinados com `git commit`. Tente os comandos na sandbox. Se houver erro de acesso a `.git/index.lock` ou à assinatura, peça a escalada pelo mecanismo normal de aprovação e repita somente o comando necessário, sem encadear outro comando. Uma falha de acesso da sandbox exige essa solicitação. Uma recusa do mecanismo de aprovação segue a regra de [AGENTS.md](../AGENTS.md): uma única tentativa por um caminho permitido e, sem ele, a sessão abandona a ação, segue com o resto e registra no handoff o que deixou de ser feito. A autorização de assinatura cobre o uso da chave SSH configurada pelo próprio Git. Não leia nem copie a chave e não desative a assinatura. Push e qualquer outra ação continuam sujeitos às regras acima.
