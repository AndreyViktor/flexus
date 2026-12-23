# 0030 · Escalonamento autorizado de agentes por papel

**Estado:** Proposto.

## Contexto

Depois de falhas comprovadas na entrega, insistir no mesmo agente desperdiça as recuperações já autorizadas.

## Decisão

Um perfil declara `escalation` por papel: passos com gatilho `failures` ou `corrections` e alias ou esforço maiores. A sessão que o fluxo já abriria usa o passo ativo de maior índice, com o mesmo harness. Só falhas `delivery` recuperadas contam. A política faz parte de `task.workflow`, gravado no início da tarefa. O estado guarda `task.failures` e `task.escalated`, e o evento `escalation`, na versão 0.9.0, registra agente original, usado, motivo e contagem.

## Consequências

Nenhuma sessão nova nem troca de provider. A política é recusada antes da primeira sessão quando não só aumenta. Eventos 0.1.0 a 0.8.0 continuam legíveis.
