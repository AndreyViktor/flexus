# Estado e handoff

T013 está concluída e aprovada na [segunda revisão](handoffs/T013/6-reviewer.json). T014 está concluída e aprovada na [revisão](handoffs/T014/4-reviewer.json). T043 está concluída e aprovada na [revisão](handoffs/T043/4-reviewer.json). T015 está concluída e aprovada na [segunda revisão](handoffs/T015/6-reviewer.json). T016 está concluída e aprovada na [terceira revisão](handoffs/T016/12-reviewer.json). T018 está concluída e aprovada na [revisão](handoffs/T018/5-reviewer.json). T019 está concluída e aprovada na [revisão](handoffs/T019/4-reviewer.json). T020 está concluída e aprovada na [revisão](handoffs/T020/5-reviewer.json). T021 está concluída e aprovada na [revisão](handoffs/T021/4-reviewer.json), com aceite manual pendente. T023 está concluída e aprovada na [terceira revisão](handoffs/T023/10-reviewer.json). T008 está concluída e aprovada na [segunda revisão](handoffs/T008/6-reviewer.json), e o que depende de uma pessoa está em T012. Por decisão de uma pessoa em 2026-12-14, a próxima etapa é a linha de base de telemetria (H1), na [ordem de execução](ROADMAP.md#ordem-de-execução) do roadmap. T024 está concluída e aprovada na [segunda revisão](handoffs/T024/6-reviewer.json). T032 está concluída e aprovada na [revisão](handoffs/T032/4-reviewer.json). T026 está concluída e aprovada na [revisão](handoffs/T026/4-reviewer.json). T025 está concluída e aprovada na [segunda revisão](handoffs/T025/6-reviewer.json). T027 está concluída e aprovada na [segunda revisão](handoffs/T027/6-reviewer.json). T030 está concluída e aprovada na [revisão](handoffs/T030/4-reviewer.json). T031 está em andamento. T031 está concluída e aprovada na [terceira revisão](handoffs/T031/8-reviewer.json). T047 está concluída e aprovada na [segunda revisão](handoffs/T047/5-reviewer.json). T033 está concluída e aprovada na [revisão](handoffs/T033/4-reviewer.json). T034 está concluída e aprovada na [terceira revisão](handoffs/T034/10-reviewer.json). T051 está concluída e aprovada na [segunda revisão](handoffs/T051/6-reviewer.json), com a seção em `docs/history/progress/T051.md`. T049 está concluída e aprovada na [segunda revisão](handoffs/T049/7-reviewer.json), com a seção em `docs/history/progress/T049.md`. T050 está concluída e aprovada na [revisão](handoffs/T050/5-reviewer.json), com a seção em `docs/history/progress/T050.md`.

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

**Estado atual.** Plano registrado, com exceção ao RED. Implementação do developer: `runner/delivery.py` dividido em `outcomes`, `session`, `roles`, `handoffs`, `refs`, `prompt` e `resumption`; `test_delivery.py` em `delivery_case.py` e cinco módulos de teste; `test_worktree_runtime.py` em `worktree_case.py` e nove módulos `test_runtime_*`; gate `worktrees` trocado por nove `worktrees-*`. Seção de T050 movida para `docs/history/progress/T050.md`. Rodada de gates de 9 min 27 s para 7 min 58 s, agora limitada pelo gate `runner`. Evidências e limites em [T052](evidence/T052.md). Aguarda a revisão.
