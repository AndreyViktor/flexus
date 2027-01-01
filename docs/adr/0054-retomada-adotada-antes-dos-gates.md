# ADR 0054 · Retomada adotada antes dos gates

**Estado:** proposto em T136, pendente de revisão.

## Contexto

A retomada repetia o RED ou os gates antes de gravar o estado e os eventos ([ADR 0014](0014-retomada-por-etapa.md)). Durante essa rodada, de cerca de 20 minutos, `status` e o painel mostravam a parada anterior. Ela também só aproveitava o `PASS` do próprio commit ou o da mesma tentativa, mesmo quando só documentos tinham mudado.

## Decisão

**Adoção antes da evidência.** Quando há um papel a reabrir, o Runner faz as conferências, grava o estado como `running`, abre os eventos e só então repete o RED ou os gates. Recusa é o que as conferências negam antes disso, e não grava nada. Um gate ou RED reprovado depois é uma parada, com causa própria, como depois de uma sessão. Sem papel a reabrir (`BLOCKED` à espera de uma pessoa ou tarefa encerrada), a adoção continua depois dos gates.

**Reaproveitamento na retomada do Flexus.** Antes da primeira sessão do processo, e sem resultado no próprio HEAD, vale o último resultado de qualquer tarefa, ciclo ou promoção, que precisa ser `PASS`. Desde ele só podem ter mudado os documentos de planejamento e os registros da própria tarefa. Um `PASS` de commit fora da história do HEAD é ignorado, para uma execução em outra branch não esconder o desta. `FAIL` e `BLOCKED` contam de qualquer branch. Consumidores, experimentos e qualquer rodada depois de uma sessão mantêm as regras anteriores.

## Alternativas e consequências

Gravar só os eventos deixaria o estado em espera com o ciclo rodando, e `status`, painel, `pause` e `cancel` precisariam deduzir o contrário. A regra ampla num consumidor aproveitaria resultados de gates que podem ler `docs/specs/` ou `docs/design/`.

Na [retomada agendada](0018-retomada-agendada.md), a unidade é gasta na adoção. Um gate reprovado antes da sessão deixa a execução parada até uma pessoa retomar, em vez de o `tick` repetir os gates. Uma falha passageira de madrugada também para a execução, e o aviso `stop` informa. Uma execução parada só é retomada pelo runtime que a gravou, então o comportamento vale para ciclos iniciados depois da promoção.
