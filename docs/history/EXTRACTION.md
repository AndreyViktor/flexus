# Inventário e proveniência

## Entradas da decisão

Os anexos fornecidos pelo usuário são a referência da visão e da sequência. O checkout fixado é a referência do comportamento observado. Exemplos de YAML, nomes de modelo, papéis, comandos e gates futuros são contratos a implementar conforme cada fase.

| Documento recebido | Referência usada | SHA-256 |
| --- | --- | --- |
| FLEXUS-PRD.md | PRD inicial v0.1. Traz visão, RF01–RF09 e ordem de entrega. | `9b44d6a83a81fa96ad8439ebcf4cbadfdbfeccb40792aa592267c50c07c1dbc5` |
| FLEXUS-IMPLEMENTACAO-v0.6.md | Mandato de extração local e fases A–F. | `1d003c038474f23aeb3d1e534ce4c34dc6cb03a91c83e1f799e773280d06219a` |
| flexus-arquitetura-v5.html | Arquitetura v0.5 e diagramas. Indica ZapBoy após o piloto. | `1611af0cabc9885ebfa0d15b744ed3c1009a4ce0da2bad6e2ff24cc2ad3b80d2` |

Checkout de origem `AndreyViktor/shade-assistant`, branch `main`, commit `3162d77e4807a8379bb8f82b28f575fc5ba1ba1c`, árvore limpa na inspeção. T044 (`72ccff5`) acrescentou seleção explícita. T101 (`49e0114`) acrescentou espera humana, divisão e continuidade segura. ADR 0003 registrou a flag de aprovação após detectar proteção de Git pela sandbox. No checkout não foi localizada licença geral. O aviso Lucide se aplica aos respectivos ícones. O npm do produto é privado. A extração autorizada é local. Uma eventual redistribuição depende de esclarecer as permissões para o código extraído.

## Destino de cada parte

| Origem | Reuso e acoplamento | Destino |
| --- | --- | --- |
| scripts/run-codex-tasks.py | Parser Markdown, ordem e dependências, estados, Git, limites de ciclo e verificações pós-sessão são portáveis entre consumidores com o contrato atual. Caminhos e prompt fixos e subprocesso Codex ainda são acoplamentos legados. | Cópia byte a byte em [scripts](../../scripts/run-codex-tasks.py). A raiz já é parametrizada. Caminhos, ferramentas e adaptadores evoluem na fase B. |
| tests/runner/test_task_runner.py | 26 testes com Git real isolado e mocks de subprocesso Codex. Cobrem caminho feliz, limites, seleção, aprovação, alterações humanas, recusas, commits, espera e divisão. | [Suíte original](../../tests/runner/test_task_runner.py), preservada byte a byte como prova de regressão. |
| WORKFLOW, PROMPT-CODEX, AGENTS e ADR 0003 | Sessão nova, planejamento prévio, leitura seletiva, evidência durável, commit local, handoff e segurança de aprovação. Política de branch e regras de fase continuam locais. | [Workflow](../WORKFLOW.md), [papel legado](../../agents/legacy-codex.md) e [AGENTS](../../AGENTS.md). |
| ENGINEERING-STANDARDS | Simplicidade, fronteiras, validação de contratos, testes determinísticos e critério de conclusão são portáveis. Lint, tipos e testes por stack serão candidatos a perfil quando comprovados em mais de um contexto. | [Metodologia compartilhada](../../methodology/ENGINEERING-STANDARDS.md). Produto mantém padrões específicos. |
| package.json e CI | Scripts de qualidade agregados e dependências travadas inspiram o desenho. `npm run verify` agrega lint, formatação, tipos, Vitest, testes Python e build do consumidor. | Comandos e CI atuais permanecem no Meeting Copilot. O executor de gates somente passa a invocar comandos configurados na fase C. |
| PRD, arquitetura, decisões, backlog e progresso do Meeting Copilot | STT Apple local, áudio, permissões, consentimento, demo offline e Electron/Swift/IPC/JSONL são requisitos do produto. Smokes, Swift, hardware, custos e distribuição têm critérios locais. | Dependências, documentos, código e evidências reais permanecem no consumidor. |

## Revisão do comportamento e riscos conhecidos

- Dry-run lê backlog e verifica bloqueios antes de listar ou simular uma sequência. Ignora CLI, Git limpo e gates. No backlog real, T038 bloqueia a seleção automática e explícita.
- O parser reconhece linhas por regex com IDs TNNN e cinco estados. Backlog duplicado é rejeitado na seleção explícita. Seleção automática usa a ordem das linhas e depende dos estados DONE. O limite de 35 é de tarefas na CLI.
- O caminho de execução verifica a disponibilidade de Git/Codex e a flag de revisão, relê o backlog e verifica Git a cada volta. Processo novo, stdin com prompt e cwd do projeto são verificáveis. O fluxo não inspeciona conteúdo de testes, execução de gates ou semântica de aceite. Validação de commit verifica avanço de HEAD, substring do ID em algum título no intervalo e árvore limpa, com o agente responsável pelo staging e commit.
- Espera humana exige ação na linha e evidência registrada pelo agente. A divisão exige novo ID TODO dependente da origem e redirecionamento conservador de dependentes. O marcador é sintático e a revisão da justificativa continua necessária. Bloqueio técnico e recusa interrompem.
- O CLI executa sequencialmente e usa a árvore limpa como barreira, sem exclusão mútua entre invocações, recuperação automática, controle autônomo de gates ou múltiplos papéis. Preservar o contrato na fase A. Revisar robustez quando mudanças de estado e recuperação forem implementadas.
