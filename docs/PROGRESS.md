# Estado e handoff

T007 está implementada e aguarda a revisão independente, executada pelo runtime `cc5c4ee`. É a primeira tarefa entregue por papéis.

**Entregue.** `run --recoveries N` autoriza sessões extras para falhas corrigíveis. O ciclo para quando a mesma falha se repete ou quando uma permissão é recusada. Métricas por sessão ficam em `.git/flexus-runs`, e a saída bruta só é gravada com `--logs`, com segredos conhecidos mascarados. [Evidências e limites](evidence/T007.md) · [Decisão](adr/0009-recuperacao-e-observabilidade.md) · [Operação](DOGFOODING.md#recuperação-autorizada).

**Pontos para a revisão.**

- Parar em toda recusa, mesmo com resultado válido, segue o workflow ao pé da letra e pode interromper uma entrega em que o agente contornou a recusa por um caminho permitido.
- Quatro arquivos de teste existentes foram alterados. Os motivos estão no handoff do developer.

**Bloqueios.** Nenhum.

**Próximo passo.** Após a revisão, uma pessoa promove o commit ao runtime pelo [guia de operação](DOGFOODING.md#promover-e-reativar). Até lá, o ciclo continua sem recuperação. T008 depende de T007.

Mantenha `scripts/run-codex-tasks.py` e sua suíte idênticos a `v0.1.0`, porque o piloto fixa o hash.
