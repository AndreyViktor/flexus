# 0050 · o plano decide a divisão do código

**Estado.** Proposto.

**Contexto.** O planner planejava a menor entrega e o developer escrevia o mínimo de código, enquanto as práticas pediam para separar por assunto. O texto não dizia o que vencia, e acrescentar ao arquivo existente era o caminho mais curto ([especificação](../specs/fase-p-qualidade.md#t129)).

**Decisão.** Menor é a entrega que acrescenta menos comportamento, não a que mexe em menos arquivos. O handoff 0.5.0 registra a divisão.

- **Plano.** Arquivo novo traz `responsibility` e `used_by` no lugar da obrigação de `reason`. `division`, com `split` ou `keep` e motivo, vale para qualquer arquivo. O Runner só a exige pelo tamanho que mede: arquivo `.py` ou `.js` do plano com mais de 400 linhas. Outro assunto é julgamento do planner e da revisão.
- **Revisão.** A categoria `design` cobre divisão não seguida, assunto no lugar errado e módulo que só repassa chamadas. Só bloqueia quando o código contraria o plano sem explicar ou põe um assunto novo em arquivo ou classe acima do limite sem decisão do plano para o arquivo. Quando o plano escolhe `keep` com motivo, o plano vence, e o assunto novo gera no máximo um achado `medium` ([T135](../specs/fase-p-qualidade.md#t135)). A regra fica na instrução.
- **Medição.** `runner/gates/file_sizes.py` informa ao planner e às revisões o tamanho dos arquivos e classes e o crescimento desde antes da primeira das 5 últimas tarefas que mudaram o arquivo, pelo ID no título dos commits.
- **Versões.** Handoffs 0.1.0 a 0.4.0 continuam lidos com a regra deles, e um plano 0.4.0 não precisa de `division`. Uma sessão nova grava 0.5.0.

**Alternativas.** Mudar o schema 0.4.0 mudaria a regra de handoffs já gravados. Recusar pelo Runner a divisão não seguida exigiria julgar o assunto do código.

**Consequências.** Mais arquivos pequenos e um campo a mais no plano. O crescimento não segue renomeação: começa nela. Um rollback para um runtime anterior não lê handoffs 0.5.0, e uma tarefa com eles não é retomada.
