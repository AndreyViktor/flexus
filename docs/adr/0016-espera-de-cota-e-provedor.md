# ADR 0016 · Espera de cota e de provedor

**Estado:** proposto em T018, pendente de revisão.

Uma sessão que falha com a causa `quota` ou `provider` encerra o ciclo em espera. O Runner grava `waiting_quota` ou `waiting_provider`, libera o lock e sai com o código 3. Nenhum processo dorme à espera do horário. As demais causas e a permissão recusada continuam parando com o código 1.

O estado 0.1.0 ganha o campo opcional `wait`, com causa, provedor, horário de retomada e número de esperas seguidas pela mesma causa. Ele é obrigatório nos dois estados de espera. O fluxo decide entre espera e parada em um só ponto, e dessa decisão saem o estado, o código de saída e o resumo.

- **Cota.** O horário é o que o harness informou. Sem ele, `resumes_at` fica `null` e a retomada é permitida a qualquer momento.
- **Provedor.** As esperas são de 5, 10, 20, 40, 60 e 60 minutos. A falha seguinte para o ciclo com `no_progress`.
- **Contagem.** Permanece na retomada e se o Runner cair. Recomeça quando a sessão termina de outro modo ou por outra causa.
- **Antes do horário.** `run --resume` recusa com o tempo restante, sem gravar nada. `--now` é a decisão explícita de tentar antes.

A espera não consome recuperação e não conta como parada que exige uma pessoa. Se ela não puder ser gravada, o ciclo termina em erro, com o código 1. O Runner mantém provedor e modelo: a retomada continua recusando agentes diferentes dos registrados.

De T078 a T085, a cota esgotada também valia para as outras execuções da mesma conta. O [ADR 0040](0040-projetos-sem-interferencia.md) retirou isso: cada execução espera só pela própria recusa.

## Alternativas e consequências

O código 2 já indica pendências do backlog, e reutilizá-lo impediria distinguir os dois casos. Esperar dentro do processo manteria o lock ocupado por horas. Trocar de modelo ou de provedor mudaria custo e qualidade sem autorização.

O estado orienta o horário, mas não autoriza custo. Um estado alterado pode, no máximo, antecipar ou adiar a tentativa. O [guia](../DOGFOODING.md#espera-de-cota-e-de-provedor) explica a operação, e as [evidências](../evidence/T018.md) registram os limites.
