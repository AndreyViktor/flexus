# Especificações das fases G a P

Cada fase tem um arquivo. Cada tarefa tem uma seção com o próprio ID, por exemplo `#t013`.

| Fase | Marco | Especificação |
| --- | --- | --- |
| G | 1 · Resiliência operacional | [fase-g-resiliencia.md](fase-g-resiliencia.md) |
| H | 2 · Linha de base de telemetria (H1) e 4 · Observabilidade avançada (H2) | [fase-h-telemetria.md](fase-h-telemetria.md) |
| I | 3 · Engenharia de contexto | [fase-i-contexto.md](fase-i-contexto.md) |
| J | 5 · Perfis de workflow | [fase-j-perfis.md](fase-j-perfis.md) |
| K | Eficiência do ciclo | [fase-k-eficiencia.md](fase-k-eficiencia.md) |
| L | Painel local | [fase-l-painel.md](fase-l-painel.md) |
| M | Execução simultânea | [fase-m-simultaneidade.md](fase-m-simultaneidade.md) |
| N | Isolamento, instalação única e portabilidade | [fase-n-instalacao.md](fase-n-instalacao.md) |
| O | Roteiros e decisões pelo painel | [fase-o-roteiros.md](fase-o-roteiros.md) |
| P | Qualidade do código e das entregas | [fase-p-qualidade.md](fase-p-qualidade.md) |

## Onde fica cada informação

| Informação | Fonte |
| --- | --- |
| Requisito do produto | [PRD](../PRD.md) |
| Ordem das fases, promoções e conclusão de cada marco | [Roadmap](../ROADMAP.md) |
| Estado, dependências e resultado esperado da tarefa | [Backlog](../TASKS.md) |
| Aceite completo, verificação, restrições e exclusões da tarefa | Especificação da fase |
| Decisão tomada | [ADR](../DECISIONS.md) |
| Comportamento já entregue | Guias em `docs/` e código |

## Regras comuns

1. **Aceite.** A tabela de aceite da especificação faz parte do critério da linha no backlog. O planner pode acrescentar verificações. Retirar ou enfraquecer um critério depende de uma pessoa, e a revisão compara com o commit inicial da tarefa.
2. **Tamanho.** Cada tarefa precisa caber em uma entrega do developer. Se o plano mostrar o contrário, o planner propõe a divisão no handoff e registra a espera humana. T008 reuniu dez critérios, e a primeira entrega foi parcial, com oito achados.
3. **Extensão.** Amplie `runner/`, `providers/`, `scripts/flexus-worktree.py` e os schemas existentes. Não crie outro controlador, lock ou sistema de registros.
4. **Arquivo novo do runtime.** Todo módulo, schema ou dado que o ciclo carrega entra em `EXECUTION`, no controlador, e na fixture de `tests/worktrees/`. Um candidato sem o arquivo precisa ser recusado na promoção.
5. **Promoção.** Uma entrega só vale para o ciclo depois de promovida por uma pessoa. Um campo novo em `flexus.yaml` ou no catálogo de gates só pode ser usado depois disso. O [roadmap](../ROADMAP.md#promoções) indica quando promover.
6. **Compatibilidade.** Sem opção nova, o comportamento atual continua. As suítes existentes passam sem mudança de asserção, salvo quando o aceite muda o comportamento. `scripts/run-codex-tasks.py` e sua suíte continuam idênticos a `v0.1.0`.
7. **Execução simulada.** Use Git e processos reais com harness simulado, como em `tests/runner/` e `tests/worktrees/`. Modelo real, rede, instalação no sistema e envio de dados dependem de autorização.
8. **Dados.** Estado, eventos e métricas guardam identificadores, números, horários em UTC, hashes, caminhos rastreados e valores de listas fechadas. Texto de agente, saída de comando e segredo ficam fora. Valor não medido é `null`, nunca zero.
9. **Limites de segurança.** Nenhuma opção contorna permissão, sandbox, gate obrigatório, revisão independente ou aceite humano.
10. **Decisões.** Cada fase lista as decisões em aberto, com a recomendação e a tarefa que decide. O ADR é escrito por essa tarefa.
11. **Nomes.** Comandos, opções e campos citados são propostas para manter as tarefas coerentes. O planner pode mudá-los se atualizar as especificações dependentes.
