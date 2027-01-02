# ADR 0056 · Roteiro de ciclos e promoções

**Data** 2027-01-02. **Estado** proposto.

## Contexto

Encadear ciclos e promoções exigia um agente ou uma pessoa vigiando o fim de cada ciclo para promover e iniciar o seguinte. O `tick` só continua um ciclo já aberto.

## Decisão

**Uma autorização, uma lista.** O roteiro (`runbook` na CLI) tem passos de ciclo, promoção e espera por uma pessoa. O rascunho e a lista autorizada ficam em `.git/flexus-runbook/current.json` do projeto, só com IDs, commits e valores de listas fechadas. O rascunho nunca é executado. Uma nova autorização mantém os passos já iniciados.

**Um processo por passo.** O executor conclui um passo, grava e troca a si mesmo pela CLI estável (`_runbook`). O passo depois de uma promoção roda na versão nova, e o `tick` usa o mesmo caminho quando o processo morre. O executor não segura o lock do projeto: cada passo usa o comando que já o toma.

**Git decide o fim.** Um ciclo terminou quando cada tarefa está `DONE` no `HEAD` com `refs/flexus/completed/Txxx` ancestral dele. A ref só vale quando descende de `refs/flexus/task-base/Txxx`, o commit inicial da tentativa atual: a aprovação de uma tentativa anterior fica no repositório quando a tarefa é reaberta. O commit em que o ciclo terminou é, entre essas refs, a que contém as demais, e não o `HEAD` lido quando o executor vê o fim: um commit de fora feito nesse intervalo impede a promoção. Uma promoção terminou quando a versão ativa contém o commit do último ciclo. O estado do ciclo só diz por que um passo não terminou.

**Promoção autorizada antes.** A [regra de promoção](../ROADMAP.md#promoções) passa a aceitar a promoção incluída num roteiro. Ela exige as tarefas aprovadas, o `HEAD` no commit em que o último ciclo terminou e a árvore limpa, e roda os mesmos gates de `promote`.

**Parada.** Falha, recusa, pausa, cancelamento, uso excedente pago ou retomada sem autorização param o roteiro no passo. Espera de cota ou de provedor não. Só uma pessoa o reabre.

## Limites

Uma sessão pode gravar no `.git` do projeto e, portanto, no roteiro, como já acontece com o estado da execução. O roteiro não autoriza custo nem captura, e a promoção repete as conferências. Uma espera de cota só continua com o [agendador](../DOGFOODING.md#agendador-do-sistema) instalado.
