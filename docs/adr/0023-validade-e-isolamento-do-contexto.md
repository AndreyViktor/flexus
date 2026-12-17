# 0023 · validade e isolamento do contexto

**Estado.** Proposto.

**Contexto.** O [pacote por papel](0022-pacote-de-contexto-por-papel.md) precisa ser reaproveitável dentro da tarefa sem entregar conteúdo antigo nem trechos de tentativas abandonadas, conforme a [especificação de T036](../specs/fase-i-contexto.md#t036).

**Decisão.** `runner/validity.py` define a versão do pacote (`VERSION`, `0.2.0`) e a identidade de cada item e regra: projeto (raiz resolvida), commit, sha256 do conteúdo entregue, revisão do runtime e versão do pacote. `DEPENDS` fixa o que invalida cada tipo: item do projeto depende de projeto, sha256 e pacote; item do Runner (diff), também do commit; regra do runtime, de runtime e sha256; regra local, de projeto e sha256. Não há cache: todo prompt relê o HEAD, e reaproveitar é comparar identidades. Item citado no plano que mudou desde o commit da etapa do planner entra na versão atual com `alterado desde o plano em {commit}, sha256 anterior {hash}` ou `ausente no plano em {commit}`. Tentativa abandonada é definida pelo Git: handoffs da tarefa presentes no commit inicial da tentativa e iguais no HEAD ficam fora, e as linhas que os citam ou citam `refs/flexus/attempts/{tarefa}-{n}` de outra tentativa são omitidas com aviso da contagem. `run --context-builder --previous-attempts` grava `cycle.previous_attempts`, desliga o filtro, lista as refs anteriores e marca `comparable: false` no `task_start` 0.6.0.

**Consequências.** Sem `--context-builder`, prompt e estado não mudam. Um runtime anterior recusa estado com `previous_attempts` e eventos 0.6.0. O filtro é por linha: um handoff gravado em uma única linha que cite a tentativa anterior some inteiro do pacote. O agente ainda pode consultar refs por conta própria.
