# Estado e handoff

T013 está concluída e aprovada na [segunda revisão](handoffs/T013/6-reviewer.json). T014 está concluída e aprovada na [revisão](handoffs/T014/4-reviewer.json). T043 está concluída e aprovada na [revisão](handoffs/T043/4-reviewer.json). T015 está concluída e aprovada na [segunda revisão](handoffs/T015/6-reviewer.json). T016 está concluída e aprovada na [terceira revisão](handoffs/T016/12-reviewer.json). T018 está concluída e aprovada na [revisão](handoffs/T018/5-reviewer.json). T019 está concluída e aprovada na [revisão](handoffs/T019/4-reviewer.json). T020 está concluída e aprovada na [revisão](handoffs/T020/5-reviewer.json). T021 está concluída e aprovada na [revisão](handoffs/T021/4-reviewer.json), com aceite manual pendente. T023 está concluída e aprovada na [terceira revisão](handoffs/T023/10-reviewer.json). T008 está concluída e aprovada na [segunda revisão](handoffs/T008/6-reviewer.json), e o que depende de uma pessoa está em T012. Por decisão de uma pessoa em 2026-12-14, a próxima etapa é a linha de base de telemetria (H1), na [ordem de execução](ROADMAP.md#ordem-de-execução) do roadmap. T024 está concluída e aprovada na [segunda revisão](handoffs/T024/6-reviewer.json). T032 está concluída e aprovada na [revisão](handoffs/T032/4-reviewer.json). T026 está concluída e aprovada na [revisão](handoffs/T026/4-reviewer.json). T025 está concluída e aprovada na [segunda revisão](handoffs/T025/6-reviewer.json). T027 está concluída e aprovada na [segunda revisão](handoffs/T027/6-reviewer.json). T030 está concluída e aprovada na [revisão](handoffs/T030/4-reviewer.json). T031 está em andamento. T031 está concluída e aprovada na [terceira revisão](handoffs/T031/8-reviewer.json). T047 está concluída e aprovada na [segunda revisão](handoffs/T047/5-reviewer.json). T033 está concluída e aprovada na [revisão](handoffs/T033/4-reviewer.json). T034 está concluída e aprovada na [terceira revisão](handoffs/T034/10-reviewer.json). T051 está concluída e aprovada na [segunda revisão](handoffs/T051/6-reviewer.json), com a seção em `docs/history/progress/T051.md`. T049 está concluída e aprovada na [segunda revisão](handoffs/T049/7-reviewer.json), com a seção em `docs/history/progress/T049.md`. T050 está concluída e aprovada na [revisão](handoffs/T050/5-reviewer.json), com a seção em `docs/history/progress/T050.md`. T052 está concluída e aprovada na [revisão](handoffs/T052/4-reviewer.json). T035 está em andamento.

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

**Estado atual.** Plano registrado, com exceção ao RED. Implementação do developer: `runner/delivery.py` dividido em `outcomes`, `session`, `roles`, `handoffs`, `refs`, `prompt` e `resumption`; `test_delivery.py` em `delivery_case.py` e cinco módulos de teste; `test_worktree_runtime.py` em `worktree_case.py` e nove módulos `test_runtime_*`; gate `worktrees` trocado por nove `worktrees-*`. Seção de T050 movida para `docs/history/progress/T050.md`. Rodada de gates de 9 min 27 s para 7 min 58 s, agora limitada pelo gate `runner`. Evidências e limites em [T052](evidence/T052.md). Aprovada na [revisão](handoffs/T052/4-reviewer.json), com as notas N1 e N2. A seção vai para `docs/history/progress/T052.md` na próxima sessão, porque o reviewer só grava backlog, PROGRESS e o handoff.

## T035 · Context Builder por papel

**Objetivo.** Montar, com o recurso ligado, um pacote inicial determinístico por papel, com manifesto e limite de tamanho, sem cortar as regras obrigatórias. Desligado, o prompt fica igual. Os critérios `C1` a `C6`, as verificações e os arquivos estão no [handoff do planner](handoffs/T035/1-technical_planner.json), e o aceite, na [especificação](specs/fase-i-contexto.md#t035).

**Decisões do plano.**

- Módulo novo `runner/context.py`, chamado por `pinned_prompt` em `scripts/flexus-worktree.py` só quando o ciclo foi aberto com `run --context-builder`. A opção fica em `cycle.context_builder` do estado, vale na retomada e é recusada junto com `--resume`, como `--purpose`. Não entra em `flexus.yaml`, que uma sessão pode alterar.
- As regras continuam no prompt como hoje. O pacote vem depois delas e o manifesto as lista como obrigatórias, fora do limite. O limite vale só para os itens do papel, em bytes UTF-8 do conteúdo incluído.
- O pacote lê o commit do HEAD com `git`, a partir de `task.base` e das etapas aceitas em `task.roles` do estado. Trechos curtos por símbolo, localizado por texto, ou o arquivo inteiro. O que não cabe vira referência com caminho, símbolo e intervalo, com aviso.
- Caminho absoluto, fora do projeto, `.env`, ignorado pelo Git, link simbólico ou ausente no commit nunca é lido e aparece como aviso. Todo texto incluído passa por `telemetry.mask`.
- O requisito original e os fatos do reviewer continuam nos blocos de T034, sem duplicar.

**Etapas.**

1. Extrair de `Flow._requirement` para `runner/prompt.py` a busca da linha da tarefa e das seções ligadas, sem mudar o comportamento.
2. Criar `runner/context.py` com o pacote por papel, o manifesto, o limite e as recusas de caminho.
3. Ligar o pacote em `pinned_prompt` pela opção `--context-builder`, gravada no estado. Incluir `runner/context.py` em `EXECUTION` e em `RUNTIME_CODE`.
4. ADR 0022, índice de decisões e seção no guia de configuração.
5. Evidência e mover a seção de T052 para `docs/history/progress/T052.md` sem alterar o texto, para o gate `progress` passar.

**Gates.** `diff-check`, `task-evidence`, `runner`, `providers`, `config`, os `worktrees-*`, `dependencies` e `progress`. RED esperado no gate `runner`, por `tests/runner/test_context.py`.

**Fora da entrega.** Validade, invalidação e tentativas abandonadas (T036), comando do experimento e registro da condição (T048), persistência dos manifestos, campo em `flexus.yaml`, busca semântica, índice e reuso entre tarefas.

**Estado atual.** Plano registrado.
