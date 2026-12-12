# Estado e handoff

T007 está concluída e aprovada pela revisão independente, executada pelo runtime `cc5c4ee`. É a primeira tarefa entregue por papéis.

**Entregue.** `run --recoveries N` autoriza sessões extras para falhas corrigíveis. O ciclo para quando a mesma falha se repete ou quando uma permissão é recusada. Métricas por sessão ficam em `.git/flexus-runs`, e a saída bruta só é gravada com `--logs`, com segredos conhecidos mascarados. [Evidências e limites](evidence/T007.md) · [Decisão](adr/0009-recuperacao-e-observabilidade.md) · [Operação](DOGFOODING.md#recuperação-autorizada).

**Pontos em aberto, sem impedir o aceite.**

- Parar em toda recusa, mesmo com resultado válido, segue o workflow ao pé da letra e pode interromper uma entrega em que o agente contornou a recusa por um caminho permitido. Avalie a frequência no piloto.
- A comparação de falhas ignora durações. Duas asserções que só diferem em um valor como `3 s` contam como a mesma falha e param o ciclo.
- O mascaramento por formato não reconhece nomes como `aws_secret_access_key` ou `DB_PASSPHRASE` quando o valor não está no ambiente do Runner. Revise o arquivo de `--logs` antes de compartilhar.
- O total de paradas que exigem uma pessoa não conta `DONE + ACEITE_PENDENTE`, que aparece nas pendências do ciclo.

**Bloqueios.** Nenhum.

**Próximo passo.** Uma pessoa promove o commit ao runtime pelo [guia de operação](DOGFOODING.md#promover-e-reativar). Até lá, o ciclo continua sem recuperação. T008 está liberada.

Mantenha `scripts/run-codex-tasks.py` e sua suíte idênticos a `v0.1.0`, porque o piloto fixa o hash.
