# ADR 0055 · Permissão recusada vira aviso para a revisão

**Data** 2027-01-01. **Estado** proposto. Substitui o [ADR 0045](0045-recusa-resolvida.md) e, em parte, os ADRs [0009](0009-recuperacao-e-observabilidade.md) e [0012](0012-causa-das-interrupcoes.md).

## Contexto

Com o ADR 0045, o ciclo ainda parava quando a recusa não era automática, a ação não era local ou não podia ser lida, ou havia suspeita de repetição. T120 e T132 pararam assim com a entrega completa: o comando era complexo demais para classificar, e a ação era a limpeza de temporários. O harness já tinha barrado a ação, e a pessoa só confirmava que o trabalho podia seguir.

Uma parada depois do commit do papel também custava uma sessão inteira na retomada, só para escrever de novo um handoff válido.

## Decisão

**Aviso, não parada.** Nenhuma recusa para o ciclo, seja qual for a ação ou quem recusou. O papel abandona a ação, segue com o resto e registra o que deixou de fazer. Uma entrega incompleta segue a regra de qualquer entrega incompleta, com a recusa como motivo provável fora do texto que identifica a falha repetida. `permission` passa a ser só o uso pago sem autorização.

**A revisão julga.** Ela recebe todas as recusas dos papéis da entrega, com ID, motivo e suspeita de repetição. Recusa aceita não gera achado. Ação refeita por outro meio é achado `high` de `security`, no limite normal de correções.

**Efeito sem volta.** Push ou envio de dados não se desfaz, então um achado devolveria a tarefa à toa. O parecer usa o campo opcional `irreversible`, `[{refusal, effect}]`, do handoff 0.6.0, com qualquer veredicto. O evento `review` leva o ID e a ação dos itens que nenhum parecer aceito da tarefa citou. O aviso usa o evento `human` com motivo `irreversible`, para valer nas configurações que já existem, e fica no painel e no relatório até o comando `seen`.

**Entrega já em commit.** Na retomada, o handoff que a última sessão de planner, tester ou developer deixou em commit passa pelas mesmas regras e pelo RED ou pelos gates. Se passar, a etapa é aceita sem sessão.

Nenhuma permissão muda: sandbox, modo de permissão e regras de push continuam iguais, e o Runner nunca executa a ação recusada.

## Alternativas

- **Ampliar a lista do que segue.** Cada formato novo de comando voltaria a parar o ciclo.
- **Parar só nas ações sensíveis.** A ação foi barrada do mesmo jeito. O destaque no painel e no relatório informa sem custar a noite.
- **Evento de notificação próprio.** Ficaria desligado em toda política existente.
- **Botão no painel para marcar como visto.** O painel só lê esses registros, e o botão abriria uma escrita nova.

## Consequências

- A revisão é a única trava depois da recusa. Um contorno que não deixa rastro na entrega, no Git ou no registro não é percebido.
- A classificação do comando e a suspeita de repetição continuam aproximadas, e por isso só informam.
- Se o processo cair entre gravar o aceite da revisão e gravar o evento, o aviso se perde. A janela já existia para o evento `review`.
- Revisões abrem sessão de novo na retomada, porque nenhum gate confere um parecer.
