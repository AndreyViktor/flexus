# ADR 0009 · Recuperação autorizada e observabilidade

**Data** 2026-12-11. **Estado** aceito. O item "Recusa sempre para" foi substituído pelo [ADR 0055](0055-recusa-como-aviso.md).

## Contexto

Qualquer recusa do Runner parava o ciclo, mesmo quando outra sessão do mesmo papel corrigiria a entrega. Repetir sem critério gasta sessões pagas e pode esconder um teste enfraquecido ou insistir contra uma permissão recusada. O terminal também misturava mensagens de agentes e saída de gates, sem proteção de segredos nem totais por papel.

## Decisão

**Autorização explícita.** `--recoveries N` define as sessões extras por tarefa, de 0 a 3. O padrão 0 mantinha o comportamento anterior, porque cada sessão tem custo.

**Atualização de 2026-12-29 (T111).** Por decisão da pessoa responsável, o padrão passou a 2, para o ciclo não parar quando o próprio agente pode corrigir a entrega. `recoveries` em `flexus.yaml` ajusta o número, inclusive 0, e a opção prevalece. As demais regras deste ADR não mudam.

**Lista fechada do que é corrigível.** Só falhas de conteúdo da entrega voltam ao papel de origem. Erros de ambiente, escopo, estado e permissão param. O parecer da revisão não é repetido, para que o Runner não procure uma aprovação até obtê-la.

**Progresso pela falha.** O ciclo para quando uma falha já vista na etapa do papel reaparece, inclusive em alternância. A identidade é o motivo mais a saída normalizada do gate. Usar só o nome do gate confundiria progresso parcial com repetição.

**Base fixa para testes.** Os testes existentes alterados são comparados com o commit em que o papel começou. Uma sessão recusada não consegue deixar um teste mais fraco fora da declaração da seguinte.

**Recusa sempre para.** A sessão com permissão recusada encerra o ciclo mesmo com resultado válido. O Runner não sabe se o agente contornou a recusa por um caminho aceitável, então uma pessoa avalia.

**Números por padrão, texto a pedido.** As métricas têm campos fixos e nenhum texto livre. Mensagens e saídas brutas exigem `--logs`. Os arquivos ficam no diretório Git comum, fora das árvores de trabalho, para não sujar o desenvolvimento nem o runtime. O mascaramento envolve todo o terminal do ciclo em um único ponto. A sessão de recuperação recebe o motivo, sem a saída do gate.

## Alternativas e consequências

Parar somente quando a sessão com recusa falhasse reduziria interrupções, mas enfraqueceria a regra de respeitar recusas. Enviar a saída do gate no prompt pouparia uma execução e levaria texto não controlado a outro contexto.

Uma saída com variação não prevista na normalização parece progresso, e o limite de sessões contém o custo. O mascaramento reconhece variáveis sensíveis e formatos conhecidos, não qualquer dado privado. As sessões escrevem em `.git` para fazer commit e poderiam alterar os registros, que servem para medir e não como prova de aceite.
