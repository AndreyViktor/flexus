# Flexus — instruções do repositório

Comece pelo estado do Git, pela linha e pelas dependências da tarefa em [TASKS.md](docs/TASKS.md), pelo [handoff](docs/PROGRESS.md) e pelo código relacionado. O handoff guarda só as tarefas em andamento. As seções de tarefas concluídas ficam em `docs/history/progress/{tarefa}.md`, que não é lido por padrão, só para investigar uma tarefa anterior. Use a versão das regras operacionais indicada pelo runtime em sessões de dogfooding. Backlog, handoff e código vêm do checkout de desenvolvimento.

| Assunto | Fonte |
| --- | --- |
| Ciclo da tarefa, plano, evidências, Git e bloqueios | [Workflow](docs/WORKFLOW.md) |
| Práticas de engenharia e TDD | [Metodologia](methodology/ENGINEERING-STANDARDS.md) |
| Gates aplicáveis ao Flexus e comandos automatizados | [Padrões locais](docs/ENGINEERING-STANDARDS.md) e [catálogo](quality-gates/dogfood.json) |
| Responsabilidade do executor e de cada papel | [Executor](agents/codex-executor.md) e [entrega por papéis](docs/WORKFLOW.md#entrega-por-papéis) |

Abra as especificações e decisões pertinentes conforme o aceite. Consulte [ADRs](docs/DECISIONS.md), [histórico](docs/history/EXTRACTION.md) e [evidências](docs/evidence/) quando precisar justificar uma decisão, investigar uma regressão ou reproduzir um resultado. Mantenha históricos integrais e segredos fora do contexto, dos logs, das evidências e do Git.

Exija autorização para custos, captura, uso de credenciais, transmissão de dados privados, permissões adicionais, instalação privilegiada, push e deploy. Use o mecanismo normal de aprovação, respeite suas recusas e preserve a configuração aprovada de sandbox, permissões e locks.

A pessoa responsável autorizou explicitamente `git add` e commits locais assinados para as tarefas em execução. Se a sandbox impedir acesso a `.git/index.lock` ou à assinatura, solicite a escalada pelo mecanismo normal e repita o comando necessário. Uma falha de acesso exige essa solicitação. Depois de uma recusa automática, vale uma única tentativa por um caminho permitido: dentro da sandbox, ou na forma que a própria checagem indica. Nunca repita a ação recusada, dividida ou por outra ferramenta. Se a ação recusada envolver push, credencial, custo, rede ou escrita fora do projeto, ou se uma regra do projeto ou um hook recusar, abandone-a sem tentar outro caminho, siga com o resto da tarefa e registre no handoff o que deixou de ser feito. Pare quando uma pessoa recusar ou quando a tarefa não puder ser concluída sem a ação. Esta autorização foi ampliada pela pessoa após a promoção do runtime atual e vale também para as sessões desse runtime.
