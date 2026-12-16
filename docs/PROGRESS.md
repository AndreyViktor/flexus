# Estado e handoff

T013 está concluída e aprovada na [segunda revisão](handoffs/T013/6-reviewer.json). T014 está concluída e aprovada na [revisão](handoffs/T014/4-reviewer.json). T043 está concluída e aprovada na [revisão](handoffs/T043/4-reviewer.json). T015 está concluída e aprovada na [segunda revisão](handoffs/T015/6-reviewer.json). T016 está concluída e aprovada na [terceira revisão](handoffs/T016/12-reviewer.json). T018 está concluída e aprovada na [revisão](handoffs/T018/5-reviewer.json). T019 está concluída e aprovada na [revisão](handoffs/T019/4-reviewer.json). T020 está concluída e aprovada na [revisão](handoffs/T020/5-reviewer.json). T021 está concluída e aprovada na [revisão](handoffs/T021/4-reviewer.json), com aceite manual pendente. T023 está concluída e aprovada na [terceira revisão](handoffs/T023/10-reviewer.json). T008 está concluída e aprovada na [segunda revisão](handoffs/T008/6-reviewer.json), e o que depende de uma pessoa está em T012. Por decisão de uma pessoa em 2026-12-14, a próxima etapa é a linha de base de telemetria (H1), na [ordem de execução](ROADMAP.md#ordem-de-execução) do roadmap. T024 está concluída e aprovada na [segunda revisão](handoffs/T024/6-reviewer.json). T032 está concluída e aprovada na [revisão](handoffs/T032/4-reviewer.json). T026 está concluída e aprovada na [revisão](handoffs/T026/4-reviewer.json). T025 está concluída e aprovada na [segunda revisão](handoffs/T025/6-reviewer.json). T027 está concluída e aprovada na [segunda revisão](handoffs/T027/6-reviewer.json). T030 está concluída e aprovada na [revisão](handoffs/T030/4-reviewer.json). T031 está em andamento. T031 está concluída e aprovada na [terceira revisão](handoffs/T031/8-reviewer.json). T047 está concluída e aprovada na [segunda revisão](handoffs/T047/5-reviewer.json). T033 está concluída e aprovada na [revisão](handoffs/T033/4-reviewer.json). T034 está concluída e aprovada na [terceira revisão](handoffs/T034/10-reviewer.json).

## T051 · PROGRESS só com o que está em andamento

**Objetivo.** `docs/PROGRESS.md` guarda o cabeçalho e só as seções de tarefas que não estão `DONE`. As seções concluídas passam para `docs/history/progress/{tarefa}.md`, e cada papel deixa de ler 70 KB de histórico por sessão. Os critérios `C1` a `C4`, as verificações e os arquivos estão no [handoff do planner](handoffs/T051/1-technical_planner.json), e o aceite, na [especificação](specs/fase-k-eficiencia.md#t051).

**Decisões do plano.**

- Verificador `progress` em `runner/gates.py`, ao lado de `task-evidence`, com o caminho do progresso da configuração. Uma seção é cada título `## `, e ela é da tarefa cujo ID aparece no título, como `## Situação de T008`. Falha se alguma dessas tarefas estiver `DONE` no backlog, com ou sem aceite. Sem o arquivo, passa.
- O gate entra no catálogo do Flexus (`quality-gates/dogfood.json`, no formato de objeto), obrigatório só na etapa task, e não na metodologia, para não reprovar consumidores que ainda guardam seções concluídas. O schema dos catálogos passa a aceitar o verificador.
- O reviewer passa a poder gravar `docs/history/progress/{tarefa}.md` da própria tarefa, e só esse arquivo. Os demais papéis não mudam.
- A migração move as 21 seções concluídas para 20 arquivos, com as duas de T008 juntas, sem alterar o texto. Links relativos dentro das seções movidas continuam relativos a `docs/`, como manda a especificação.
- Nenhuma suíte lê o PROGRESS ou o histórico real. O movimento é provado por comando na evidência.

**Etapas.**

1. RED em `tests/runner/test_gates.py` (verificador e catálogo) e `tests/runner/test_delivery.py` (escopo do reviewer e textos das instruções).
2. Verificador, schema, catálogo e escopo do reviewer.
3. Migração das seções, instruções (`AGENTS.md`, `docs/WORKFLOW.md`, `agents/codex-executor.md`, `agents/reviewer.md`), `docs/GATES.md` e evidência.

**Gates.** `diff-check`, `task-evidence`, `runner`, `providers`, `config`, `worktrees` e `dependencies`, mais o `progress` em execução local com o catálogo do desenvolvimento.

**Fora da entrega.** O verificador em consumidores. Reescrever os links internos das seções movidas.

**Estado atual.** Concluída e aprovada na [segunda revisão](handoffs/T051/6-reviewer.json), após a correção dirigida de R1 a R4. Antes de promover, uma pessoa decide como tratar o catálogo, que o runtime `da3baa4` recusa. A seção de T051 fica aqui após o `DONE`, porque o reviewer em `da3baa4` não pode gravar `docs/history/progress/`. O gate `progress` local reprova até uma pessoa, ou o developer da próxima tarefa, movê-la para `docs/history/progress/T051.md` sem alterar o texto.

## T049 · Gates sem repetição

**Objetivo.** Uma árvore já aprovada não roda as mesmas suítes de novo. O Runner reaproveita o `PASS` de um gate de comando quando, desde aquele commit, só mudaram arquivos de acompanhamento da tarefa. O developer roda só o teste do RED e os módulos afetados, e a recuperação por gate reprovado traz os testes que falharam. Os critérios `C1` a `C8`, as verificações e os arquivos estão no [handoff do planner](handoffs/T049/1-technical_planner.json), e o aceite, na [especificação](specs/fase-k-eficiencia.md#t049).

**Decisões do plano.**

- A decisão fica num módulo próprio, `runner/reuse.py`, e `gates.execute` recebe uma função opcional que devolve o commit a reaproveitar para um gate de comando. Só `check_with_gates`, na etapa task, a fornece. Promoção, `runner.gates` e o RED nunca reaproveitam.
- O `PASS` vale se o gate e a `definition` coincidem, o commit existe, o HEAD descende dele, a árvore está limpa e `git diff --name-only --no-renames` até o HEAD só tem `docs/TASKS.md`, `docs/PROGRESS.md`, `docs/history/progress/{tarefa}.md`, `docs/handoffs/{tarefa}/` e `docs/evidence/{tarefa}.md`.
- A `definition` é o hash do gate inteiro, da etapa e do runtime. O evento `gate` passa à versão 0.4.0 com `definition` e `reused_from`, e os eventos 0.3.0 continuam legíveis e nunca são reaproveitados.
- Fonte dos `PASS`: os eventos em memória do ciclo e, na retomada, os arquivos `*.events.ndjson` de `.git/flexus-runs` com `task_start` da mesma tarefa e tentativa.
- A recuperação ganha a linha `Testes que falharam`, com até 20 identificadores tirados das linhas `FAIL:` e `ERROR:` do unittest, só nome e classe, mascarados.

**Etapas.**

1. RED em `tests/runner/test_gates.py`, `tests/runner/test_recovery.py`, `tests/runner/test_delivery.py` e `tests/worktrees/test_worktree_runtime.py`.
2. `runner/reuse.py`, `runner/gates.py`, `runner/telemetry.py`, `runner/delivery.py` e `scripts/flexus-worktree.py`.
3. Prompts e documentação: `agents/developer.md`, `agents/codex-executor.md`, `docs/ENGINEERING-STANDARDS.md`, `docs/GATES.md` e `docs/DOGFOODING.md`.
4. Evidência com a transcrição da sessão do developer e os limites. O developer também move a seção de T051 para `docs/history/progress/T051.md` sem alterar o texto, para o gate `progress` local passar.

**Gates.** `diff-check`, `task-evidence`, `runner`, `providers`, `config`, `worktrees` e `dependencies`, mais o `progress` em execução local com o catálogo do desenvolvimento.

**Fora da entrega.** Escolher gates pelos caminhos alterados no código de produto. Gates em paralelo (T050).

**Estado atual.** Plano registrado. RED registrado em `test_tracking_only_changes_reuse_the_last_pass` (gate `runner`, `TypeError` por parâmetro `reuse` ainda inexistente em `gates.execute`), no [handoff do tester](handoffs/T049/2-tester.json). Próximo passo: developer.
