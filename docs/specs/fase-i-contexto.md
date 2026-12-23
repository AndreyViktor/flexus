# Fase I · Engenharia de contexto

**Resultado.** Cada papel recebe, de forma determinística, o que precisa para começar, e o ganho é comprovado por um experimento controlado, com as mesmas tarefas executadas com e sem o Context Builder. Valem as [regras comuns](README.md#regras-comuns).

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
- A medição do que ocupa o contexto, [T032](fase-h-telemetria.md#t032), foi antecipada para H1, porque faz parte da linha de base.

## Contratos da fase

- **Ganho com qualidade.** Um pacote inicial menor só é ganho se o custo total por tarefa aceita cair sem a qualidade ficar abaixo do mínimo. Reduzir tokens não basta.
- **Linha de base não é prova.** A [linha de base de H1](fase-h-telemetria.md#h1--linha-de-base) e as execuções da fase I validam a telemetria e descrevem o comportamento atual. A prova de ganho vem só do experimento definido em [T047](#t047) e executado com [T048](#t048).
- **Fato e conclusão.** O que o Runner verificou aparece separado do que um papel concluiu.
- **Revisão independente.** O reviewer parte do requisito original e de evidência verificável. Conclusões anteriores são alegações a conferir.
- **Regras sempre presentes.** AGENTS, metodologia, autorizações e papel não competem por espaço com o restante do pacote.
- **Leitura livre.** O pacote é um ponto de partida. O agente continua podendo consultar o repositório.
- **Sem LLM na seleção.** Só uma medição desfavorável da seleção determinística justifica discutir isso.

## Decisões em aberto

| Decisão | Recomendação | Decide |
| --- | --- | --- |
| Conteúdo ou referência no pacote | Incluir trechos curtos e citados pelo plano. O restante vai como caminho, símbolo e intervalo. | T035 |
| Desenho da amostra | Pelo menos cinco tarefas aceitas, de tamanhos diferentes, com duas execuções por condição na ordem A, B, B, A. | T047 |
| Qualidade sem viés da condição | Uma revisão adicional de cada execução, com o Context Builder desligado e sem saber a condição. | T047 |
| Efeito de T033 e T034 | Fica fora do experimento, porque essas mudanças valem nas duas condições. Comparar com o runtime anterior a T033 mudaria o runtime e exigiria registrar essa diferença. | T047 |
| Ativar o pacote por padrão | Somente com amostra mínima e custo menor por tarefa aceita. | T037 |
| Reuso entre tarefas | Não implementar sem medir repetição real entre tarefas relacionadas. | T037 |

## Conclusão da fase

1. O protocolo de T047 está registrado antes da primeira execução da condição B.
2. Mudança em arquivo, critério ou runtime nunca entrega conteúdo antigo em silêncio.
3. O reviewer recebe o requisito original mesmo que a entrega o altere.
4. A decisão sobre o padrão está registrada com os dados do experimento ou com a amostra que falta.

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

**Avaliação do contexto.** Decidir com os dados do experimento se o pacote vira padrão.

| Aceite | Verificação |
| --- | --- |
| O relatório compara as condições A e B só com as execuções do experimento, pareadas por tarefa: custo total por tarefa aceita, tokens por categoria, contexto inicial e maior contexto, chamadas, leituras repetidas, duração, aprovação na primeira revisão, rodadas de correção, reinícios, achados de origem `context` e resultado da revisão adicional. | Saída do coletor, com a lista de execuções, exclusões e diferenças registradas. |
| A linha de base aparece só como referência descritiva e não entra na decisão. | Relatório com registros da linha de base e do experimento. |
| A decisão aplica o critério do ADR de T047, em commit anterior à primeira execução da condição B. Custo menor com qualidade abaixo do mínimo é reprovação. | Ordem dos commits e dos registros. Caso com custo menor e qualidade pior. |
| Com amostra insuficiente, o recurso continua desligado, e a evidência informa quantas execuções faltam. | Evidência. |
| A repetição de itens entre tarefas relacionadas é medida. O reuso entre tarefas só é proposto se ela justificar. | Contagem por hash nos manifestos. |

- **Restrições.** O experimento depende da autorização de custo de uma pessoa. Sem ela, o recurso continua desligado. As tarefas são as do [ADR 0026](../adr/0026-tarefas-do-experimento-de-contexto.md), que substitui a tabela de tarefas do ADR de T047 e mantém o resto do protocolo.
- **Execuções.** Uma pessoa autorizou o custo e o experimento rodou de 2026-12-22 a 2026-12-23, no runtime `796a518`: as 20 posições do protocolo e uma execução de T046 B excluída por cota (`waiting_quota`) e repetida na mesma posição. O registro está em `.git/flexus-experiment/executions.jsonl`. Oito execuções pararam em `stopped` com causa `delivery`, sem recuperação. Elas contam como não aceitas e não se repetem, conforme o ADR de T047, por decisão de uma pessoa registrada em `.git/flexus-experiment/decisions.json`, com o motivo de cada uma. Cinco foram decididas uma a uma. As três restantes seguiram a regra fixada pela pessoa em 2026-12-22: gate reprovado após o developer, RED não confirmado ou handoff fora do contrato contam como não aceitos (`"rule": "automatic"`).
- **Causas observadas das paradas.** As quatro execuções de T046 reprovaram em `worktrees-consumer`, porque o módulo novo ficou fora das listas de arquivos do runtime ([T057](fase-k-eficiencia.md#t057)). As três de RED não confirmado (T017 A e as duas de T045 B) declararam em `red.cause` um trecho com o caminho absoluto encurtado (`...` ou sem o prefixo), que não aparece literalmente na saída exigida por `confirm_failure`. A parada da T053 A teve `summary` do reviewer fora do contrato. Essas causas aparecem nas duas condições e entram na análise, sem mudar o critério.
- **Documentação.** ADR com a decisão.
- **Fora do escopo.** Implementar reuso entre tarefas.

## T047

**Protocolo do experimento de contexto.** Fixar como o ganho será julgado antes da primeira execução da condição B.

| Aceite | Verificação |
| --- | --- |
| Um ADR define a comparação: as mesmas tarefas nas condições A, com o Context Builder desligado, e B, com ele ligado, no mesmo runtime. A linha de base e as execuções da fase I não entram na amostra. | Revisão. |
| O ADR fixa as métricas, todas presentes no relatório de [T031](fase-h-telemetria.md#t031): custo total por tarefa aceita, tokens por categoria, contexto inicial e maior contexto, chamadas, leituras repetidas, duração, aprovação na primeira revisão, rodadas de correção e reinícios. | Cada métrica conferida no relatório. |
| O ADR fixa o critério de sucesso: a redução mínima do custo por tarefa aceita, que precisa superar a variação entre execuções repetidas da mesma tarefa e condição. Fixa também a qualidade mínima: aprovação na primeira revisão, rodadas de correção, reinícios e revisão adicional sem piora além do limite. Redução de tokens sem a qualidade mínima não é ganho. | Revisão. |
| O ADR lista as tarefas, escolhidas antes da execução entre as já aceitas, e fixa o número de execuções por condição e a ordem. | Lista no ADR. |
| O ADR fixa a comparabilidade: mesmo runtime, harness, modelo e esforço por papel, gates, commit inicial da tarefa e finalidade `experiment`, intervalo maior que a validade do cache entre execuções da mesma tarefa, tratamento de interrupções e diferenças inevitáveis a registrar. | Revisão. |
| O ADR estima o custo do experimento, a partir da linha de base, para a autorização. | Estimativa com a origem dos números. |

- **Restrições.** Sem código e sem modelo real. A linha de base serve para estimar custo e duração, não para escolher o critério.
- **Documentação.** ADR do protocolo.
- **Fora do escopo.** Executar o experimento, em [T048](#t048), e decidir, em [T037](#t037).

## T048

**Execução controlada do experimento.** Executar a mesma tarefa nas condições A e B, isolada do backlog.

| Aceite | Verificação |
| --- | --- |
| Um comando executa uma tarefa aceita a partir do commit inicial dela, em worktree próprio e descartável, na condição indicada e com finalidade `experiment`. Backlog, handoffs e branches do projeto não mudam. | Git real e harness simulado, com árvore e refs comparadas antes e depois. |
| A condição muda só o Context Builder. Runtime, harness, modelo, esforço, gates e commit inicial são os mesmos nas duas, e o registro guarda os valores efetivos. Uma divergência recusa a execução, salvo se a pessoa a aceitar, e então fica registrada como diferença. | Configuração divergente recusada e aceita. |
| Cada execução registra tarefa de origem, condição, repetição e horário. Ela não recebe refs, handoffs nem registros de outras execuções. | Segunda execução com a primeira presente. |
| Execuções da mesma tarefa respeitam o intervalo informado. | Relógio simulado. |
| Quando o protocolo prevê revisão adicional, ela usa o Context Builder desligado e não recebe a condição da execução. | Prompt conferido nas duas condições. |
| Sem autorização de custo, o comando só mostra o plano: tarefas, condições, ordem e estimativa. | Execução sem a opção. |

- **Restrições.** Usa o ciclo, o lock e os registros existentes. Modelo real só com autorização.
- **Documentação.** Guia de operação.
- **Fora do escopo.** Escolher tarefas e critério, em [T047](#t047), e decidir, em [T037](#t037).
