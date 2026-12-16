# Estado e handoff

T013 está concluída e aprovada na [segunda revisão](handoffs/T013/6-reviewer.json). T014 está concluída e aprovada na [revisão](handoffs/T014/4-reviewer.json). T043 está concluída e aprovada na [revisão](handoffs/T043/4-reviewer.json). T015 está concluída e aprovada na [segunda revisão](handoffs/T015/6-reviewer.json). T016 está concluída e aprovada na [terceira revisão](handoffs/T016/12-reviewer.json). T018 está concluída e aprovada na [revisão](handoffs/T018/5-reviewer.json). T019 está concluída e aprovada na [revisão](handoffs/T019/4-reviewer.json). T020 está concluída e aprovada na [revisão](handoffs/T020/5-reviewer.json). T021 está concluída e aprovada na [revisão](handoffs/T021/4-reviewer.json), com aceite manual pendente. T023 está concluída e aprovada na [terceira revisão](handoffs/T023/10-reviewer.json). T008 está concluída e aprovada na [segunda revisão](handoffs/T008/6-reviewer.json), e o que depende de uma pessoa está em T012. Por decisão de uma pessoa em 2026-12-14, a próxima etapa é a linha de base de telemetria (H1), na [ordem de execução](ROADMAP.md#ordem-de-execução) do roadmap. T024 está concluída e aprovada na [segunda revisão](handoffs/T024/6-reviewer.json). T032 está concluída e aprovada na [revisão](handoffs/T032/4-reviewer.json). T026 está concluída e aprovada na [revisão](handoffs/T026/4-reviewer.json). T025 está concluída e aprovada na [segunda revisão](handoffs/T025/6-reviewer.json). T027 está concluída e aprovada na [segunda revisão](handoffs/T027/6-reviewer.json). T030 está concluída e aprovada na [revisão](handoffs/T030/4-reviewer.json). T031 está em andamento. T031 está concluída e aprovada na [terceira revisão](handoffs/T031/8-reviewer.json). T047 está concluída e aprovada na [segunda revisão](handoffs/T047/5-reviewer.json). T033 está concluída e aprovada na [revisão](handoffs/T033/4-reviewer.json). T034 está concluída e aprovada na [terceira revisão](handoffs/T034/10-reviewer.json). T051 está concluída e aprovada na [segunda revisão](handoffs/T051/6-reviewer.json), com a seção em `docs/history/progress/T051.md`.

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

**Estado atual.** Plano registrado. RED registrado no [handoff do tester](handoffs/T049/2-tester.json). Implementação do developer em `runner/gates.py` (a decisão ficou nele, e não num módulo novo, para caber na lista fixa de arquivos do runtime), `runner/telemetry.py`, `runner/delivery.py` e `scripts/flexus-worktree.py`, com testes em `tests/runner/test_reuse.py`, prompts e documentação; evidências e limites em [T049](evidence/T049.md). Os casos de ciclo real em `tests/worktrees` (C1, C4, C5 de ponta a ponta) não foram escritos. A [revisão](handoffs/T049/4-reviewer.json) pediu correção: a retomada não reaproveita os gates repetidos antes da sessão (R1), o teste de C2 não isola caminhos de outra tarefa (R2), falta teste da linha `Testes que falharam` no prompt (R3) e a transcrição de C6 contradiz a regra (R4). Próximo passo: correção do developer.
