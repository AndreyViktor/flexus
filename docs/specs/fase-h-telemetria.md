# Fase H · Telemetria e supervisão determinística

**Resultado.** Custo, contexto, qualidade e andamento saem dos registros do Runner, inclusive em sessões interrompidas, sem uma LLM para interpretar eventos rotineiros. A fase tem duas entregas: H1 forma a linha de base antes da [engenharia de contexto](fase-i-contexto.md), e H2 completa a observabilidade depois dela. Valem as [regras comuns](README.md#regras-comuns).

## Ponto de partida

`runner/telemetry.py` grava uma linha por sessão em `.git/flexus-runs/*.jsonl`, com tarefa, papel, tentativa, harness, modelo solicitado, esforço configurado, duração, tokens, custo informado, recusas e resultado. A fase amplia esse registro.

| Lacuna observada | Efeito |
| --- | --- |
| Os números chegam só no fim da sessão. | O developer interrompido na segunda tentativa de T008 ficou com 6.537 s registrados e todos os tokens em `null`. |
| Escrita no cache e entrada comum estão somadas. | Não é possível calcular custo. A escrita no cache foi 48% do custo medido até T008. |
| Faltam ID da sessão, horários, causa da parada, duração dos gates e rodada de correção. | O relatório de 2026-12-11 foi montado à mão, com leitura das transcrições. Ele está na branch `docs/uso-de-tokens`, fora de `main`. |
| Os modelos usados em uma sessão Claude Code são somados. | Preços diferentes ficam misturados. |
| O Codex não informa custo. | Os provedores não são comparáveis. |
| Os achados da revisão têm apenas `id`, `file`, `problem` e `correction`. | Não há como medir origem, gravidade ou reincidência. |
| Supervisionar T004 a T008 custou cerca de US$ 3,49, mais que planner e reviewer de T007 juntos. | A rotina consome modelo para comentar eventos. |

## Contratos da fase

- **Um registro.** Sessões e eventos novos entram em `.git/flexus-runs`, com versão. Os formatos antigos continuam legíveis.
- **Origem do número.** Cada valor é medido, informado pelo harness, estimado ou ausente. Relatórios mantêm a distinção.
- **Custo.** Tokens e preço equivalente de API são os indicadores. Nenhum cálculo converte custo em consumo da cota da assinatura.
- **Indicador principal.** Recursos totais por tarefa entregue e aceita, com tentativas falhas e retrabalho incluídos.
- **Conclusão não é prova.** Gates aprovados e parecer favorável não comprovam, sozinhos, que todos os critérios foram atendidos.

## Decisões em aberto

Decidida em T027: a aprovação admite somente achados `note` ([ADR 0019](../adr/0019-versao-do-handoff.md)).

Decidida em T046: o defeito descoberto após a conclusão usa `[CORRIGE:Txxx]` na linha da tarefa que corrige, escrito no planejamento, só com efeito no relatório ([workflow](../WORKFLOW.md#entrega-por-papéis)).

| Decisão | Recomendação | Decide |
| --- | --- | --- |
| Canal de notificação | Comando local definido pelo operador fora do repositório, porque um comando em `flexus.yaml` permitiria que uma entrega executasse algo pelo Runner. | T029 |

## H1 · Linha de base

**Escopo.** Identidade da sessão, tokens por categoria, consumo incremental, contexto, uso de ferramentas, leituras repetidas, duração, tentativas, recuperações, custo equivalente de API e a qualidade mínima da revisão. As tarefas e a ordem estão no [roadmap](../ROADMAP.md#ordem-de-execução). A linha de base valida a telemetria e descreve o comportamento atual. Ela não é a amostra que comprova ganhos de contexto, que vem do [experimento da fase I](fase-i-contexto.md#t047).

**Conclusão.**

1. Uma sessão encerrada à força mantém os tokens medidos até ali, marcados como parciais.
2. Cada sessão registra tokens por categoria e por modelo, contexto, chamadas, uso de ferramentas, leituras repetidas e custo estimado, com a origem de cada número.
3. Um comando gera o relatório de qualquer tarefa executada com os registros novos, sem ler transcrições, com comparação por tarefa, papel e tentativa.
4. O relatório separa implementação, preparação e experimento, e distingue reinício deliberado de falha de qualidade.

## H2 · Observabilidade avançada

**Escopo.** O que não é necessário para a linha de base: acompanhamento pela CLI, notificações, eventos detalhados, supervisão e relatório ampliado. Métricas de CPU, memória e processos também ficam para H2 e ainda não têm especificação.

**Conclusão.**

1. Uma pessoa acompanha o ciclo pela CLI e recebe os avisos escolhidos sem nenhuma chamada extra a modelo.
2. O relatório inclui supervisão, esperas, intervenções e defeitos descobertos depois da conclusão.

## T023

**Identidade, configuração e tokens da sessão.** Completar o registro com o que os harnesses já informam.

| Aceite | Verificação |
| --- | --- |
| O registro versionado traz ciclo, tarefa, tentativa, etapa, número e ID da sessão, início e fim em UTC. | Chaves exatas conferidas em fluxo completo, recuperação e parada. |
| Alias, modelo solicitado e modelo observado são campos distintos. O mesmo vale para esforço configurado e aplicado. O que o harness não confirma fica `null`. | Claude Code com modelo confirmado, Codex sem confirmação e esforço sem confirmação nos dois. |
| Entrada sem cache, escrita no cache, leitura do cache e saída ficam separadas, por modelo. A validade do cache é registrada quando informada. | Sessão simulada com dois modelos. A soma das partes coincide com os totais atuais. |
| `input_tokens` e `cached_input_tokens` mantêm o significado atual. | Testes atuais de métricas. |
| Os formatos sem esforço, com esforço e novo são lidos por uma única função. | Amostras de cada formato, sem valor inventado para campo ausente. |

- **Restrições.** Os números ficam em `Metrics`, e os textos identificadores, no registro. O adaptador extrai, o Runner grava.
- **Documentação.** Métricas e logs no guia de operação.
- **Fora do escopo.** Medição durante a sessão e cálculo de custo.

## T024

**Métricas incrementais e tamanho do contexto.** Manter o consumo medido quando a sessão não termina.

| Aceite | Verificação |
| --- | --- |
| Número de chamadas ao modelo, contexto inicial e maior contexto vêm do uso por resposta, contado uma vez por mensagem. | Eventos repetidos da mesma mensagem não duplicam valores. |
| Após `SIGKILL` no harness, cota esgotada ou queda do Runner, o último consumo conhecido permanece e fica marcado como parcial. | Processos reais com sessão simulada encerrada no meio. |
| No fim normal, o total do harness prevalece. Uma diferença em relação à soma incremental é registrada. | Casos iguais e divergentes. |
| Harness sem uso por resposta deixa os campos `null`. | Codex simulado que só informa o total. |
| Consumo de subagentes entra no total e não no contexto da sessão principal. | Eventos com `parent_tool_use_id`. |

- **Restrições.** Confirmar com a CLI real e API simulada se `usage` em `stream-json` traz a saída completa de cada resposta. Se não trouxer, a saída incremental é declarada como parcial.
- **Documentação.** Guia de operação.
- **Fora do escopo.** Limitar ou interromper a sessão por consumo.

## T025

**Eventos essenciais do ciclo.** Registrar o que a linha de base precisa sobre o que acontece entre as sessões.

| Aceite | Verificação |
| --- | --- |
| Gates e RED registram ID, etapa, resultado, duração, exceção e deduplicação. Recuperação, correção e interrupção têm eventos próprios. | Gates, tentativas, recuperações e correções de um ciclo simulado com esses casos são reconstruídos só pelos eventos. |
| O resultado final da tarefa e do ciclo é registrado, inclusive após erro. | Todas as causas de [T014](fase-g-resiliencia.md#t014). |
| Uma linha final incompleta é ignorada e informada pelo leitor. | Arquivo truncado em cada posição da última linha. |

- **Restrições.** Sem saída de gate nem mensagem de erro no evento. O [T007](../evidence/T007.md) define o que já é protegido.
- **Documentação.** Lista de eventos no guia de operação.
- **Fora do escopo.** Exibição e relatório. Espera, retomada, pausa, cancelamento, troca de configuração e intervenção humana, em [T044](#t044).

## T026

**Preços versionados e custo estimado.** Calcular o custo equivalente de API para qualquer sessão com tokens.

| Aceite | Verificação |
| --- | --- |
| Uma tabela versionada traz provedor, modelo, vigência, moeda, origem (`official` ou `inferred`) e preços de entrada, escrita por validade do cache, leitura, saída e faixas por tamanho do contexto. | Schema recusa vigência sobreposta, preço ausente e origem desconhecida. |
| O custo calculado informa a versão da tabela e fica separado do custo informado pelo harness. | Registro com os dois valores e com cada um ausente. |
| O cálculo reproduz as oito sessões Opus do relatório de 2026-12-11 com diferença de até US$ 0,001. | Números copiados para uma fixture, com a origem indicada. |
| Modelo sem preço ou token ausente resulta em custo `null`, com motivo. | Casos por campo. |
| Preço que depende do contexto usa o consumo por resposta. Sem ele, o valor é marcado como aproximado. | Sessões dos dois lados da faixa. |

- **Restrições.** A tabela é dado, não código. As tarifas do relatório são inferidas. Consultar a tabela oficial exige rede autorizada. Sem ela, a origem continua `inferred`.
- **Documentação.** Guia de operação, com o procedimento para atualizar preços.
- **Fora do escopo.** Estimar cota da assinatura e definir orçamento.

## T027

**Achados estruturados e avaliação por critério.** Tornar a revisão mensurável sem perder a independência.

| Aceite | Verificação |
| --- | --- |
| Cada achado traz gravidade, categoria, origem (`planning`, `testing`, `implementation`, `documentation`, `context`, `infrastructure` ou `configuration`), critério afetado, correção exigida e causa provável. A causa indica se foi confirmada ou se é avaliação. | O Runner recusa campo ausente ou valor fora da lista. Os exemplos das instruções passam pelo mesmo validador. |
| As categorias distinguem cobertura ausente, teste defeituoso, regressão, defeito de implementação e aceite não comprovado. | Schema e exemplos. |
| O planner numera os critérios. O parecer avalia cada um como comprovado, não comprovado ou dependente de aceite manual, com a evidência. A aprovação exige que nenhum esteja não comprovado. | Parecer sem um critério, com critério inexistente e aprovado com item não comprovado são recusados. |
| Na revisão seguinte, cada achado anterior recebe `resolved`, `persists` ou `withdrawn`. | Parecer que omite um achado anterior é recusado. |
| A telemetria recebe apenas contagens e valores das listas. | Texto fictício do achado não aparece no registro. |
| Handoffs da versão 0.1.0 no histórico continuam legíveis. | Handoffs de T007 e T008. |

- **Restrições.** Parecer inválido continua parando o ciclo, sem repetir a revisão, conforme a [decisão 0009](../adr/0009-recuperacao-e-observabilidade.md). A tarefa trivial não tem planner, então o parecer usa os critérios da linha do backlog.
- **Documentação.** Instruções dos papéis, workflow e ADR sobre a versão do handoff.
- **Fora do escopo.** Conhecimento reutilizável, em [T033](fase-i-contexto.md#t033).

## T028

**Acompanhamento pela CLI.** Mostrar o andamento sem modelo e sem interferir no ciclo.

| Aceite | Verificação |
| --- | --- |
| `status` mostra tarefa, etapa, papel, harness, modelo, esforço, tempo, tokens disponíveis, gates, recuperações, etapas concluídas e restantes, causa da parada e retomada prevista. | Consulta em cada etapa de um ciclo simulado. |
| `status --follow` atualiza até o fim do ciclo, e `status --json` devolve um formato versionado. | Processo real acompanhado por outro e validação por schema. |
| A última atividade informa tipo e horário, sem texto do agente. Acima de um limite, aparece "sem atividade há N min". | Sessão simulada silenciosa. |
| Valor ausente aparece como não informado. | Codex simulado durante a sessão. |
| O acompanhamento não grava, não disputa o lock e não chama o harness. | Harness que falha se for chamado e árvore comparada antes e depois. |

- **Restrições.** Amplia o `status` de [T019](fase-g-resiliencia.md#t019).
- **Documentação.** Guia de operação, inclusive a recomendação de acionar a supervisora só em exceção ou no fim do ciclo.
- **Fora do escopo.** Interface gráfica e encerramento automático por inatividade.

## T029

**Notificações configuráveis.** Avisar uma pessoa somente sobre o que ela escolheu.

| Aceite | Verificação |
| --- | --- |
| A política escolhe entre parada excepcional, ação humana necessária, espera de cota, retomada automática e fim do ciclo. O padrão não notifica. | Cada evento com e sem inscrição. |
| O aviso leva apenas campos estruturados e mascarados. | Segredo fictício e texto de agente ausentes. |
| Falha ou demora do canal não altera o resultado do ciclo e fica registrada. | Canal que falha e canal que excede o limite. |
| Uma entrega não consegue definir nem trocar o comando executado. | Tarefa simulada que altera a configuração no projeto. |

- **Restrições.** O canal inicial é um comando local com limite de tempo. Enviar a um serviço externo é escolha da pessoa que configura.
- **Documentação.** Guia de configuração e de operação.
- **Fora do escopo.** Integrações prontas com serviços.

## T030

**Finalidade e reinícios.** Atribuir o custo à atividade certa.

| Aceite | Verificação |
| --- | --- |
| Cada ciclo registra a finalidade `implementation`, `preparation` ou `experiment`. O padrão é `implementation`. | Registro por opção e valor inválido recusado. |
| O cancelamento registra um motivo de lista fechada, e a tentativa seguinte aponta para a anterior. Experimento e troca de configuração não contam como falha de qualidade. | Duas tentativas por motivo, com a classificação conferida. |

- **Documentação.** Guia de operação.
- **Fora do escopo.** Importação da supervisão e anotações sobre registros antigos, em [T045](#t045). Custo de ferramentas externas ao Runner e aos dois harnesses.

## T031

**Coletor e relatório da linha de base.** Gerar o relatório de desempenho a partir dos registros.

| Aceite | Verificação |
| --- | --- |
| A mesma entrada gera os mesmos bytes, em Markdown e JSON. | Duas execuções e entrada em outra ordem. |
| O relatório agrupa por tarefa, papel, tentativa, modelo, esforço e finalidade, e informa a quantidade de registros e de valores ausentes. | Fixture com todos os agrupamentos. |
| Cada sessão e cada grupo mostram tokens por categoria, chamadas, contexto inicial e maior contexto, duração, custo estimado e informado, recuperações, volume de saída por classe de ferramenta e leituras repetidas. Cada valor mantém a origem. | Fixture com registros de T023 a T026, T030 e T032, inclusive valores ausentes. |
| O tempo de cada tarefa e tentativa é dividido em sessões, gates por ID, confirmação do RED e restante do Runner, calculado pelos eventos de T025 e pelos horários das sessões. O restante do Runner é o total do ciclo menos as outras partes. Registro sem eventos mostra o tempo como ausente. | Ciclo de fixture com duração conhecida de cada parte. A soma confere com o total. |
| A linha de base por papel traz o número de sessões e o período dos registros. | Registros disponíveis na data da entrega. |
| O indicador principal inclui todas as tentativas da tarefa e separa `DONE`, aceite pendente e aceite registrado. | Tarefa com reinício e correção. |
| Qualidade mostra aprovação na primeira revisão, rodadas de correção, reinícios por motivo e achados por origem e categoria, inclusive cobertura ausente, teste defeituoso e regressão. | Achados de T027 em fixture. Handoffs antigos aparecem como não classificados. |
| Comparação com amostra abaixo do mínimo definido mostra "amostra insuficiente" em vez de percentual. | Um, mínimo e mínimo mais um. |
| O tamanho da entrega vem dos commits da tarefa no Git local, com linhas adicionadas e removidas em três categorias: produto, testes e documentação. O relatório lista os commits usados. | Repositório de fixture com commits de planejamento, RED, implementação e aprovação. |
| Uma tabela versionada classifica cada caminho. `tests/` é teste. `docs/`, `methodology/` e Markdown da raiz são documentação. Código, esquemas, gates, padrões, modelos e prompts de papel em `agents/` são produto. Caminho sem regra aparece como não classificado. Arquivo binário fica de fora com contagem própria, e renomeação sem mudança não conta linhas. | Um caminho de cada regra, um sem regra, um binário e uma renomeação. |
| Tokens por categoria e custo estimado aparecem por mil linhas adicionadas de produto e testes. Documentação e não classificados ficam fora do denominador. Abaixo de 20 linhas adicionadas de produto e testes, o valor é "amostra insuficiente". | Entrega só com documentação, com zero, 19 e 20 linhas de código. |
| Cada agrupamento por modelo e esforço mostra, ao lado do custo por mil linhas, a aprovação na primeira revisão, as rodadas de correção e o retrabalho. | Fixture com duas configurações e resultados de revisão diferentes. |
| Para T008, os números coincidem com os registros brutos existentes. | Comparação registrada na evidência. |

- **Restrições.** Sem rede, modelo ou transcrição. O histórico Git local entra como entrada. Tarefas diferentes não viram prova de causa, e o relatório diz isso. Linhas medem o tamanho aproximado da entrega, não a dificuldade nem a qualidade. O relatório diz isso e não ordena configurações apenas pelo custo por linha.
- **Documentação.** Guia de operação. O relatório manual deixa de ser o procedimento.
- **Fora do escopo.** Benchmark repetido e recomendação de modelo. Agrupamento por perfil, em [T039](fase-j-perfis.md#t039). Defeito posterior, supervisão, esperas e intervenções, em [T046](#t046).

## T032

**Medição do que ocupa o contexto.** Saber o que cada papel lê antes de otimizar.

| Aceite | Verificação |
| --- | --- |
| O registro da sessão traz o volume de saída por classe: leitura de arquivo, busca, Git, teste ou gate, edição e outros. | Eventos simulados dos dois harnesses, com classificação conferida. Comando não reconhecido fica em outros. |
| Leituras repetidas do mesmo arquivo rastreado são contadas na sessão e entre papéis da tarefa. | Mesmo arquivo lido por dois papéis, com e sem mudança de conteúdo. |
| Somente caminhos rastreados pelo Git aparecem. Conteúdo, comando completo e caminho externo ficam fora. | Arquivo ignorado, caminho absoluto externo e segredo fictício. |

- **Restrições.** A extração de ferramentas pertence ao adaptador. A maior parte das leituras passa por Bash, então a classificação de comandos é aproximada e precisa dizer isso.
- **Documentação.** Métricas no guia de operação.
- **Fora do escopo.** Mudar o prompt. A linha de base por papel é apresentada pelo relatório de [T031](#t031).

## T044

**Eventos detalhados do ciclo.** Completar o histórico além do que a linha de base precisa.

| Aceite | Verificação |
| --- | --- |
| Espera, retomada, pausa, cancelamento e troca de configuração têm eventos próprios. | Um ciclo simulado com todos esses casos é reconstruído só pelos eventos. |
| A espera por cota tem início, fim e duração, separada do tempo de sessão. | Relógio simulado em duas esperas. |
| A intervenção humana é contada por tipo. `DONE + ACEITE_PENDENTE` entra na contagem, e espera de cota não entra. | Casos por tipo. Corrige o total atual, que conta qualquer erro como parada humana e omite o aceite pendente. |

- **Restrições.** As de [T025](#t025), que define o formato dos eventos.
- **Documentação.** Lista de eventos no guia de operação.
- **Fora do escopo.** Exibição, em [T028](#t028), e relatório, em [T046](#t046).

## T045

**Supervisão e registros antigos.** Pôr na conta o custo da supervisão sem alterar os registros originais.

| Aceite | Verificação |
| --- | --- |
| Um comando importa o consumo de uma sessão supervisora indicada pela pessoa, com tarefa e intervalo informados. Somente uso, modelo e horário são lidos. | Transcrição fictícia com texto marcado, que não aparece na saída. Importar duas vezes não duplica. |
| Anotações sobre registros antigos ficam em arquivo próprio e não alteram os originais. | Classificação das tentativas de T008 em uma cópia dos registros. |

- **Restrições.** O Runner não procura transcrições por conta própria.
- **Documentação.** Guia de operação.
- **Fora do escopo.** Custo de ferramentas externas ao Runner e aos dois harnesses.

## T046

**Relatório ampliado.** Acrescentar ao relatório de [T031](#t031) o que H2 registra.

| Aceite | Verificação |
| --- | --- |
| O indicador principal separa o defeito descoberto depois da conclusão, pelo marcador da tarefa que corrige. | Tarefa com defeito descoberto depois. |
| O custo da supervisão importada aparece separado, por tarefa e intervalo. | Supervisão importada em fixture. |
| Esperas, pausas, cancelamentos e intervenções humanas aparecem por tarefa e por tipo, com o tempo de espera separado do tempo de sessão. | Eventos de T044 em fixture. |
| A mesma entrada continua gerando os mesmos bytes. | Duas execuções e entrada em outra ordem. |

- **Restrições.** As de T031.
- **Documentação.** Guia de operação.
- **Fora do escopo.** Benchmark repetido e recomendação de modelo.
