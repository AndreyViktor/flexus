# Fase I · Engenharia de contexto

**Resultado.** Cada papel recebe, de forma determinística, o que precisa para começar, e o efeito sobre o custo total é medido. Valem as [regras comuns](README.md#regras-comuns).

## Ponto de partida

O prompt do Runner não é o problema. Medição de 2026-12-12 nas 14 sessões por papel de T007 e T008 registradas no Claude Code, por contagem de caracteres. Uma das sessões do developer ainda estava em andamento:

| Papel | Sessões | Prompt do Runner | Saída de ferramentas |
| --- | --- | --- | --- |
| Planner | 4 | 13 a 15 mil | 167 a 389 mil |
| Tester | 4 | 13 a 15 mil | 54 a 207 mil |
| Developer | 4 | 14 a 15 mil | 147 a 405 mil |
| Reviewer | 2 | 14 a 16 mil | 294 a 299 mil |

- O contexto novo, gravado no cache, respondeu por 48% do custo medido até T008. Leituras repetidas do cache somaram 95% da entrada e 21% do custo.
- Cada sessão começa com cerca de 32 mil tokens antes de abrir o projeto, a maior parte do próprio harness.
- `docs/WORKFLOW.md` vai inteiro a todos os papéis. São 8,4 KB, cerca de US$ 0,02 por sessão Opus na tarifa inferida. Dividi-lo por papel economiza pouco e arrisca omitir uma regra, então não há tarefa para isso.
- O Runner já informa RED confirmado, commit com gates aprovados e testes existentes alterados. Não informa arquivos alterados por papel nem mudança no critério da própria tarefa.
- O handoff e o `PROGRESS.md` da terceira tentativa de T008 citam o código abandonado da segunda. Isso influencia uma comparação entre modelos.

## Contratos da fase

- **Medir antes e depois.** Um pacote inicial menor só é ganho se o custo total por tarefa aceita cair sem piorar a primeira revisão.
- **Fato e conclusão.** O que o Runner verificou aparece separado do que um papel concluiu.
- **Revisão independente.** O reviewer parte do requisito original e de evidência verificável. Conclusões anteriores são alegações a conferir.
- **Regras sempre presentes.** AGENTS, metodologia, autorizações e papel não competem por espaço com o restante do pacote.
- **Leitura livre.** O pacote é um ponto de partida. O agente continua podendo consultar o repositório.
- **Sem LLM na seleção.** Só uma medição desfavorável da seleção determinística justifica discutir isso.

## Decisões em aberto

| Decisão | Recomendação | Decide |
| --- | --- | --- |
| Conteúdo ou referência no pacote | Incluir trechos curtos e citados pelo plano. O restante vai como caminho, símbolo e intervalo. | T035 |
| Ativar o pacote por padrão | Somente com amostra mínima e custo menor por tarefa aceita. | T037 |
| Reuso entre tarefas | Não implementar sem medir repetição real entre tarefas relacionadas. | T037 |

## Conclusão da fase

1. Há uma linha de base por papel, gerada antes de ativar o pacote.
2. Mudança em arquivo, critério ou runtime nunca entrega conteúdo antigo em silêncio.
3. O reviewer recebe o requisito original mesmo que a entrega o altere.
4. A decisão sobre o padrão está registrada com dados reais ou com a amostra que falta.

## T032

**Medição do que ocupa o contexto.** Saber o que cada papel lê antes de otimizar.

| Aceite | Verificação |
| --- | --- |
| O registro da sessão traz o volume de saída por classe: leitura de arquivo, busca, Git, teste ou gate, edição e outros. | Eventos simulados dos dois harnesses, com classificação conferida. Comando não reconhecido fica em outros. |
| Leituras repetidas do mesmo arquivo rastreado são contadas na sessão e entre papéis da tarefa. | Mesmo arquivo lido por dois papéis, com e sem mudança de conteúdo. |
| Somente caminhos rastreados pelo Git aparecem. Conteúdo, comando completo e caminho externo ficam fora. | Arquivo ignorado, caminho absoluto externo e segredo fictício. |
| O relatório de T031 ou a própria evidência apresenta a linha de base por papel, com o número de sessões. | Registros disponíveis na data da entrega. |

- **Restrições.** A extração de ferramentas pertence ao adaptador. A maior parte das leituras passa por Bash, então a classificação de comandos é aproximada e precisa dizer isso.
- **Documentação.** Métricas no guia de operação.
- **Fora do escopo.** Mudar o prompt.

## T033

**Handoffs com conhecimento reutilizável.** Passar adiante o que o papel seguinte teria de redescobrir.

| Aceite | Verificação |
| --- | --- |
| O planner informa arquivos com símbolos e motivo, padrões existentes, restrições, dependências, decisões, estratégia de teste, casos de borda, invariantes e o que está fora do escopo. | O Runner recusa caminho inexistente que não esteja marcado como novo. Exemplos das instruções passam no validador. |
| O tester informa locais dos testes, fixtures, critérios cobertos e limitações, além do RED atual. | Critério inexistente no plano é recusado. |
| O developer informa decisões, desvios do plano, componentes afetados e testes acrescentados. | Arquivo alterado fora do plano sem desvio declarado é informado à revisão como fato. |
| Campos têm limite de tamanho, e o handoff referencia arquivos em vez de copiar código ou histórico. | Limite excedido é falha corrigível. |
| Handoffs anteriores continuam legíveis pelo coletor. | Versões 0.1.0 e a de T027. |

- **Restrições.** Partir da versão criada em [T027](fase-h-telemetria.md#t027). O plano de T008 já ocupa 13 KB, então os campos substituem texto livre.
- **Documentação.** Instruções dos papéis e workflow.
- **Fora do escopo.** Selecionar o que entra no prompt.

## T034

**Fatos do Runner e requisito original.** Separar o que foi verificado do que foi alegado.

| Aceite | Verificação |
| --- | --- |
| O prompt tem um bloco de fatos com commit inicial e atual, arquivos alterados por papel, resumo do diff, RED, gates com resultado e duração, testes alterados e arquivos fora do plano. | Comparação com o Git após cada etapa. |
| Conclusões de papéis anteriores aparecem em bloco próprio, identificadas como alegações. | Conferência do prompt de cada papel. |
| O reviewer recebe a linha do backlog e a seção da especificação do commit inicial da tarefa. Se mudaram, recebe também a diferença. | Developer que enfraquece o critério na linha e na especificação. |
| Saída de gate e texto livre de erro continuam fora do prompt, exceto o motivo mascarado já previsto. | Marcador fictício na saída do gate. |

- **Restrições.** Cobre o limite registrado em [T006](../evidence/T006.md): o Runner não detecta mudança no critério da própria linha.
- **Documentação.** Workflow e papel do executor.
- **Fora do escopo.** Julgar o mérito da mudança, que cabe à revisão.

## T035

**Context Builder por papel.** Montar o pacote inicial de forma determinística.

| Aceite | Verificação |
| --- | --- |
| A mesma entrada gera o mesmo pacote, com manifesto de origem, caminho, commit, hash, tamanho e motivo de cada item. | Duas execuções comparadas byte a byte. |
| O pacote segue o papel. Planner: requisito, especificação, ADRs citados e handoff do projeto. Tester: plano, testes e fixtures citados. Developer: plano, RED e arquivos citados. Reviewer: requisito original, fatos, diff e evidência. | Conteúdo esperado por papel em um projeto de teste. |
| Regras obrigatórias estão sempre presentes e não são cortadas pelo limite. | Pacote acima do limite em cada papel. |
| Item acima do limite vira referência, com aviso no pacote. Nada é truncado em silêncio. | Arquivo grande, símbolo inexistente e limite exato. |
| Arquivo ignorado, `.env` e caminho fora do projeto nunca entram. O mascaramento atual é aplicado. | Plano que cita cada um deles. |
| O recurso começa desligado, e sem ele o prompt permanece igual. | Comparação do prompt atual. |

- **Restrições.** Um módulo em `runner/`, chamado por `make_prompt`. Lê o commit, não a árvore. Não executa comando do consumidor, rede nem modelo. Símbolos são localizados por texto, sem parser por linguagem.
- **Documentação.** ADR do pacote e guia de configuração.
- **Fora do escopo.** Busca semântica, índice e reuso entre tarefas.

## T036

**Validade e isolamento do contexto.** Reaproveitar dentro da tarefa sem entregar conteúdo antigo.

| Aceite | Verificação |
| --- | --- |
| Cada item é identificado por projeto, commit, hash do conteúdo, versão do runtime e versão do pacote. | Mudança isolada em cada parte invalida somente o que depende dela. |
| Item citado no plano que mudou desde então aparece atualizado, com a indicação da mudança. | Developer corrige um arquivo citado e a revisão recebe a versão atual. |
| Na retomada, o pacote é refeito para o commit atual. | Interrupção seguida de commit de configuração. |
| Tentativas abandonadas não aparecem no pacote: refs, handoffs da tentativa anterior e trechos que os citem por caminho. | Segunda tentativa com ref e handoffs da primeira. |
| Uma pessoa pode autorizar a consulta a uma tentativa anterior. O registro marca a tarefa como não comparável. | Opção usada e relatório conferido. |

- **Restrições.** O histórico continua no Git para análise. O Runner não impede o agente de consultar refs, apenas não as oferece.
- **Documentação.** Guia de operação.
- **Fora do escopo.** Cache entre tarefas.

## T037

**Avaliação do contexto.** Decidir com dados do backlog se o pacote vira padrão.

| Aceite | Verificação |
| --- | --- |
| O relatório compara tarefas com e sem o pacote: contexto novo, chamadas, custo total por tarefa aceita, aprovação na primeira revisão e achados de origem `context`. | Saída do coletor, com a lista de tarefas e exclusões. |
| O critério de ativação e a amostra mínima são definidos antes de ler o resultado. | Commit do critério anterior ao do resultado. |
| Com amostra insuficiente, o recurso continua desligado, e a evidência informa quantas tarefas faltam. | Evidência. |
| A repetição de itens entre tarefas relacionadas é medida. O reuso entre tarefas só é proposto se ela justificar. | Contagem por hash nos manifestos. |

- **Restrições.** Somente execuções reais do backlog. Nenhuma tarefa é repetida só para medir sem autorização.
- **Documentação.** ADR quando houver decisão.
- **Fora do escopo.** Implementar reuso entre tarefas.
