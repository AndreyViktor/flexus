# Estado e handoff

T013 está concluída e aprovada na [segunda revisão](handoffs/T013/6-reviewer.json). T014 está concluída e aprovada na [revisão](handoffs/T014/4-reviewer.json). T043 está concluída e aprovada na [revisão](handoffs/T043/4-reviewer.json). T015 está concluída e aprovada na [segunda revisão](handoffs/T015/6-reviewer.json). T016 está concluída e aprovada na [terceira revisão](handoffs/T016/12-reviewer.json). T018 está concluída e aprovada na [revisão](handoffs/T018/5-reviewer.json). T019 está concluída e aprovada na [revisão](handoffs/T019/4-reviewer.json). T020 está concluída e aprovada na [revisão](handoffs/T020/5-reviewer.json). T021 está concluída e aprovada na [revisão](handoffs/T021/4-reviewer.json), com aceite manual pendente. T023 está concluída e aprovada na [terceira revisão](handoffs/T023/10-reviewer.json). T008 está concluída e aprovada na [segunda revisão](handoffs/T008/6-reviewer.json), e o que depende de uma pessoa está em T012. Por decisão de uma pessoa em 2026-12-14, a próxima etapa é a linha de base de telemetria (H1), na [ordem de execução](ROADMAP.md#ordem-de-execução) do roadmap. T024 está concluída e aprovada na [segunda revisão](handoffs/T024/6-reviewer.json). T032 está concluída e aprovada na [revisão](handoffs/T032/4-reviewer.json). T026 está concluída e aprovada na [revisão](handoffs/T026/4-reviewer.json). T025 está concluída e aprovada na [segunda revisão](handoffs/T025/6-reviewer.json). T027 está concluída e aprovada na [segunda revisão](handoffs/T027/6-reviewer.json). T030 está concluída e aprovada na [revisão](handoffs/T030/4-reviewer.json). T031 está em andamento. T031 está concluída e aprovada na [terceira revisão](handoffs/T031/8-reviewer.json). T047 está concluída e aprovada na [segunda revisão](handoffs/T047/5-reviewer.json). T033 está concluída e aprovada na [revisão](handoffs/T033/4-reviewer.json). T034 está concluída e aprovada na [terceira revisão](handoffs/T034/10-reviewer.json). T051 está concluída e aprovada na [segunda revisão](handoffs/T051/6-reviewer.json), com a seção em `docs/history/progress/T051.md`. T049 está concluída e aprovada na [segunda revisão](handoffs/T049/7-reviewer.json). T050 está em andamento.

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

**Estado atual.** Plano registrado. RED registrado no [handoff do tester](handoffs/T049/2-tester.json). Implementação do developer em `runner/gates.py` (a decisão ficou nele, e não num módulo novo, para caber na lista fixa de arquivos do runtime), `runner/telemetry.py`, `runner/delivery.py` e `scripts/flexus-worktree.py`, com testes em `tests/runner/test_reuse.py`, prompts e documentação; evidências e limites em [T049](evidence/T049.md). Os casos de ciclo real em `tests/worktrees` (C1, C4, C5 de ponta a ponta) não foram escritos. A [revisão](handoffs/T049/4-reviewer.json) pediu correção: a retomada não reaproveita os gates repetidos antes da sessão (R1), o teste de C2 não isola caminhos de outra tarefa (R2), falta teste da linha `Testes que falharam` no prompt (R3) e a transcrição de C6 contradiz a regra (R4). A correção do developer resolveu R1 a R4 (ver [evidência](evidence/T049.md#correção-dirigida)). A [segunda revisão](handoffs/T049/7-reviewer.json) aprovou a tarefa, com as notas N5 e N6, que não bloqueiam. A seção continua aqui porque o runtime `da3baa4` não deixa o reviewer gravar `docs/history/progress/`. A mudança para `docs/history/progress/T049.md`, sem alterar o texto, cabe à próxima sessão com o runtime promovido.

## T050 · Gates em paralelo

**Objetivo.** A rodada de gates leva o tempo do gate mais longo, não a soma. Os gates de comando aplicáveis rodam ao mesmo tempo, até o limite do catálogo, com resultados, eventos e terminal na ordem do catálogo, e o relatório mede o tempo de gates pela união dos intervalos. Os critérios `C1` a `C6`, as verificações e os arquivos estão no [handoff do planner](handoffs/T050/1-technical_planner.json), e o aceite, na [especificação](specs/fase-k-eficiencia.md#t050).

**Decisões do plano.**

- O catálogo ganha o campo opcional `parallel`, inteiro a partir de 1, no schema `gates-0.1.0`. Sem o campo, o limite é `os.cpu_count()`. `parallel: 1` volta à execução em sequência. `quality-gates/dogfood.json` fica sem o campo, porque o runtime ativo recusaria o catálogo na promoção.
- `execute` decide antes de iniciar o que não roda (não aplicável, `same_as`, reaproveitado) e roda os verificadores no processo principal. Os comandos rodam cada um na própria sessão, com saída num arquivo temporário próprio, mesmo sem `capture`. A árvore é comparada antes de todos e depois de todos. Só então saídas, `report` e terminal seguem a ordem do catálogo. Uma alteração descarta todos os resultados, sem `report`.
- Tempo limite encerra só o grupo do gate. Qualquer exceção no processo principal, inclusive `KeyboardInterrupt`, encerra os grupos de todos os gates em execução. `runner.gates` passa a converter `SIGTERM` em interrupção, como o ciclo já faz.
- O evento `gate` passa à versão 0.5.0 com `started_at` e `finished_at`, `null` quando o gate não rodou. Eventos 0.4.0 e anteriores continuam legíveis. O relatório soma por gate como hoje e acrescenta `gates_elapsed`, a união dos intervalos, que passa a ser descontada do total no lugar da soma. Eventos sem início usam `at - duration_seconds` a `at`.

**Etapas.**

1. RED em `tests/runner/test_gates.py`, `tests/runner/test_events.py` e `tests/runner/test_report.py`.
2. `schemas/gates-0.1.0.schema.json`, `runner/gates.py`, `runner/telemetry.py` e `runner/report.py`.
3. Documentação em `docs/GATES.md` e `docs/DOGFOODING.md`.
4. Evidência com 3 rodadas seguidas de `runner.gates --stage task` com `quality-gates/dogfood.json`. O developer também move a seção de T049 para `docs/history/progress/T049.md` sem alterar o texto, para o gate `progress` local passar.

**Gates.** `diff-check`, `task-evidence`, `runner`, `providers`, `config`, `worktrees` e `dependencies`, mais o `progress` em execução local com o catálogo do desenvolvimento.

**Fora da entrega.** Paralelizar casos dentro de uma suíte, dividir o gate `worktrees` (T052) e o RED, que continua com um gate.

**Estado atual.** Plano registrado. RED do C1 registrado no [handoff do tester](handoffs/T050/3-tester.json), com `test_gates_run_at_the_same_time_up_to_the_parallel_limit` em `tests/runner/test_gates.py`. Implementação do developer pendente, incluindo os RED de C2 a C5 que ele precisar.
