# ADR 0017 · Pausa, cancelamento e consulta

**Estado:** proposto em T019, pendente de revisão.

O estado da execução pertence ao processo que tem o lock. `pause` e `cancel` deixam um pedido em `flexus-state/request.json`, publicado de uma só vez, e quem tem o lock o aplica: o ciclo ativo ou, com o lock livre, o próprio comando.

- **Momento.** O ciclo confere o pedido antes de abrir cada sessão, inclusive de recuperação, e para pelo mesmo caminho de uma interrupção, com o código 130.
- **Encerramento imediato.** `pause --now` e `cancel` gravam o pedido e enviam `SIGTERM` ao Runner. O estado 0.1.0 ganha o campo opcional `runner`, com PID e identidade de início, e o sinal só é enviado se os dois coincidirem.
- **Ordem.** O pedido é removido depois que o estado está gravado. Se um segundo sinal, uma falha ou uma queda impedir a gravação, o próximo comando com o lock aplica o pedido.
- **Precedência.** `cancel` prevalece sobre `pause`. `finished` prevalece sobre os dois, e uma parada por erro, sobre `pause`.
- **Sessão ativa.** Retomada, pausa imediata e cancelamento conferem todo o grupo de processos da sessão. Um PID com outra identidade indica que o grupo anterior acabou.
- **Consulta.** `status` lê os arquivos sem abrir o lock e com `GIT_OPTIONAL_LOCKS=0`, que impede o Git de regravar o índice.

## Alternativas e consequências

Alterar o estado a partir do comando criaria dois escritores. Usar só um sinal não distinguiria pausa, cancelamento e interrupção, nem permitiria esperar o fim da sessão.

Uma sessão pode escrever em `.git` e criar um pedido. O efeito máximo é parar o ciclo: um pedido nunca autoriza custo, retomada ou aprovação. O [guia](../DOGFOODING.md#pausa-cancelamento-e-consulta) explica a operação, e as [evidências](../evidence/T019.md) registram os limites.
