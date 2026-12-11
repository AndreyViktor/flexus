# Flexus — instruções do repositório

Comece pelo estado do Git, pela linha e pelas dependências da tarefa em [TASKS.md](docs/TASKS.md), pelo [handoff](docs/PROGRESS.md) e pelo código relacionado. Use a versão das regras operacionais indicada pelo runtime em sessões de dogfooding. Backlog, handoff e código vêm do checkout de desenvolvimento.

| Assunto | Fonte |
| --- | --- |
| Ciclo da tarefa, plano, evidências, Git e bloqueios | [Workflow](docs/WORKFLOW.md) |
| Práticas de engenharia e TDD | [Metodologia](methodology/ENGINEERING-STANDARDS.md) |
| Gates aplicáveis ao Flexus e comandos automatizados | [Padrões locais](docs/ENGINEERING-STANDARDS.md) e [catálogo](quality-gates/dogfood.json) |
| Responsabilidade do executor e de cada papel | [Executor](agents/codex-executor.md) e [entrega por papéis](docs/WORKFLOW.md#entrega-por-papéis) |

Abra as especificações e decisões pertinentes conforme o aceite. Consulte [ADRs](docs/DECISIONS.md), [histórico](docs/history/EXTRACTION.md) e [evidências](docs/evidence/) quando precisar justificar uma decisão, investigar uma regressão ou reproduzir um resultado. Mantenha históricos integrais e segredos fora do contexto, dos logs, das evidências e do Git.

Exija autorização para custos, captura, uso de credenciais, transmissão de dados privados, permissões adicionais, instalação privilegiada, push e deploy. Use o mecanismo normal de aprovação, respeite suas recusas e preserve a configuração aprovada de sandbox, permissões e locks.
