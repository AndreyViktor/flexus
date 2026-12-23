# 0027 · painel local de leitura

**Estado.** Proposto.

**Contexto.** Uma pessoa pediu em 2026-12-23 uma interface para acompanhar o ciclo e comparar custo, tempo e modelos. O [PRD](../PRD.md) excluiu interface gráfica só da primeira entrega. O relatório já calcula os valores, e `status` não mostra as execuções do experimento.

**Decisão.** `panel/` é um servidor local da biblioteca padrão com uma página sem build nem recurso externo. Lê `.git/flexus-runs`, `.git/flexus-experiment/executions.jsonl`, o backlog e `flexus.yaml`, e não grava nada. Consumo, custo e qualidade vêm de `runner.report`. Fica fora do runtime: o ciclo não o importa, e ele não entra na conferência de promoção. Atende só em `127.0.0.1`, aceita só GET e recusa outro `Host`, para que um site não leia os registros por DNS. Um ciclo sem `cycle_end` está ativo quando o processo que lhe deu nome existe e começou antes dele.

**Consequências.** Uma mudança no documento do relatório pode exigir mudança no painel, e o gate `panel` acusa. A qualidade exclui o experimento, que repete as mesmas tarefas e misturaria a primeira revisão. O experimento aparece por execução e condição, sem comparação: T037 decide. Ações, como pausar ou trocar modelo, ficam para T060.
