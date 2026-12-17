# Estado e handoff

T013 está concluída e aprovada na [segunda revisão](handoffs/T013/6-reviewer.json). T014 está concluída e aprovada na [revisão](handoffs/T014/4-reviewer.json). T043 está concluída e aprovada na [revisão](handoffs/T043/4-reviewer.json). T015 está concluída e aprovada na [segunda revisão](handoffs/T015/6-reviewer.json). T016 está concluída e aprovada na [terceira revisão](handoffs/T016/12-reviewer.json). T018 está concluída e aprovada na [revisão](handoffs/T018/5-reviewer.json). T019 está concluída e aprovada na [revisão](handoffs/T019/4-reviewer.json). T020 está concluída e aprovada na [revisão](handoffs/T020/5-reviewer.json). T021 está concluída e aprovada na [revisão](handoffs/T021/4-reviewer.json), com aceite manual pendente. T023 está concluída e aprovada na [terceira revisão](handoffs/T023/10-reviewer.json). T008 está concluída e aprovada na [segunda revisão](handoffs/T008/6-reviewer.json), e o que depende de uma pessoa está em T012. Por decisão de uma pessoa em 2026-12-14, a próxima etapa é a linha de base de telemetria (H1), na [ordem de execução](ROADMAP.md#ordem-de-execução) do roadmap. T024 está concluída e aprovada na [segunda revisão](handoffs/T024/6-reviewer.json). T032 está concluída e aprovada na [revisão](handoffs/T032/4-reviewer.json). T026 está concluída e aprovada na [revisão](handoffs/T026/4-reviewer.json). T025 está concluída e aprovada na [segunda revisão](handoffs/T025/6-reviewer.json). T027 está concluída e aprovada na [segunda revisão](handoffs/T027/6-reviewer.json). T030 está concluída e aprovada na [revisão](handoffs/T030/4-reviewer.json). T031 está em andamento. T031 está concluída e aprovada na [terceira revisão](handoffs/T031/8-reviewer.json). T047 está concluída e aprovada na [segunda revisão](handoffs/T047/5-reviewer.json). T033 está concluída e aprovada na [revisão](handoffs/T033/4-reviewer.json). T034 está concluída e aprovada na [terceira revisão](handoffs/T034/10-reviewer.json). T051 está concluída e aprovada na [segunda revisão](handoffs/T051/6-reviewer.json), com a seção em `docs/history/progress/T051.md`. T049 está concluída e aprovada na [segunda revisão](handoffs/T049/7-reviewer.json), com a seção em `docs/history/progress/T049.md`. T050 está concluída e aprovada na [revisão](handoffs/T050/5-reviewer.json).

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

**Estado atual.** Plano registrado. RED do C1 registrado no [handoff do tester](handoffs/T050/3-tester.json), com `test_gates_run_at_the_same_time_up_to_the_parallel_limit` em `tests/runner/test_gates.py`. Implementação do developer em `runner/gates.py`, `runner/telemetry.py`, `runner/report.py` e no schema do catálogo, com testes de C1 a C5 em `tests/runner/test_gates.py`, `test_events.py` e `test_report.py`, e documentação em `docs/GATES.md` e `docs/DOGFOODING.md`; evidências e limites em [T050](evidence/T050.md). Aprovada na [revisão](handoffs/T050/5-reviewer.json), com as notas N1 a N3. A seção vai para `docs/history/progress/T050.md` na próxima sessão com o runtime promovido, porque o reviewer só grava backlog, PROGRESS e o handoff.

## T052 · Arquivos grandes divididos por responsabilidade

**Objetivo.** Dividir `runner/delivery.py`, `tests/runner/test_delivery.py` e `tests/worktrees/test_worktree_runtime.py` por responsabilidade, sem mudar comportamento, e dividir o gate `worktrees` para que os módulos rodem em paralelo pela T050. Os critérios `C1` a `C7`, as verificações e os arquivos estão no [handoff do planner](handoffs/T052/1-technical_planner.json), e o aceite, na [especificação](specs/fase-k-eficiencia.md#t052).

**Decisões do plano.**

- Exceção ao RED: é um movimento de código e testes, sem comportamento novo que um teste pudesse cobrar. O movimento é comprovado pela comparação dos IDs e da AST de cada teste, pelas suítes inteiras e pela duração dos gates.
- `runner/delivery.py` continua um arquivo, com `Delivery`, `Flow` e a reexportação dos nomes que outros módulos importam dele. O runtime ativo exige esse caminho na promoção. As funções livres vão para módulos novos em `runner/`, sem ciclo de importação, e cada um entra em `EXECUTION` de `scripts/flexus-worktree.py` e em `RUNTIME_CODE` do teste de runtime.
- `Flow` continua lendo `HANDOFF_VERSION` no espaço de nomes de `runner.delivery`, porque `test_resume.py` usa `patch.object(delivery, "HANDOFF_VERSION", ...)`.
- As fixtures compartilhadas vão para módulos sem o prefixo `test`, fora da descoberta do `unittest`. Os testes que importam de `test_delivery` passam a importar delas, só nas importações.
- O gate `worktrees` vira um gate por módulo, `worktrees-<assunto>`, com `discover -s tests/worktrees -p <módulo>`. Na promoção após T052, `revised` ainda roda o `worktrees` antigo junto com os novos.

**Etapas.**

1. Medir a rodada de `runner.gates --stage task` com `quality-gates/dogfood.json` antes de mudar.
2. Dividir `runner/delivery.py` e atualizar `EXECUTION` e `RUNTIME_CODE`.
3. Dividir `tests/runner/test_delivery.py` e `tests/worktrees/test_worktree_runtime.py`, com as fixtures compartilhadas.
4. Dividir o gate `worktrees` no catálogo e medir de novo.
5. Evidência com o mapa de módulos, a comparação de IDs e AST, as suítes e as durações. Mover a seção de T050 para `docs/history/progress/T050.md` sem alterar o texto, para o gate `progress` local passar.

**Gates.** `diff-check`, `task-evidence`, `runner`, `providers`, `config`, `worktrees` e `dependencies`, mais o `progress` e os novos `worktrees-*` em execução local com o catálogo do desenvolvimento.

**Fora da entrega.** `tests/runner/test_resume.py`, `tests/providers/test_adapters.py` e `scripts/flexus-worktree.py` além da lista `EXECUTION`, a divisão da classe `Flow` e do gate `runner`.

**Estado atual.** Plano registrado, com exceção ao RED.
