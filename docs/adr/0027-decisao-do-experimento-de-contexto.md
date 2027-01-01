# 0027 · decisão do experimento de contexto

**Estado.** Aceito.

**Contexto.** O experimento do [ADR 0020](0020-protocolo-do-experimento-de-contexto.md), com as tarefas do [ADR 0026](0026-tarefas-do-experimento-de-contexto.md), rodou em 2026-12-22 e 2026-12-23. `python -m runner.experiment_report` aplica o critério sem ajuste e mede a repetição dos pacotes B por sha256. Os números estão na [evidência de T037](../evidence/T037.md).

## Decisão

- **O pacote de contexto vira padrão.** B foi aprovada: redução observada de 21,9 %, acima de 15 % e da variação de 13,2 %, e nenhum limite de qualidade violado (B teve 5 aprovações na primeira revisão contra 1, 1 rodada de correção contra 6, 3 revisões adicionais aprovadas contra 1 e 3 achados contra 8). A mudança do padrão no runtime fica para uma tarefa nova aberta por uma pessoa, com promoção.
- **O reuso entre tarefas não merece proposta.** Nos pares relacionados (T044, T045 e T046), nenhum item incluído se repetiu, e a fração ficou em 0 %, abaixo do limite de 20 % fixado no plano.
- **Amostra.** 20 posições preenchidas, nenhuma faltando. Uma exclusão: T046 B repetição 1, `waiting_quota`, substituída pela repetição 2. Nenhuma diferença de configuração registrada.
- **Mediana.** Definição usual: com número par de valores, a média dos dois centrais. T046 sai da mediana, sem execução aceita nas duas condições (uma só tarefa, então B não é reprovada por isso), e T045 entra com −∞, sem B aceita. A redução é a média de T017 (35,2 %) e T044 (8,7 %).

## Diferenças inevitáveis

As do ADR 0020: docs e schemas dos commits iniciais anteriores ao runtime, iguais nas duas condições, e a variação do provedor. Nenhuma mudança de preço foi registrada.

## Paradas observadas

Oito posições pararam sem aceite, todas falhas da entrega sem recuperação, nas duas condições:

- T046, quatro posições: gate `worktrees-consumer` reprovado porque o módulo novo ficou fora das listas de arquivos do runtime (T057).
- T045 B, duas posições, e T017 A 2: RED não confirmado, com a falha do gate diferente da causa declarada.
- T053 A 2: `summary` do reviewer fora do contrato, com a tarefa já `DONE`.

## Consequências

O critério favorece B também pela qualidade, mas a redução depende de duas tarefas, e T045 B parou duas vezes antes do developer. A tarefa que ligar o pacote por padrão deve acompanhar essas causas, e T057 elimina a de T046.

## Nota da T124

O padrão mudou na T124 e vale depois da promoção: um ciclo novo usa o pacote, salvo `context_builder: false` em `flexus.yaml` ou `run --no-context-builder`. As causas de parada acima são acompanhadas pelo [relatório da linha de base](../DOGFOODING.md#relatório-da-linha-de-base) e pelos eventos `interruption`, `recovery` e `red` em `.git/flexus-runs`, separados pelo `context_builder` do `task_start`. A contagem feita na tarefa está na [evidência](../evidence/T124.md#causas-de-parada-do-adr-0027).
