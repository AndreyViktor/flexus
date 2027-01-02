# Painel local: guia de produto e design

Este guia é para quem vai redesenhar ou estender o painel. Ele explica para que o painel serve, o que cada tela mostra, de onde vêm os dados e o que uma mudança precisa preservar. Para iniciar e operar o painel, veja [Painel local](DOGFOODING.md#painel-local). As decisões de arquitetura estão no [ADR 0032](adr/0032-painel-local.md).

## Para que serve

O Flexus executa tarefas de um backlog com agentes de IA. Cada tarefa passa por etapas (planejar, testar, desenvolver, revisar), pode levar horas e roda sem ninguém olhando. Os registros ficam em arquivos dentro de `.git`, difíceis de ler.

O painel transforma esses registros em respostas para uma pessoa:

| Pergunta | Onde responde hoje |
| --- | --- |
| Está rodando? Está indo bem? | Status |
| Preciso fazer alguma coisa agora? | Status, em "Atenção agora" e "Esperam uma pessoa" |
| O que vem depois? | Status, em "Próxima tarefa" ou "Na fila deste ciclo" |
| Quanto falta no projeto e em cada milestone? | Andamento |
| O que aconteceu em um ciclo que já passou? | Ciclos |
| O que o agente fez nesta etapa? | Detalhe da sessão, em Status e em Tarefas |
| Para onde vai o dinheiro? O que dá para reduzir? | Estatísticas, aba Custos |
| Por que demora? | Estatísticas, aba Desempenho |
| O que as revisões mais reprovam? | Estatísticas, aba Qualidade |
| Qual modelo usar em cada etapa? | Estatísticas, aba Modelos, e Workflows |
| Qual modelo custa, demora e reprova menos? | Estatísticas, abas Modelos e Tarefas |

**Quem usa.** Uma pessoa desenvolvedora, no próprio computador, com um ou mais projetos. Ela costuma olhar de relance, entre outras atividades, e só se aprofunda quando algo para ou custa mais do que o esperado. A primeira tela precisa responder em segundos.

## Vocabulário

| Termo | Significado |
| --- | --- |
| Tarefa | Uma linha do backlog, como `T080`. Estados: a fazer, em andamento, concluída, bloqueada e adiada. |
| Etapa ou papel | Planner, Tester, Developer, Reviewer e Segundo reviewer. |
| Sessão | Uma execução de um agente em uma etapa. A mesma etapa pode ter várias. |
| Passagem | Por que a sessão existe: primeira, correção, recuperação, continuação ou recomeço. |
| Gate | Verificação automática, como uma suíte de testes. Os gates de uma rodada rodam depois da sessão. |
| Ciclo | Uma execução do Flexus, que pode percorrer várias tarefas. Uma tarefa também pode atravessar vários ciclos. |
| Workflow | O caminho da tarefa: Leve, Padrão ou Crítico. Uma pessoa escolhe por tarefa. |
| Runtime | A versão instalada do Flexus que executa os ciclos. |
| Alias | Nome que aponta para um modelo, como `reasoning`. Pode mudar quando o runtime é promovido. |

### Os workflows

São os padrões do Flexus. Um projeto pode ajustá-los, então a tela deve desenhar o que a API devolve, e não esta tabela.

| | Leve | Padrão | Crítico |
| --- | --- | --- | --- |
| Etapas | Developer → Reviewer | Planner → Tester → Developer → Reviewer | Planner → Tester → Developer → Reviewer → Segundo reviewer |
| Teste que falha antes do código | não exige | exigido | exigido |
| Correções, no máximo | 2 | 2 | 2 |

O caminho não é só uma linha reta:

- **Correção.** Uma revisão que reprova devolve a tarefa ao Developer.
- **Recuperação.** Uma sessão que falha pode ser repetida, dentro de um limite.
- **Espera.** A cota acaba ou o provedor cai. O ciclo para sem erro e continua depois.
- **Escalonamento.** Depois de falhas, um projeto pode configurar a troca para um agente mais forte.

## Telas

O menu lateral separa o que é do projeto aberto do que o Flexus define para todos.

| Tela | Endereço | Conteúdo, na ordem |
| --- | --- | --- |
| Status | `#status`, `#status/T080/developer` | Progresso do backlog, atenção agora, execuções paradas, conferência inicial, ciclo ativo com fase, ritmo, custo e diagrama, próxima tarefa ou fila, o que espera uma pessoa, tarefas anteriores. Com mais de uma execução aberta, o resumo da máquina e os grupos por necessidade de uma pessoa |
| Ciclos | `#ciclos`, `#ciclos/{ciclo}/parada`, `#ciclos/{ciclo}/T080/developer` | Filtro por resultado e um cartão por ciclo, do mais novo ao mais antigo: resultado, duração, custo, e a linha de caixas (retomada, conferência, tarefas na ordem em que rodaram, parada e não iniciadas). Sob o cartão, o detalhe da caixa aberta |
| Tarefas | `#tarefas`, `#tarefas/T080` | Abertas e concluídas, com filtro. Na página da tarefa: resumo, dependências, problemas da revisão e linha do tempo de cada ciclo |
| Assistente | `#assistente` | Conversa sobre o projeto, desligada por padrão |
| Estatísticas | `#estatisticas/modelos/developer` | Aba Modelos: etapa e workflow, a frase de comparação, uma linha por modelo e esforço com um ponto por tarefa em custo, tempo de agente e pico de contexto, a evolução da etapa, o que ficou de fora e a tabela |
| Estatísticas | `#estatisticas/tarefas/T080/T093/custo` | Aba Tarefas: medida, dispersão de custo e tempo, a diferença do par por etapa, o mapa de calor por tarefa e etapa, a tabela e o que ficou de fora |
| Estatísticas | `#estatisticas/custos`, `#estatisticas/custos/tudo` | Aba Custos: totais, custo por workflow, link para a aba Tarefas, por tipo de token, do retrabalho e por modelo |
| Estatísticas | `#estatisticas/desempenho` | Aba Desempenho: tempo de cada entrega, rodadas de gates, tempo de cada gate e contexto de cada papel |
| Estatísticas | `#estatisticas/qualidade` | Aba Qualidade: aprovação na primeira revisão, categorias, origem e lista de problemas |
| Andamento | `#andamento`, `#andamento/n` | Porcentagem do projeto, aceites pendentes, esperas por uma pessoa e adiadas, e um cartão por milestone do roadmap. O cartão aberto lista as tarefas |
| Workflows | `#workflows`, `#workflows/padrao/developer` | Um cartão com diagrama por workflow, a escolha do agente a partir da caixa e o histórico de cada agente |
| Configuração | `#configuracao` | Valores do projeto, quem definiu cada um e gates |
| Runtime | `#runtime` | Versão ativa, responsabilidades, aliases e preços |
| Projetos | `#projetos` | Resumo de cada projeto, com dois ou mais, e como ocultar um |

**Estatísticas.** Um menu horizontal, em um só nível, troca entre Modelos, Tarefas, Custos, Desempenho e Qualidade. O menu lateral e `#estatisticas` abrem a última aba usada neste navegador ou, sem ela, Modelos. Os endereços antigos (`#comparar`, `#custos`, `#desempenho` e `#qualidade`, com o que vinha depois) abrem a aba correspondente, e a barra passa a mostrar o novo, sem mais um passo no histórico. `#experimento` abre a última aba. Em tela estreita, o menu interno rola sozinho.

**Pacote de contexto.** Um filtro vale para as 5 abas de Estatísticas: Todas, Com pacote e Sem pacote. A escolha fica na memória da página, continua ao trocar de aba e volta a Todas ao recarregar. Ele é por tarefa inteira. Cada ciclo da tarefa com sessões diz a condição dele: a gravada no `task_start` ou, nos registros anteriores ao formato 0.18.0, a do estado da execução de mesma tarefa e tentativa, no checkout principal ou num worktree. Sem tentativa no evento, os estados da tarefa precisam concordar. Um estado sem `context_builder` quer dizer sem pacote. Sem estado, com estado ilegível ou de outra versão, a tarefa é não informada, e nunca sem pacote. A que rodou com e sem o pacote mudou de condição no meio. As não informadas e as que mudaram só contam em Todas, e a tela diz quantas e quais são. O experimento fica fora dos grupos, e com filtro a aba Custos mostra só as Entregas. Trocar só a versão do pacote não muda a condição.

Em Custos e Desempenho, um cartão mostra lado a lado a mediana das concluídas de cada grupo, qualquer que seja o filtro: o custo é a soma das sessões, e o tempo, a soma das tentativas. Só conta a tarefa com a medida em todas elas. A diferença é a mediana com pacote em relação à sem pacote e só aparece com pelo menos 5 tarefas em cada grupo; abaixo disso a tela diz que a amostra é pequena. As tarefas dos dois grupos são diferentes, e o modelo e a versão também mudaram no período, então a diferença não prova o efeito do pacote.

**Andamento.** A porcentagem é a das tarefas `DONE` sobre o total sem as adiadas, inteira e arredondada para baixo, então 100% é tudo concluído. Ela conta tarefas, não esforço, e não prevê data. Sem tarefa a contar, aparece "—". Cada tarefa pertence a um só grupo: concluída, com ou sem aceite pendente, adiada, em andamento, espera uma pessoa (`[AGUARDA_HUMANO]` ainda aberta), bloqueada ou a fazer. Aceite pendente e espera por uma pessoa aparecem à parte, com os IDs. Só ficam ocultos, até o botão, os milestones com 100% e sem aceite pendente. A leitura vem só de `docs/TASKS.md` e `docs/ROADMAP.md` deste checkout, sem os registros. Uma tarefa que roda num worktree continua com o estado do backlog daqui, e Status a mostra.

Milestone é cada linha de uma tabela do roadmap com as colunas `Fase` e `Tarefas`, na ordem do arquivo. `Marco`, quando existe, completa o nome, sem o número da frente, e `Saída` é o objetivo. `Tarefas` aceita IDs e faixas, como `T001`, `T002–T003`, `T008, T012 e T009` e `T013 a T022`, e só conta os que existem no backlog. O projeto conta cada tarefa uma vez. As que não estão em nenhum milestone aparecem em **Fora dos milestones**. Sem essas tabelas, a tela mostra só o total. O endereço usa a fase em minúsculas, como `b-dogfooding`.

**Várias execuções.** Com mais de uma execução aberta, somando os projetos do painel, Status mostra um cartão por execução. São elas os ciclos que rodam ou não puderam ser verificados, as conferências iniciais e as paradas. No topo, `Agora nesta máquina` diz o total, quem usa e quem espera a vez dos gates e, por repositório, a integração. Depois vêm `Precisam de você` (falha, Runner encerrado, pausa, cancelamento e espera sem retomada autorizada, com o limite usado ou mais de 30 minutos atrasada) e `Continuam sozinhas`. Os cartões de outros projetos dizem o nome deles, e uma caixa abre o outro projeto naquela etapa. O cartão em espera diz o que espera e desde quando, e a caixa correspondente fica marcada: gates ou RED, integração ou, nos arquivos em comum, a etapa seguinte ao plano. Pausar e cancelar valem só para a execução do cartão, e o comando para copiar traz `--execution`. Com uma execução só, não há resumo, grupos nem `--execution`.

**Detalhe da etapa.** No mapa de calor da aba Tarefas, a célula de uma etapa mostra, ao passar o mouse ou receber o foco, o modelo, o esforço, o custo, a parte da tarefa e a comparação com o usual. Clique, toque ou Enter abre sob a tarefa os agentes, a duração, as sessões, o refeito por motivo, os tokens, o cache, as chamadas, o pico de contexto e, nas revisões, o parecer e os achados, com link para cada sessão. A etapa sem medida também abre. O usual é a mediana da mesma etapa nas outras entregas concluídas do workflow, a partir de 5. O que não foi medido aparece como "não medido". O endereço guarda a etapa aberta, e Esc fecha.

**Diagrama.** Cada etapa é uma caixa com estado, tempo, custo e agente: os papéis, o RED, os gates e, em execução com worktree, a integração. Uma etapa repetida continua uma só caixa, com o número de passagens, e a linha sob as caixas mostra as correções usadas e o limite. Passar o mouse ou focar uma caixa mostra o resumo no próprio cartão. Clique, toque ou Enter abre o detalhe: a sessão da última passagem, com links para as outras, ou, no RED, nos gates, na integração e em etapa sem sessão numerada, só o que o Status já tem. Uma tarefa futura mostra o previsto e o usual, a mediana da etapa no workflow a partir de 5. RED e gates têm só o tempo usual, e a integração, nenhum. Uma execução parada ganha um cartão com o motivo, o comando e o cancelamento. Só falha e Runner encerrado marcam a caixa como parada. Cota, provedor, pausa e cancelamento aparecem como espera, pausa ou cancelamento. O endereço guarda a caixa aberta pela tarefa e etapa, ou pela sessão. Abaixo de 760 px as caixas ficam em coluna.

**Rodada de gates.** Com uma rodada aberta, Status a mostra por dentro: à esquerda, a lista em grupos (Reprovados, Rodando agora, Sem início registrado, Ainda não começaram e Passaram, que junta os aprovados e os reaproveitados), cada um com a contagem, e, em cada linha, o ícone, o nome e o tempo; à direita, o gate escolhido. Ela fica sob o diagrama ou, com a caixa dela aberta (Gates, RED, Integração ou Conferência), só no detalhe. A lista rola sozinha, até 400 px de altura. Passaram fica recolhido enquanto houver gate em outra situação, salvo quando a pessoa escolheu um que passou. Sem escolha, o detalhe abre no primeiro reprovado ou bloqueado, depois no primeiro rodando, depois no primeiro da lista. Ele traz a situação, com o commit de onde veio o resultado no gate reaproveitado (`reaproveitado de` e os 12 primeiros caracteres; um registro anterior ao formato 0.19.0 não o tem na rodada aberta), a frase do catálogo ou, sem ela, o comando, os testes que falharam, o começo, o que costuma levar (mediana das últimas 10 aprovações do mesmo gate que rodaram nas entregas, com a quantidade), se é obrigatório ou só informa e, rodando, quanto falta. Sem medida, não há estimativa, e a rodada não prevê o próprio término. Um gate que o catálogo atual não tem mostra nome, situação e tempos. Abaixo de 760 px, o detalhe aparece sob o gate escolhido. A escolha, os grupos e a rolagem sobrevivem à leitura seguinte. Os resultados de uma rodada aberta são provisórios. Na espera pela vez, a tela diz que nenhum gate começou. Depois do fim, o detalhe lista os gates da última passagem e, nas anteriores, só os reprovados e bloqueados, sem os não aplicáveis. Um registro anterior ao formato 0.16.0 não diz quem começou, e os pendentes aparecem como sem início registrado. Os testes de uma reprovação antiga aparecem como não registrados.

**Descrição da tarefa.** Em Status, um ícone ao lado do título dos cartões, da próxima tarefa da conferência e de Próxima tarefa mostra a primeira frase da tarefa, com os milestones e as dependências. Abre ao passar o mouse, focar ou clicar, e o clique a mantém aberta. Sai ao afastar o mouse, ao perder o foco, no segundo clique ou em Esc, que fecha só o texto. Sem frase, não há ícone. As listas dobráveis (Na fila e Tarefas anteriores) ficam sem ele, porque o título delas já é um botão.

**Conferência inicial.** Antes da primeira tarefa, um cartão mostra que o ciclo confere o projeto, há quanto tempo, o usual, a rodada de gates por dentro, e a tarefa esperada com o diagrama. A espera pela vez dos gates aparece separada. Se um gate reprovar ou o Runner sumir, o cartão diz qual foi e que nenhuma tarefa começou, até outro ciclo. No diagrama, a conferência é a caixa **Conferência**, só na primeira tarefa do ciclo, e o tempo dela não entra no da tarefa. Em Projetos, a coluna Agora diz conferência inicial.

**Detalhe da sessão.** Abre sob o diagrama, em Status, e sob a etapa clicada, em Tarefas. Mostra custo, duração, entrega, crescimento do contexto, ferramentas, arquivos lidos e as [permissões recusadas](DOGFOODING.md#permissão-recusada) de qualquer sessão encerrada, com o motivo quando a ação não pôde ser lida, a suspeita de repetição e destaque para push, credencial, custo, rede e escrita fora do projeto. O endereço guarda a sessão aberta, então dá para voltar e compartilhar o link no mesmo computador. Esc fecha.

**Ciclos.** Um ciclo retomado mostra que retomou outro na caixa Retomada, sem link entre os ciclos. Uma tarefa aberta mostra o mesmo diagrama de Status, só com as passagens, os gates, o tempo e o custo daquele ciclo. O título do cartão conta as tarefas concluídas; quando alguma não tem resultado registrado, diz só quantas tarefas o ciclo tem e que o resultado não foi registrado. Etapa feita antes aparece como "em ciclo anterior", e etapa sem nada registrado como "sem registro". Os limites de correção e recuperação contam a entrega inteira até aquele ciclo. A duração vai do primeiro registro ao fim, ou ao último registro quando o Runner sumiu, sem o intervalo até a retomada, que fica na caixa Parada, e com a espera pela vez dos gates, informada ao lado. A parada na conferência inicial fica na caixa Conferência. A lista das tarefas que não começaram vem do primeiro ciclo da cadeia que registrou o início; sem ele, a tela diz o que o registro não informa, sem deduzir do backlog de hoje. O experimento não entra, e o ciclo em execução é acompanhado em Status. A tela mostra os 10 mais recentes, e um botão mostra todos.

**Comparação de modelos.** Um agente é modelo e esforço, e cada tarefa concluída é um ponto, com custo e tempo somados e o maior contexto das suas sessões na etapa. A mediana pede 5 tarefas com a medida. Abaixo disso os pontos continuam, e a linha diz "amostra pequena". A frase compara os dois agentes usados por último que têm a amostra. Tarefa com mais de um agente na etapa, tarefa aberta, medida ausente em alguma sessão e experimento ficam fora, e a tela diz quais. Passar o mouse ou focar um ponto destaca a tarefa em todos os gráficos, e o clique fixa. Cada gráfico é uma parada do Tab, e as setas andam entre os pontos.

**Comparação de tarefas.** Cada tarefa concluída é um ponto por tempo de agente e custo, e a forma diz o workflow: Leve é o círculo vazado, Padrão o cheio, Crítico o quadrado e a tarefa sem workflow conhecido o losango. Custo e tempo somam as sessões, e o contexto é o maior pico. O valor só existe quando todas as sessões têm a medida. Escolher um ponto, ou um nome no mapa, tira o mais antigo do par. A diferença é a segunda tarefa menos a primeira, e, em custo e tempo, a etapa que mais pesou é a que mais se moveu no sentido do total. Em contexto, que é pico e não soma, é a etapa que tem o pico da tarefa de maior pico, mesmo que a outra não a tenha, e com picos iguais nenhuma é apontada. Etapa que a tarefa não tem aparece como "não tem", etapa sem medida como "não medido", e nenhuma das duas vira zero. Os seis níveis de cor do mapa seguem a posição do valor entre as células medidas de todas as tarefas concluídas, e não a proporção do maior. O mapa mostra as 12 que rodaram por último, o par e a tarefa aberta, e um botão mostra todas. O endereço guarda o par, a medida e a etapa aberta. Tarefa aberta e experimento ficam fora.

## Estados que toda tela precisa prever

| Estado | O que a pessoa precisa entender |
| --- | --- |
| Rodando | Qual etapa, há quanto tempo e se está dentro do normal |
| Esperando cota ou provedor | Não é um erro. Diz quando continua e se continua sozinho |
| Pronto para retomar | A espera acabou e o ciclo ainda não continuou |
| Pausado ou cancelado | Foi uma pessoa que pediu |
| Parou por falha | Causa e próximo passo, com o comando para copiar |
| Runner encerrado | O processo sumiu sem registrar o fim |
| Lento ou sem resposta | Pode ser normal. Compara com o histórico da própria etapa |
| Sem projeto | Nenhum projeto conhecido ou todos ocultos. Diz como fazer um aparecer |
| Vazio | Projeto novo, sem ciclo, sem custo ou sem backlog |
| Dado ausente | Um registro antigo não tem o campo. A tela mostra "—" e nunca zero |
| Erro de leitura | Mantém os últimos valores e avisa |

**Efeito sem volta.** Quando a revisão confirma que uma ação recusada aconteceu por outro meio e não pode ser desfeita, Status mostra um alerta com a tarefa, a ação e o comando `seen` pronto para copiar. Ele fica até uma pessoa rodar o comando. O painel só lê, então não há botão. [Regra](DOGFOODING.md#permissão-recusada).

**Cores de alerta.** Vermelho é falha, Runner encerrado ou backlog que o Runner recusa. Amarelo é espera, pausa ou lentidão. Uma tarefa que espera uma pessoa não é um alerta urgente.

## Princípios

1. **Primeiro o que precisa de ação.** Alertas antes de métricas.
2. **Palavras antes de códigos.** "Developer trabalha há 12 min" em vez de `phase: session`.
3. **Todo número com contexto.** O custo aparece ao lado da mediana de uma entrega típica do mesmo workflow.
4. **Honestidade sobre os dados.** Diz quando um valor é parcial, estimado ou tem amostra pequena. Tarefas diferentes não provam que um modelo é melhor.
5. **O custo não é cobrança.** Em uma assinatura, o valor em dólar mede o uso da cota, pela tabela de preços da API.
6. **O painel não decide.** Ele prepara o comando, e a pessoa roda. Pausar e cancelar exigem uma opção ao iniciar.
7. **O que é do projeto e o que é do Flexus ficam separados.**

## Base visual atual

Tudo fica em `panel/static/`, em HTML, CSS e JavaScript puros.

- **Fonte e largura.** `system-ui` de 14 px. Menu de 200 px e conteúdo de até 1180 px.
- **Temas.** Claro e escuro. O controle Tema, no fim do menu, escolhe Sistema (padrão), Claro ou Escuro, vale em todas as telas sem recarregar e fica guardado no navegador. Sem armazenamento, dura até fechar a página. `theme.js` grava `data-theme` em `html` antes da primeira pintura, e o tema escuro é um bloco só de `style.css`. Na tela do Assistente em janela estreita, o rodapé do menu, com o controle, fica oculto.
- **Verde.** `--good` é `#4fb56a` no claro e `#5cc474` no escuro, só em borda, barra e ícone ao lado de um texto. Texto verde usa `--good-text`, `#28763d` e `#93dba4`.
- **Tela estreita.** Abaixo de 760 px, o menu vai para o topo.
- **Cores.** Variáveis no início de `style.css`. Cada papel tem uma cor fixa, usada em todas as telas:

| Papel | Variável | Claro | Escuro |
| --- | --- | --- | --- |
| Planner | `--technical_planner` | `#257de0` | `#338ced` |
| Tester | `--tester` | `#f47230` | `#e76624` |
| Developer | `--developer` | `#00b894` | `#00a888` |
| Reviewer | `--reviewer` | `#f2a600` | `#d28e05` |
| Segundo reviewer | `--second_reviewer` | `#6a4ce2` | `#9887ef` |

- **Texto de estado.** `--good-text`, `--warning-text`, `--critical-text` e `--accent-text`, com contraste de pelo menos 4,5 nos dois temas. `--mute` marca o que não tem destaque, e `--heat-1` a `--heat-6`, com `--heat-low` e `--heat-high`, ficam para o mapa de calor. `tests/panel/test_style.py` confere o contraste e que nenhum `.js` tem cor própria.
- **Estado.** Sempre com ícone e texto, além da cor: `●` rodando, `✓` concluído, `✕` parou, `◌` pausado, `○` a fazer, `↺` pediu correção, `‖` parou sem falha.
- **Peças prontas.** `parts.js` tem cartão, tabela, estatísticas, aviso, etiqueta, dobra, comando com botão de copiar e o diagrama com a caixa e o resumo. `rounds.js` tem a rodada de gates por dentro. `about.js` tem o ícone com a descrição da tarefa. `chooser.js` tem a escolha do agente. `charts.js` tem barras horizontais, legenda, linha, eixos, pontos ligados entre gráficos (`linked` e `points`), dois valores por linha (`dumbbells`) e mapa de calor (`heat`, `heatCell` e `heatLegend`). `format.js` tem todos os nomes em português e a formatação de dinheiro, tempo e datas.

## Dados disponíveis

A página lê uma API local em JSON, a cada 10 s, ou a cada 60 s com a aba oculta. `{id}` vem de `/api/overview`.

Cada leitura relê só os arquivos alterados e refaz só as contas das tarefas deles, em `panel/parts.py`. O relatório inteiro só é montado quando uma tela o usa, como Estatísticas e Workflows. Cada pedido responde com os registros do momento em que começou, sem esperar os outros.

| Endereço | Conteúdo |
| --- | --- |
| `/api/overview` | Projetos, versão do painel, ações permitidas e opções do assistente. A lista de projetos muda com o painel aberto, e a página recarrega quando `version` muda |
| `/api/projects` | Resumo de cada projeto |
| `/api/projects/{id}/status` | Ciclos recentes e a entrega mais recente das outras tarefas (`previous`), com `diagram` e a rodada aberta gate a gate (`round.gates`), conferências iniciais (`checks`), alertas, próxima tarefa, fila (`queued`), medianas, execuções abertas com os comandos de cada uma (`executions`), o que a máquina faz (`machine`), o que o catálogo diz de cada gate, por nome (`gates`: `description`, `command`, `required` e `usual`), e, nos cartões, `about` (`summary`, `milestones` e `dependencies`) |
| `/api/projects/{id}/tasks` e `/tasks/T080` | Backlog. Uma tarefa com dependências, dependentes, histórico e problemas |
| `/api/projects/{id}/cycles` e `/cycles/{ciclo}/T080` | `cycles`, sem os diagramas, com caixas, ligações, parada, totais e o que falta (`missing`: `events`, `end`, `queue`, `times`, `cost`), `open`, o diagrama da tarefa pedida ou `null`, e `gates`, como em `status` |
| `/api/projects/{id}/sessions/{ciclo}/T080/{número}` | Detalhe de uma sessão |
| `/api/projects/{id}/progress` | `total`, `milestones`, cada um com porcentagem, grupos, IDs por situação e tarefas (`list`), `concluded` e `outside`, as tarefas fora dos milestones, ou `null` |
| `/api/projects/{id}/costs`, `/performance`, `/quality` | As abas Custos, Desempenho e Qualidade. Estas e as duas de `comparison` aceitam `?package=with` ou `?package=without` e trazem `package`: o filtro aplicado, as tarefas não informadas, as que mudaram de condição e a comparação dos grupos |
| `/api/projects/{id}/comparison` | Por etapa, um ponto por tarefa e, por workflow, as linhas dos agentes, a diferença, as tarefas mistas, o que não foi medido e a evolução |
| `/api/projects/{id}/comparison/tasks` e `/comparison/tasks/T080/T093` | Por tarefa concluída, o mesmo de `costs` com workflow, correções, totais e as células do mapa com nível, além dos cortes dos níveis, das tarefas abertas, das pedidas que não servem e da diferença do par |
| `/api/projects/{id}/workflows` | Workflows resolvidos para o projeto, agentes, modelos, preços e histórico |
| `/api/projects/{id}/configuration`, `/flexus` | Configuração do projeto e regras do runtime |

## Pedidos em aberto

Pedido da pessoa responsável em 2026-12-25, com [desenho](design/painel/README.md). Os pedidos de workflows e tarefas em diagrama foram entregues pela [T092](evidence/T092.md). As várias tarefas ao mesmo tempo no Status foram entregues pela [T082](evidence/T082.md).

### Comparação entre modelos e entre tarefas

Os gráficos atuais são quase só barras somadas. O pedido é comparar modelos e tarefas com gráficos mais dinâmicos.

- **Modelos:** entregue pela [T093](evidence/T093.md), na aba Modelos.
- **Tarefas:** entregue pela [T094](evidence/T094.md), na aba Tarefas.
- **Dados:** já registrados por sessão. `panel/comparison.py` os agrupa por etapa e agente, e `panel/difference.py`, por tarefa e etapa.

## Limites técnicos

- **Sem build e sem recurso externo.** A política de segurança da página só aceita arquivos do próprio painel. Não há CDN, fonte externa, estilo ou script embutido no HTML, nem biblioteca de gráficos. Diagramas são SVG ou HTML feitos com `dom.js`.
- **Arquivos.** O painel serve `.html`, `.css` e `.js` que existiam quando ele iniciou. Um arquivo novo exige reiniciar (`flexus panel --stop` e `flexus panel`), e outro tipo de arquivo exige mudar o servidor.
- **Regras em Python, desenho em JavaScript.** Cálculo e regra ficam em `panel/*.py`, com teste. A página só desenha.
- **A tela é redesenhada a cada leitura com mudança.** O que a pessoa abriu, escolheu ou focou precisa sobreviver. Use `fold`, o endereço e `data-key`, como as telas atuais.
- **Só leitura.** Uma tela nova não grava no projeto.
- **Textos do projeto são dados.** Títulos e problemas entram como texto, nunca como HTML.

## Como conferir uma mudança

```sh
.venv/bin/python -B -m unittest discover -s tests/panel -v
.venv/bin/python -B -m panel --port 8792 --project-dir .
```

Os testes cobrem o servidor e os dados, e não a aparência. Confira também no navegador:

1. Tema claro e escuro, e largura abaixo de 760 px.
2. Navegação só por teclado, com o foco visível.
3. Ciclo rodando, esperando cota, parado e nenhum ciclo.
4. Projeto sem registros e projeto com dezenas de tarefas.
5. Tarefa com correção e tarefa que atravessou mais de um ciclo.

Encerre o painel de teste com Ctrl-C ao terminar.
