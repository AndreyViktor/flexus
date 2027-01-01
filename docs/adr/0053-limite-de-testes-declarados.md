# 0053 · até 200 testes alterados por handoff

**Estado.** Proposto.

**Contexto.** O Runner exige um item em `test_changes` por teste existente alterado, e o handoff 0.5.0 aceita 30. T134 mudou o caminho dos imports em 84 testes, e a entrega foi recusada pelo formato. Dividir a tarefa não resolve, porque uma só pasta muda 45 testes ([especificação](../specs/fase-n-instalacao.md#t138)).

**Decisão.** Criar `schemas/handoff-0.6.0.schema.json` ao lado da 0.5.0, sem alterá-la, como no [ADR 0021](0021-conhecimento-reutilizavel-no-handoff.md). A única diferença de regra é o limite de `test_changes` de developer e tester, que passa de 30 para 200.

- **Conferência.** Continua exata: cada teste alterado tem um item com motivo, e um item sem mudança é recusado. As outras listas continuam com 30.
- **Revisão.** O parecer sobre testes já não tinha limite na 0.5.0 e continua sem, porque soma os testes de todas as etapas.
- **Versões.** Handoffs 0.1.0 a 0.5.0 continuam lidos com a regra deles. Uma sessão nova grava 0.6.0.

**Alternativas.** Mudar o schema 0.5.0 mudaria a regra de handoffs já gravados. Um item por grupo de testes esconderia da revisão um teste enfraquecido no meio do grupo.

**Consequências.** O prompt da revisão cresce com uma linha por teste alterado em cada etapa. Um rollback para um runtime anterior não lê handoffs 0.6.0, e uma tarefa com eles não é retomada.
