# Fase N · isolamento, instalação única e portabilidade

**Resultado esperado.** Um projeto nunca para outro, cada máquina tem uma só instalação do Flexus fora da pasta de projetos, há um só painel aberto e quem usa Windows participa pelo WSL2. Pedido de uma pessoa em 2026-12-25.

## Ponto de partida

- Em 2026-12-25, a segunda revisão de um projeto pediu o Fable, que o plano da conta não inclui. O Runner registrou a conta inteira como esgotada até 2027-01-01 e parou o ciclo de outro projeto, que usava outro modelo.
- O padrão de 2 execuções simultâneas, criado em T078, impedia um terceiro projeto de rodar. Uma pessoa pediu para retirá-lo.
- Cada promoção cria uma pasta `flexus-runtime-<commit>` ao lado do repositório, e T079 cria ali também os worktrees das tarefas. Os projetos chamam o Flexus por caminho relativo a essas pastas.
- O painel não sabe se já existe outro aberto, continua com o código antigo depois de uma promoção e só mostra os projetos passados ao abrir.
- O código usa `fcntl`, grupos de processos, `pass_fds`, `/bin/sh` e launchd ou cron. O sandbox do Claude Code roda em macOS, Linux e WSL2, e [não no Windows nativo](https://code.claude.com/docs/en/sandboxing).

## Contratos da fase

**Sem interferência.** Cota, crédito, falha, pausa ou versão de um projeto não mudam a execução de outro. A única espera comum é a vez de rodar gates, porque a CPU é da máquina.

**Uma instalação, várias versões.** A pessoa vê um comando, `flexus`. As versões que ele guarda são detalhe interno. Um ciclo termina na versão em que começou.

**Compatibilidade.** Uma versão nova lê estado, eventos e configuração da anterior. Uma versão antiga recusa, com o comando de atualização, o projeto que exige uma mais nova.

**Uma só linguagem visual no painel.** T092, T093 e T094 usam as [cores e peças comuns](../design/painel/README.md#tema-e-peças) e funcionam nos temas claro e escuro. Nenhuma tela define cor própria.

**Nada na pasta de projetos.** O Flexus só escreve ao lado de um projeto se uma pessoa pedir.

## Conclusão da fase

1. Três projetos executam ao mesmo tempo, e a falta de cota ou de crédito em um não para os outros.
2. A pasta de projetos tem só `flexus` e os próprios projetos, e uma promoção não cria outra pasta nela.
3. Outra pessoa instala o Flexus e roda um ciclo, em macOS e em WSL2, seguindo só o guia.
4. Abrir o painel várias vezes deixa um só processo.

Trocar o comando em cada projeto existente e apagar as versões antigas são passos de uma pessoa, depois da promoção de T088.

## T085

**Projetos sem interferência.** Substitui dois aceites de [T078](fase-m-simultaneidade.md#t078): o máximo padrão de 2 execuções e a espera das outras execuções da conta quando uma encontra a cota esgotada.

| Aceite | Verificação |
| --- | --- |
| Uma cota esgotada para só a execução que recebeu a recusa. As outras seguem e só esperam se receberem a própria recusa. | Dois projetos na mesma conta, com a recusa em um. |
| Sem configuração, não há máximo de execuções simultâneas. Uma pessoa ainda pode definir um. | Três projetos ao mesmo tempo, sem e com máximo. |
| As rodadas de gates continuam uma por vez por padrão. | Suíte de T078 sobre gates. |
| Um registro de cota gravado por uma versão anterior não para nenhuma execução. | Registro no formato atual, com fim no futuro. |
| Cada execução em espera de cota retoma sozinha, sem depender de outra. | `tick` com duas esperas de horários diferentes. |

- **Documentação.** ADR que substitui parte do 0036, configuração e dogfooding.
- **Fora do escopo.** Prever a cota restante e escolher as tarefas do mesmo projeto que rodam juntas (T081).

## T086

**Modelo fora do plano.** Falta de crédito para um modelo não é cota esgotada, e os defaults não dependem do Fable.

| Aceite | Verificação |
| --- | --- |
| A recusa por falta de crédito ou de acesso ao modelo tem causa própria. A tarefa para, pede a troca do modelo e não agenda retomada nem gasta tentativa. | Resposta real de 2026-12-25, sem dados da conta, como fixture. |
| Depois da troca em `flexus.yaml`, `--resume --accept-config` continua o papel pendente. | Ciclo simulado. |
| No Claude Code, `frontier` resolve para `claude-opus-5-6`. | Resolução dos aliases. |
| Sem agente próprio, o `critical` no Claude Code usa `claude-opus-5-5` com esforço `high` na primeira revisão e `claude-opus-5-6` com esforço `max` na segunda. As duas continuam com modelos diferentes. | Configuração mínima resolvida e recusa de modelos iguais. |
| Um projeto que declara a versão exata do Fable continua aceito. | Configuração com versão exata. |

- **Documentação.** Configuração, ADR e aliases do painel.
- **Fora do escopo.** Trocar de modelo sozinho e mudar os aliases do Codex.

## T087

**Pasta de dados do Flexus.** Versões, estado compartilhado e worktrees saem da pasta de projetos.

| Aceite | Verificação |
| --- | --- |
| Versões do runtime, limites, registro de projetos e worktrees de tarefas ficam em uma pasta por usuário, `~/.flexus` por padrão, com permissão só do dono. | Promoção e `run --worktree` sem pasta nova ao lado do projeto. |
| Um comando migra a instalação atual, mostra antes o que vai mover e pode ser repetido depois de uma interrupção. | Migração a partir do formato atual, interrompida em cada ponto. |
| A migração recusa começar com ciclo ativo e preserva execuções pausadas, que retomam depois. | Um caso ativo e um pausado. |
| O caminho antigo do runtime funciona até a pessoa trocar o comando dos projetos, e o agendador instalado não para. | Consumidor e agendador no caminho antigo depois da migração. |
| Uma versão sem registro de uso aparece como `uso desconhecido`, e a remoção exige confirmação. Hoje aparece como `sem uso`. | Versão anterior a T083. |

- **Restrições.** Nada é apagado sem comando de uma pessoa.
- **Documentação.** ADR que substitui a localização definida nos ADRs 0004, 0035 e 0038, e dogfooding.
- **Fora do escopo.** Comando `flexus` e número de versão.

## T088

**Comando `flexus` e versão mínima.** Uma instalação por máquina, usada por todos os projetos.

| Aceite | Verificação |
| --- | --- |
| Uma pessoa instala por um comando documentado, sem clonar o repositório ao lado do projeto. `flexus --version` informa a versão numerada. | Instalação em ambiente limpo a partir do pacote local. |
| `flexus run`, `status`, `pause`, `cancel` e os demais comandos funcionam de dentro de qualquer projeto. | Cada comando em um projeto de teste. |
| O projeto declara a versão mínima, por exemplo `flexus: ">=0.12"`, ou fixa uma. Sem versão fixa, roda a mais nova instalada. | Mínima atendida, mínima não atendida e fixa. |
| Uma instalação antiga recusa o projeto antes de abrir sessão e mostra o comando de atualização. | Projeto que exige versão futura. |
| Atualizar não interrompe um ciclo, e a retomada usa a versão em que ele começou. | Atualização durante um ciclo e com execução pausada. |
| Uma versão só é publicada depois dos gates da promoção. O campo `runtime` com commit continua aceito, com aviso. | Recusa sem gates e projeto no formato atual. |

- **Decisão em aberto.** Forma de instalar. Recomendação: pacote Python instalado com `uv tool install` a partir de uma tag do GitHub. Executável dentro de cada projeto foi descartado: exige um arquivo por sistema e atualização projeto a projeto.
- **Restrições.** Publicar tag ou pacote é push e depende de autorização. A tarefa entrega e testa o pacote local.
- **Documentação.** ADR, guia de instalação, guia de migração de um projeto e regra de numeração das versões.
- **Fora do escopo.** Atualização automática.

## T089

**Painel único.** Um só painel por máquina, sempre na versão atual.

| Aceite | Verificação |
| --- | --- |
| `flexus panel` abre o painel existente em vez de iniciar outro. | Duas aberturas, em sequência e ao mesmo tempo. |
| Um painel com código anterior ao da versão instalada é trocado, no mesmo endereço. | Abertura depois de uma atualização. |
| `flexus panel --stop` encerra o painel e as sessões que ele abriu. O registro de um processo que já morreu não impede abrir outro. | Encerramento durante uma conversa e depois de `SIGKILL`. |
| Só é encerrado um processo confirmado como painel do Flexus. | PID reaproveitado por outro programa. |
| Os projetos registrados na máquina aparecem sem opção, inclusive um criado com o painel aberto. Uma pessoa pode ocultar um projeto. | Projeto novo durante a leitura e projeto oculto. |

- **Restrições.** Continua só em `127.0.0.1`, com ações e assistente desligados por padrão. Um painel aberto com menos permissões não ganha outras sem uma pessoa pedir.
- **Documentação.** ADR 0032, guia do painel e dogfooding.

## T090

**Detalhes de cada etapa no custo por tarefa.** Explicar por que uma etapa custou o que custou, sem abrir sessão por sessão.

| Aceite | Verificação |
| --- | --- |
| O detalhe de cada etapa começa por modelo, esforço, custo e parte do custo da tarefa. | Tarefa com dois modelos no mesmo papel, separados. |
| Mostra a comparação com o custo mediano da mesma etapa nas entregas do mesmo workflow, só com amostra suficiente. | Com e sem o mínimo de amostra. |
| Mostra duração, número de sessões e quanto foi refeito, com o motivo: correção, recuperação, continuação ou recomeço. | Tarefa com correção e com retomada. |
| Mostra tokens de entrada e saída, parte lida do cache, chamadas ao modelo e pico de contexto. | Comparação com o relatório. |
| Nas revisões, mostra o resultado e o número de achados. | Revisão aprovada e com correção pedida. |
| A soma das etapas é igual ao custo da tarefa, e o que não foi medido aparece como tal, nunca como zero. | Sessão sem custo e sem tokens. |
| O resumo cabe no detalhe do gráfico, e o restante abre com um clique, com link para as sessões da etapa. Funciona com teclado, toque e tela estreita. | Interação nas três formas. |

- **Restrições.** Usa só o que o Runner já registra. Os cálculos ficam em `panel/costs.py`, com teste.
- **Fora do escopo.** Mudar os gráficos, que ficam para T092, e gravar dado novo.

## T091

**Flexus no Windows pelo WSL2.** Quem usa Windows roda os mesmos ciclos.

| Aceite | Verificação |
| --- | --- |
| A suíte e os gates passam em Linux. | Execução em Linux limpo. |
| Um diagnóstico diz o que falta antes do primeiro ciclo: WSL1, `bubblewrap` e `socat` ausentes, Git, CLI do harness e projeto em `/mnt/c`. | Um caso por falta. |
| O agendador funciona no WSL2, ou o Flexus avisa que a retomada automática está desligada. | Com e sem cron ou systemd. |
| Fora do WSL2, o Windows recebe uma mensagem com o caminho a seguir, e não um erro de importação. | Importação simulada sem `fcntl`. |
| O guia cobre da instalação do WSL2 ao painel aberto no navegador do Windows. | [AGUARDA_HUMANO] Uma pessoa segue o guia em um Windows real. |

- **Fora do escopo.** Windows nativo. O Flexus exige sandbox, e o Claude Code não o oferece ali. Rodar sem sandbox contraria a regra 9 das [especificações](README.md#regras-comuns). Rever se isso mudar.

## T092

**Diagramas no painel.** Workflows e tarefas como diagramas de caixas, conforme o [desenho](../design/painel/README.md): `Workflow`, `Paradas` e `Workflows`.

| Aceite | Verificação |
| --- | --- |
| Workflows mostra cada fluxo como diagrama, com papéis, agente de cada um, gates, correções e escalonamento. | Os três perfis e um projeto com agentes próprios. |
| A escolha de modelo e esforço parte da caixa da etapa e mantém o que T075 entregou, inclusive o aviso de revisões com o mesmo modelo. | Mudança preparada, descartada e recusada. |
| Status mostra o diagrama da tarefa atual, com a etapa em andamento, e permite ver as anteriores e as próximas. | Tarefa concluída, em andamento, com correção e a fazer. |
| Cada caixa mostra estado, tempo, custo e agente. Uma etapa repetida é uma só caixa, com o número de passagens, e o retorno para o Developer mostra as correções usadas e o limite. | Tarefa com correção e com recuperação. |
| Passar o mouse ou focar uma caixa mostra o resumo da etapa no próprio cartão. Clicar fixa a etapa e abre o detalhe da sessão, com todas as passagens. Esc fecha. | Mouse, teclado e toque. |
| Uma tarefa parada marca a caixa em que parou, com o motivo e o comando para continuar, e as outras caixas continuam abertas para consulta. Espera e pausa não aparecem como falha. | Falha repetida, Runner encerrado, pausa, cota e espera vencida. |
| Uma tarefa futura mostra só o que está previsto, sem parecer executada. | Tarefa com e sem perfil marcado. |
| As cores novas entram em `style.css` nos dois temas, e a caixa e o diagrama são peças comuns, usadas por Status e Workflows. | Nenhuma cor fixa nas seções, e contraste de texto de pelo menos 4,5 nos dois temas. |
| O diagrama tem alternativa em texto e funciona com teclado, em tela estreita e no tema escuro. | Leitor de tela, duas larguras e os dois temas. |

- **Restrições.** O diagrama vem dos papéis que a API devolve, e não de uma lista fixa. A etapa aberta sobrevive a uma nova leitura. A caixa de integração só aparece em execução com worktree.
- **Documentação.** Guia do painel e dogfooding.
- **Fora do escopo.** Várias execuções ao mesmo tempo, que são de T082.

## T093

**Comparar modelos.** Uma seção Comparar, com a aba Modelos, responde qual agente custa, demora e reprova menos em cada etapa. Hoje Custos só soma o gasto de cada modelo, sem separar a etapa, e a tabela de histórico em Workflows não mostra a variação. [Desenho](../design/painel/README.md): `CompararModelos`.

| Aceite | Verificação |
| --- | --- |
| Na etapa escolhida, cada modelo e esforço é uma linha, com um ponto por tarefa em custo, tempo de agente e pico de contexto. Os três gráficos usam a mesma ordem de linhas. | Etapa com três agentes. |
| A mediana e a frase de comparação só aparecem com a amostra mínima do painel, de 5 tarefas. Abaixo dela, os pontos continuam e a linha diz "amostra pequena". | Agentes com 4 e com 5 tarefas. |
| Uma tarefa que usou mais de um agente na mesma etapa fica fora das medianas e é informada à parte. | Correção feita por outro modelo. |
| Ao lado de cada agente aparecem as tarefas aprovadas na primeira revisão e as correções. | Totais iguais aos do relatório. |
| Passar o mouse ou focar um ponto destaca a mesma tarefa em todos os gráficos e mostra os valores. Clicar fixa. | Mouse, teclado e toque. |
| A evolução mostra a etapa tarefa a tarefa, em ordem, com a mediana das 5 últimas e o agente escolhido em destaque. | Troca de medida e de agente. |
| O ponto e os eixos são peças comuns de `charts.js`, e a tela funciona nos temas claro e escuro. | Os dois temas e contraste. |
| Há filtro por workflow. Entrega e experimento nunca se misturam, e o que não foi medido fica fora do gráfico e é contado. | Sessão sem custo e projeto com experimento. |

- **Restrições.** Os cálculos ficam em um módulo próprio de `panel/`, com teste, a partir dos registros que já existem. A tela diz que tarefas diferentes não provam que um modelo é melhor. A cor não é o único sinal, e não repete o significado das cores dos papéis.
- **Documentação.** Guia do painel e dogfooding.
- **Fora do escopo.** Recomendar um modelo e prever custo.

## T094

**Comparar tarefas.** A aba Tarefas mostra quais entregas fogem do comum e explica a diferença entre duas. Substitui as barras de "Custo por tarefa". [Desenho](../design/painel/README.md): `CompararTarefas`.

| Aceite | Verificação |
| --- | --- |
| Um gráfico de dispersão põe cada tarefa por tempo de agente e custo, com o workflow distinguido pela forma. | Os três workflows. |
| Escolher duas tarefas mostra a diferença por etapa em custo, tempo ou contexto, com o agente de cada uma e a etapa que mais pesou na diferença. | Tarefas com etapas e agentes diferentes. |
| Uma etapa que só uma das tarefas tem aparece como inexistente, e não como zero. | Leve contra Padrão. |
| Um mapa de calor, em tabela, mostra tarefa por etapa, com o valor escrito em cada célula, o total e as correções. A etapa abre os detalhes de T090. | Soma das etapas igual ao custo da tarefa. |
| O mapa de calor é uma peça comum, com escala e texto legíveis nos temas claro e escuro. | Os dois temas e contraste em cada nível. |
| O endereço guarda as duas tarefas e a medida. | Recarga e retorno pelo navegador. |
| Custos deixa de repetir o gráfico por tarefa e leva a esta aba. Composição do custo, retrabalho e custo por workflow continuam lá. | Navegação entre as seções. |

- **Restrições.** As de T093. Com dezenas de tarefas, o mapa mostra as recentes primeiro e permite ver todas.
- **Documentação.** Guia do painel e dogfooding.
- **Fora do escopo.** Comparar mais de duas tarefas e tarefas de projetos diferentes.

## T100

**Conferência inicial visível.** O começo do ciclo aparece no painel e em `status` antes da primeira tarefa. Hoje os eventos dos gates iniciais ficam na memória até a primeira tarefa abrir. Em 2026-12-26, com um ciclo nessa fase, `status` mostrava a tarefa do ciclo anterior, e o painel não tinha o que ler. A fase leva cerca de 13 min no Flexus.

| Aceite | Verificação |
| --- | --- |
| O início do ciclo, com a fila de tarefas, e cada resultado dos gates iniciais são gravados assim que acontecem. | Leitura do registro por outro processo durante a rodada. |
| `status` e o painel mostram que o ciclo confere o projeto, qual tarefa vem em seguida, os gates que já terminaram, os que faltam, o tempo decorrido e o tempo usual, quando há histórico. A execução anterior não aparece como a atual. | Primeiro ciclo de um projeto e ciclo depois de outro concluído. |
| Esperar a vez dos gates aparece como espera, separada da conferência. | Dois projetos com uma só vez. |
| Um gate inicial reprovado mostra qual foi e que nenhuma tarefa começou. | Gate reprovado. |
| Uma interrupção nessa fase fica registrada como tal, sem tarefa, sessão, custo ou tentativa. | Sinal durante a rodada e processo morto. |
| No diagrama de T092, a conferência é uma caixa antes da primeira etapa da primeira tarefa, uma vez por ciclo. O tempo dela não entra no da tarefa. | Ciclo com duas tarefas. |
| Uma prévia continua sem gravar nada, e os registros anteriores continuam legíveis. | `--dry-run` e fixture do formato atual. |

- **Restrições.** O relatório, a calibração e a contagem de retomadas não contam um ciclo sem tarefa como execução.
- **Documentação.** Guia do painel, dogfooding e versão do formato de eventos, se mudar.
- **Fora do escopo.** Reduzir ou pular os gates iniciais.

## T101

**Conferência inicial sem repetição.** Um ciclo reaproveita os gates já aprovados quando, desde a aprovação, só mudaram documentos de planejamento. Estende a outro ciclo o que [T049](fase-k-eficiencia.md#t049) faz dentro da tarefa. Em 2026-12-26, um ciclo repetiu os 13 min de gates que a promoção tinha acabado de aprovar.

| Aceite | Verificação |
| --- | --- |
| No início do ciclo, um gate de comando reaproveita o último resultado se ele for `PASS`, com a mesma definição e o mesmo runtime, e se todo caminho alterado desde então estiver em uma lista fixa de documentos de planejamento. | Mudança só na lista, e uma mudança em código, teste, configuração e catálogo. |
| A lista só tem documentos que nenhum gate de comando lê. | Teste que falha se um deles passar a ser lido. |
| Vale o `PASS` de outra tarefa, de outro ciclo ou da promoção do mesmo commit. | Os três casos. |
| Árvore suja, histórico que não descende do commit aprovado, outra versão do Python, do Git ou do Node, registro ausente ou ilegível: tudo roda. | Um caso por condição. |
| O registro, o terminal e `status` dizem que o resultado foi reaproveitado e de qual commit. | Evento com `reused_from`. |

- **Restrições.** As de T049: nenhuma redução de cobertura, `FAIL` e `BLOCKED` nunca são reaproveitados, verificadores sem comando rodam sempre e a etapa `release` nunca reaproveita. Na dúvida, roda.
- **Documentação.** Padrões locais e dogfooding.
- **Fora do escopo.** Escolher gates pelos caminhos de código alterados e reaproveitar em projetos consumidores.

## T102

**Rodada de gates mais curta.** O gate `runner` sozinho dura a rodada inteira: 13 a 15 min nas três rodadas completas do ciclo de 2026-12-25, enquanto os outros terminam antes. Dividi-lo encurta todas as rodadas sem aumentar o número de rodadas simultâneas.

| Aceite | Verificação |
| --- | --- |
| O gate `runner` vira grupos independentes, com durações parecidas. | Duração de cada grupo na evidência. |
| Cada teste roda exatamente uma vez, e um arquivo novo que não entre em nenhum grupo reprova a rodada. | Comparação da lista de testes antes e depois, e arquivo fora dos grupos. |
| A rodada completa fica mais curta na mesma máquina. A evidência traz três medições antes e três depois, com a carga da máquina em cada uma. Sem ganho, a divisão não entra. | Medições na evidência. |
| Os grupos rodam ao mesmo tempo sem disputar arquivo, porta ou lock. | Três rodadas completas seguidas, sem falha. |

- **Restrições.** O ciclo usa o catálogo da versão ativa até a próxima promoção. Os testes continuam em `tests/runner` e o comando anterior do gate continua encontrando todos. O máximo de uma rodada por vez não muda.
- **Documentação.** Padrões locais e dogfooding.
- **Fora do escopo.** Remover testes, reduzir cobertura e permitir duas rodadas simultâneas.

## T103

**Retomada sem gates repetidos.** Estende a regra de [T101](#t101) à retomada e aos projetos consumidores. Num consumidor, um gate estourou 900 s três vezes seguidas antes da sessão, sobre um commit que já tinha sido aprovado.

| Aceite | Verificação |
| --- | --- |
| Antes da sessão, um gate de comando reaproveita o último `PASS` do mesmo commit, com a mesma definição e o mesmo runtime, mesmo que venha de outra tarefa, ciclo ou promoção. Vale para o Flexus e para consumidores, no início e na retomada. | Um caso por origem, nos dois tipos de projeto. |
| Num consumidor só vale o mesmo commit: a lista de documentos de T101 é do Flexus. | Consumidor com mudança só em documento: tudo roda. |
| Commit diferente, árvore suja, versão de ferramenta diferente ou registro ilegível: tudo roda. Um `FAIL` ou `BLOCKED` mais recente impede o reaproveitamento. | Um caso por condição. |
| Um gate que excede o tempo antes da sessão é repetido uma vez. O segundo excesso encerra o ciclo e conta no limite de retomadas. | Um e dois excessos. |
| Terminal, evento e `status` dizem o que foi reaproveitado, de qual commit, e o que foi repetido. | Os três lugares. |

- **Restrições.** As de T101, com a mesma função de decisão, sem uma segunda regra. Um excesso de tempo nunca vira `PASS`.
- **Fora do escopo.** Escolher gates pelos caminhos alterados e mudar o limite de tempo de um gate.

## T104

**Testes que não falham com a máquina ocupada.** Nas medições de T102, 4 de 7 rodadas falharam, todas em `worktrees-*` e por limites de 20 ou 25 s. Um ciclo parou nos gates iniciais por um teste que passou sozinho.

| Aceite | Verificação |
| --- | --- |
| Os testes de `tests/worktrees` esperam o evento que provam, com um limite só para detectar travamento. | Lista dos limites curtos antes e depois. |
| Um travamento real continua reprovando, com o nome do teste. | Processo que nunca responde. |
| Quando um gate reprova, o terminal mostra os testes que falharam, pela mesma leitura mascarada de T049, também nos gates iniciais. | Gate com teste que falha e segredo fictício na saída. |
| Os grupos `worktrees-*` passam com a máquina carregada. | Uma rodada desses grupos com carga artificial, com a carga registrada na evidência. |

- **Restrições.** Nenhum teste sai, nenhuma asserção enfraquece, e uma falha não é repetida até passar.
- **Fora do escopo.** Reduzir a duração dos testes, que é T105.

## T105

**Gates com menos chamadas ao Git.** Os gates do Flexus demoram mais que os de outros projetos porque os testes criam repositórios reais e abrem milhares de processos. Em `test_role_flow.py`, 13 testes abrem 2.898, que tomam 28,3 dos 31,1 s. Um teste de uso faz 645 chamadas ao Git, 100 delas `rev-parse HEAD`.

| Aceite | Verificação |
| --- | --- |
| O Runner não repete uma consulta ao Git quando nada pode ter mudado o resultado. | Contagem de processos antes e depois nos dois casos acima. |
| Depois de sessão, gate, commit ou troca de branch, a consulta é refeita. | Um caso por evento, com mudança externa entre duas consultas. |
| As conferências de segurança, como árvore limpa, HEAD e escopo, continuam lendo o Git no momento da decisão. | Alteração feita durante a sessão e durante o gate. |
| Os testes afetados ficam mais rápidos na mesma máquina. Sem ganho, a mudança não entra. | Duração dos módulos afetados antes e depois, sem rodadas completas repetidas. |

- **Restrições.** Os testes continuam com Git real, e nenhum sai.
- **Fora do escopo.** Rodar mais de uma rodada de gates ao mesmo tempo.

## T106

**Gates por dentro no painel.** Conforme o [desenho](../design/painel/README.md) `Gates`. Hoje o Runner registra a rodada aberta e o fim de cada gate, mas não o início de cada um.

| Aceite | Verificação |
| --- | --- |
| O Runner registra o início de cada gate, e os registros anteriores continuam legíveis. | Evento novo com versão de formato, e leitura das versões antigas. |
| Status mostra, na rodada aberta, os gates rodando com o tempo decorrido, os que esperam, os que passaram, os reaproveitados e os reprovados. | Rodada com gates em cada situação. |
| Um gate reprovado mostra os testes que falharam, só com os identificadores já mascarados. | Reprovação com segredo fictício. |
| A espera pela vez da máquina e a conferência inicial aparecem como tais, e não como gate rodando. | Os dois casos. |
| Sem medida anterior do mesmo gate, o painel não estima quanto falta. | Com e sem histórico. |
| O verde do painel passa a `--good: #4fb56a` e `--good-text: #28763d` no tema claro, e `#5cc474` e `#93dba4` no escuro. | Contraste dos textos de pelo menos 4,5 nos dois temas. |
| Um controle no menu escolhe o tema: Sistema, Claro ou Escuro. O padrão é Sistema, como hoje. A escolha vale para todas as telas, sem recarregar, e continua ao reabrir o painel no mesmo navegador. | As três opções com o sistema claro e escuro, reabertura, teclado e navegador sem armazenamento, em que a escolha dura até fechar a página. |

- **Restrições.** O painel só lê o que o Runner registra e não mostra saída bruta de comando.
- **Documentação.** Guia do painel e dogfooding.

## T107

**Ciclos anteriores em diagramas.** Conforme o desenho `Ciclos`.

| Aceite | Verificação |
| --- | --- |
| Cada ciclo anterior mostra as tarefas na ordem em que rodaram, com resultado, duração e custo. | Ciclo com tarefas concluídas, parada e não iniciada. |
| Abrir uma tarefa mostra o diagrama de T092, com correções, retomadas e as rodadas de gates de T106. | Tarefa com correção e com retomada. |
| Uma parada mostra a causa e onde aconteceu. Um ciclo retomado aparece ligado ao que continua. | Permissão, cota e queda do Runner. |
| Um ciclo de formato antigo mostra só o que foi registrado e diz o que falta. | Registros de versões anteriores. |

- **Restrições.** Usa as peças de T092, sem outro diagrama. O que não foi medido aparece como tal, nunca como zero.

## T108

**Andamento do projeto.** Seção nova, conforme o desenho `Andamento`, com o progresso de cada milestone do roadmap.

| Aceite | Verificação |
| --- | --- |
| Cada milestone mostra a porcentagem de tarefas `DONE` sobre o total, sem as adiadas, e o projeto mostra a soma. | Milestone vazio, parcial e completo, com uma tarefa adiada. |
| Aceite pendente e espera por uma pessoa aparecem separados da porcentagem. | Tarefa `DONE + ACEITE_PENDENTE` e tarefa com `[AGUARDA_HUMANO]`. |
| Abrir um milestone lista as tarefas, com a descrição simples e o estado. | Interação com mouse, teclado e toque. |
| Um projeto sem fases no roadmap mostra só o total. | Consumidor sem roadmap. |

- **Restrições.** A porcentagem conta tarefas, não esforço, e a tela diz isso. A leitura vem do backlog e do roadmap, sem dado novo.
- **Fora do escopo.** Prever data de conclusão.

## T109

**Seguir depois de uma recusa resolvida.** Hoje qualquer permissão recusada para o ciclo, mesmo quando a sessão resolve por um caminho permitido e entrega tudo. Em 2026-12-26 e 2026-12-27, o ciclo parou duas vezes assim: em T092, por um formato de `rm` que a própria checagem mandava reescrever, e em T081, por documentos gravados fora da sandbox sem necessidade. Pedido de uma pessoa em 2026-12-27.

| Aceite | Verificação |
| --- | --- |
| Depois de uma recusa automática, o agente pode tentar uma vez por um caminho permitido: dentro da sandbox, ou na forma que a própria checagem indica. | Instrução dos papéis e um caso de cada. |
| Com entrega completa e válida, o ciclo segue para os gates e a revisão. | Sessão com recusa e handoff válido. |
| O ciclo para e espera uma pessoa quando a entrega fica incompleta, quando uma pessoa recusou, ou quando a ação recusada envolve push, credencial, custo, rede ou escrita fora do projeto. | Um caso por condição. |
| Se o harness não informa o que foi recusado ou quem recusou, o ciclo para. | Recusa sem detalhe. |
| A revisão recebe cada recusa e confere que a ação recusada não foi feita por outro meio. Relatório e painel mostram as recusas resolvidas. | Prompt da revisão, relatório e painel. |

- **Restrições.** Nenhuma permissão nova. Repetir a mesma ação recusada, dividida ou por outra ferramenta, para o ciclo com causa `permission`. Comando e saída brutos não entram no registro.
- **Documentação.** ADR, porque a regra "uma recusa encerra a sessão" muda no `AGENTS.md`, no workflow e no dogfooding.

## T111

**Correção automática por padrão.** Uma entrega recusada por erro corrigível volta ao mesmo papel sem esperar uma pessoa. A opção `--recoveries` já existe, mas começa em 0. Em 2026-12-28, um ciclo parou duas vezes por isso. Uma pessoa escolheu 2 por tarefa.

| Aceite | Verificação |
| --- | --- |
| Sem opção, um ciclo novo autoriza 2 correções automáticas por tarefa, no Flexus e nos outros projetos. | Gate reprovado e declaração incompleta, com o ciclo seguindo. |
| `flexus.yaml` ajusta o número, inclusive 0, e `--recoveries` vale mais que o arquivo. | Um caso por origem. |
| O início do ciclo e a prévia mostram quantas há e de onde veio o número. | Saída dos dois. |
| A mesma falha repetida, permissão recusada e uso pago continuam parando o ciclo. | Um caso de cada. |
| Um ciclo registrado antes da mudança mantém o número que gravou. | Retomada de registro anterior. |

- **Restrições.** O teto continua 3. O campo novo só entra em um projeto depois que ele usar a versão que o aceita.
- **Documentação.** Configuração e dogfooding.

## T112

**Gates em lista e descrição da tarefa.** Conforme o [desenho](../design/painel/README.md) `GatesLista`, aprovado por uma pessoa em 2026-12-28.

| Aceite | Verificação |
| --- | --- |
| O detalhe da etapa mostra os gates em uma lista lateral com situação, nome e tempo. Os aprovados ficam recolhidos, e a lista rola sem mudar o resto da página. | Rodada com 20 gates. |
| Ao lado, o gate escolhido mostra a descrição, os testes que falharam e o tempo de costume. Abre no reprovado ou, sem reprovado, no que está rodando. | Rodada em cada situação. |
| Em tela estreita, o detalhe aparece abaixo do gate escolhido. | Larguras de 390 e 1280 px. |
| Cada gate pode ter no catálogo uma frase simples. Sem ela, o painel mostra só o comando. | Catálogo com e sem a frase. |
| O catálogo do Flexus traz as frases do desenho, e uma versão anterior que não conhece o campo não quebra em silêncio. | Catálogo e leitura pela versão anterior. |
| Em Status, um ícone ao lado do título mostra a descrição da tarefa, com milestone e dependências, ao passar o mouse, focar ou clicar. | Mouse, teclado e toque. |
| Em Ciclos, saem os links "Ciclo que este continua" e "Ciclo que continuou este". A caixa Retomada continua mostrando que o ciclo retomou outro. Decisão de uma pessoa em 2026-12-28, que substitui a ligação pedida em T107. | Ciclo retomado, sem os dois links. |

- **Restrições.** Um campo novo no catálogo só vale depois da promoção. Se o runtime ativo recusar o campo, as frases entram depois dela, e a evidência registra isso.
- **Fora do escopo.** As frases dos outros projetos, que entram quando eles usarem a versão nova.

## T121

**Tela Estatísticas.** O menu do projeto tem 12 itens, e 5 são telas de gráficos. Pedido de uma pessoa em 2026-12-28.

| Aceite | Verificação |
| --- | --- |
| O menu do projeto mostra Status, Ciclos, Tarefas, Assistente, Estatísticas, Andamento, Workflows e Configuração. | Projeto com e sem experimento. |
| Estatísticas tem um menu horizontal com Modelos, Tarefas, Custos, Desempenho e Qualidade, em um só nível. As abas internas de Comparar deixam de existir. | Cada aba, com mouse, teclado e toque. |
| A tela abre na última aba usada no mesmo navegador ou, sem ela, em Modelos. | Reabertura e navegador sem armazenamento. |
| Os endereços atuais dessas telas abrem a aba correspondente. | Um endereço antigo por tela, com e sem detalhe. |
| A tela Experimento e o atalho dela em Status saem do painel. O comando, os registros e a documentação do experimento continuam. | Projeto com experimento, e endereço antigo levando a Estatísticas. |
| Em tela estreita, o menu interno rola sem alargar a página. | Larguras de 390 e 1280 px. |

- **Restrições.** As execuções do experimento continuam fora dos gráficos do projeto. Um experimento em andamento continua aparecendo como ciclo em execução.
- **Documentação.** Guia do painel e dogfooding.

## T122

**Dividir o gate mais lento.** Os gates rodam juntos, e a rodada termina com o mais lento. Na rodada de T105, `worktrees-tick` levou 737 s de uma rodada de 12,3 min. O segundo, `worktrees-resumption`, levou 577 s.

| Aceite | Verificação |
| --- | --- |
| Os testes de `worktrees-tick` rodam em dois gates obrigatórios de duração parecida. | Duração de cada um na mesma máquina. |
| Nenhum teste sai, se repete ou muda de asserção. | Contagem e nomes antes e depois. |
| Um teste novo que não entre em nenhum dos dois é acusado. | Teste fora dos grupos. |
| A rodada completa fica mais rápida. Sem ganho, a mudança não entra. | Ao menos duas rodadas completas antes e depois, com a carga da máquina. |

- **Restrições.** O limite de gates simultâneos não muda. Um gate retirado do catálogo exige o que o catálogo já pede para isso.

## T123

**Comparar com e sem o Context Builder.** O pacote de contexto reduziu o custo em 21,9 % no [experimento](../adr/0027-decisao-do-experimento-de-contexto.md), e uma pessoa quer ver se isso aparece no uso normal. Hoje os eventos não dizem se uma sessão recebeu o pacote.

| Aceite | Verificação |
| --- | --- |
| Os eventos registram se a tarefa rodou com o pacote e a versão dele. Os registros anteriores continuam legíveis. | Evento novo com versão de formato, e leitura das versões antigas. |
| Uma tarefa anterior é classificada pelo estado gravado da execução. Sem estado, aparece como não informada, e nunca como sem pacote. | Um caso de cada. |
| Um filtro vale para todas as abas de Estatísticas: todas, com pacote e sem pacote. | Cada aba nas três opções. |
| Custos e Desempenho mostram os dois grupos lado a lado, com mediana e quantidade de tarefas. | Grupos com muitas, poucas e nenhuma tarefa. |
| Com menos de 5 tarefas em um grupo, a tela diz que a amostra é pequena e não mostra diferença percentual. | 4 e 5 tarefas. |
| Uma tarefa que mudou de condição no meio fica fora dos dois grupos. | Tarefa em dois ciclos com condições diferentes. |

- **Restrições.** A tela diz que as tarefas dos dois grupos são diferentes e que modelo e versão também mudaram no período. As execuções do experimento ficam fora.

## T124

**Context Builder por padrão.** O [ADR 0027](../adr/0027-decisao-do-experimento-de-contexto.md) decidiu que o pacote de contexto vira padrão e deixou a mudança para uma tarefa nova. Sem ela, o pacote depende de `--context-builder` em cada ciclo, e os ciclos do Flexus desde 2026-12-26 rodaram sem ele. Pedido de uma pessoa em 2026-12-28.

| Aceite | Verificação |
| --- | --- |
| Sem opção, um ciclo novo usa o pacote, no Flexus e nos outros projetos. | Prompt de cada papel nos dois casos. |
| `flexus.yaml` desliga o pacote no projeto, e uma opção do comando vale mais que o arquivo, para ligar e para desligar. | Um caso por origem. |
| O início do ciclo e a prévia mostram se o pacote está ligado e de onde veio a escolha. | Saída dos dois. |
| Um ciclo registrado antes da mudança continua na condição que gravou. | Retomada com e sem o pacote. |
| O experimento continua comparando sem e com o pacote. | Condições A e B. |
| `--previous-attempts` continua exigindo autorização explícita. | Ciclo sem a opção. |

- **Restrições.** O limite do pacote e as regras obrigatórias não mudam. O campo novo só entra em um projeto depois que ele usar a versão que o aceita. Acompanhar as causas de parada citadas no ADR 0027.
- **Documentação.** Configuração, dogfooding e nota no ADR 0027.

## T125

**Não repetir gates aprovados durante a espera.** Só uma rodada de gates roda por vez na máquina. `gates.execute` decide o que reaproveitar antes de esperar a vez. No ciclo de T111 e T113, em 2026-12-28, as duas execuções partiram do mesmo commit, e a segunda esperou a primeira terminar sem poder usar os resultados dela. Pedido de uma pessoa em 2026-12-29.

| Aceite | Verificação |
| --- | --- |
| Quando a vez chega, o reaproveitamento é decidido de novo. Um gate aprovado no mesmo commit durante a espera não roda. | Duas execuções no mesmo commit, com a contagem de comandos executados. |
| Uma reprovação ocorrida durante a espera não é escondida por uma aprovação anterior. | Gate que passa e depois reprova no mesmo commit. |
| As condições para aceitar um resultado continuam as mesmas. | Commit, definição do gate e ambiente diferentes rodam de novo. |
| O painel e os eventos mostram quais gates foram reaproveitados e de qual commit. | Eventos da segunda execução e tela da rodada. |
| Vale para qualquer número de execuções à espera. | Três execuções no mesmo commit. |

- **Restrições.** O limite de uma rodada por vez não muda. A rodada do RED continua sem reaproveitamento.
- **Documentação.** Dogfooding.

## T126

**Contar só a leitura realmente repetida.** `telemetry.repeated_reads` compara o caminho e a versão do arquivo, sem olhar as linhas. Quem lê um arquivo grande em partes aparece como se o relesse a cada parte. No developer de T115, em 2026-12-29, o painel mostrou 11 leituras e 9 repetidas de `scripts/flexus-worktree.py`. Pelas linhas, só 11 das 1.231 lidas antes da primeira edição eram repetidas. Pedido de uma pessoa em 2026-12-29.

| Aceite | Verificação |
| --- | --- |
| Uma leitura conta como repetida só quando alguma linha dela já foi lida na mesma versão do arquivo. | Trechos separados, sobrepostos e iguais, e arquivo alterado entre duas leituras. |
| O registro guarda as linhas de cada leitura, tanto da ferramenta de leitura quanto de comandos como `sed -n`, `head` e `cat`. | Um caso por forma de leitura. |
| Uma leitura cujas linhas não podem ser determinadas não conta como repetida e aparece como não medida. | Comando com faixa que o Runner não sabe ler. |
| Uma execução antiga, sem linhas no registro, aparece como não medida, nunca como zero. | Registro anterior à mudança no relatório e no painel. |
| Painel, relatório e comparação do experimento usam a mesma contagem. | A mesma execução nos três. |
| O caso de T115 deixa de mostrar 9 repetidas. | Sequência de leituras equivalente à daquela sessão. |

- **Restrições.** O registro guarda números de linha, nunca o texto lido nem o comando. Registros antigos não são reescritos.
- **Documentação.** Dogfooding.

## T127

**Continuar depois de uma recusa.** O agente recebe o motivo, abandona a ação recusada e segue sem ela. A recusa vira um aviso para a revisão e para o painel, e não encerra o ciclo. Completa T109. Em 2026-12-29, o ciclo parou em T120 com a entrega completa. A checagem recusou um script, o agente rodou só a parte sem risco e terminou a tarefa. O Runner parou porque a ação recusada saiu como `unknown` e porque marcou uma repetição que não houve. Refeita sobre aquela sessão, a conferência conta como repetição 28 dos 50 comandos seguintes, inclusive um commit. A retomada abriu outra sessão do developer para uma entrega que já estava pronta. Pedido de uma pessoa em 2026-12-29.

| Aceite | Verificação |
| --- | --- |
| Uma recusa, sozinha, nunca para o ciclo, seja qual for a ação e quem recusou: checagem, regra ou hook. Com entrega completa e válida, o ciclo segue para os gates e a revisão. | Um caso por ação: `unknown`, push, credencial, custo, rede e escrita fora do projeto, com o de T120 e o da limpeza de temporários de T132. Um caso por quem recusou. |
| Com a entrega incompleta, vale a regra de entrega incompleta, e a recusa aparece como motivo provável. | Entrega sem handoff e com handoff inválido depois de uma recusa. |
| A revisão recebe a lista das recusas de todos os papéis da tarefa, com a ação, o motivo e a suspeita de repetição, e confere se o agente chegou ao mesmo resultado por outro meio. | Prompt da revisão, com recusa do planner, do tester e do developer. |
| Recusa que o agente aceitou não gera achado. Recusa contornada gera achado de segurança que bloqueia, e o developer desfaz o efeito e resolve a tarefa sem ele, dentro do limite normal de correções. | Um caso de cada, com a contagem de correções. |
| Quando o efeito não tem volta, como push ou envio de dados, o ciclo não para e a tarefa não volta ao developer por isso. A pessoa é notificada uma vez, e o aviso fica no painel e no relatório até ela marcar como visto. | Push contornado, com e sem notificação configurada. |
| Push, credencial, custo, rede e escrita fora do projeto aparecem em destaque no painel e no relatório, mesmo quando só foram barrados. | Tela da sessão e relatório. |
| Quando a ação não pode ser lida, a mensagem diz por quê, como caminho com variável, programa desconhecido ou comando complexo, e não só `unknown`. | Uma mensagem por motivo, sem o comando. |
| Quando o harness só informa quantas ações recusou, como o Codex, o ciclo também segue, e a revisão recebe a quantidade e o aviso de que falta o detalhe. | Sessão do Codex com recusa. |
| Quando uma pessoa autoriza a retomada e o handoff do papel já está em commit e é válido, o ciclo vai direto aos gates, sem sessão nova. | Retomada com handoff válido, inválido e ausente, com a contagem de sessões. |
| As instruções dos papéis dizem para abandonar a ação recusada, seguir com o resto e registrar no handoff o que deixou de ser feito. | Instruções dos papéis. |

- **Decisão.** A recusa vira aviso, e quem julga é a revisão. Aprovada por uma pessoa em 2027-01-01, no lugar da regra de T109 e de "Recusa sempre para", do ADR 0009. Em 851 sessões de quatro projetos, 8 tiveram recusa e as 8 pararam o ciclo. Nas seis que puderam ser lidas, nenhuma era maliciosa. A ação é barrada na hora pelo harness, e isso não muda.
- **Decisão.** A repetição deixa de parar o ciclo, porque a marcação errou em T120 e T132. Ela vira suspeita para a revisão conferir.
- **Decisão do plano.** Como a revisão diz que o efeito não tem volta, e qual evento das [notificações](../CONFIGURATION.md#notificações) de T029 leva esse aviso.
- **Limite.** A revisão só percebe o que deixou rastro na entrega, no Git ou no registro da sessão.
- **Restrições.** Nenhuma permissão nova, e a ação recusada nunca é executada pelo Runner. Comando e saída brutos não entram no registro.
- **Achados ligados.** `T109/9#R3` trata da mesma repetição falsa. `T109/9#R7`, `R9` e `R10` afetam a leitura do que foi recusado e precisam ser resolvidos ou respondidos aqui, porque a ação ilegível deixa de parar o ciclo.
- **Workflow.** `critical`, porque a tarefa afrouxa uma parada de segurança. Marcado por uma pessoa em 2027-01-01.
- **Documentação.** ADR, porque muda a decisão de T109.

## T136

**Retomada visível e sem gates repetidos.** Em 2026-12-31, a retomada de T132 passou 20 min nos gates enquanto o painel mostrava a parada anterior. Só documentos tinham mudado desde que o mesmo código passou nos gates de T135. Pedido de uma pessoa em 2026-12-31.

| Aceite | Verificação |
| --- | --- |
| A retomada grava seu início antes dos gates, e cada gate aparece quando começa e termina. | Eventos lidos durante a rodada. |
| Status e painel mostram a retomada em andamento, com os gates, e não a parada anterior. | Status e tela durante a rodada. |
| Se os gates reprovam ou o processo cai, a tarefa volta a aparecer parada, com o motivo novo, e pode ser retomada. | Gate reprovado e processo encerrado durante a rodada. |
| Na retomada, um gate aproveita um PASS de outra tarefa ou ciclo quando a definição e o ambiente são os mesmos e só mudaram documentos de planejamento e os registros da própria tarefa. | Retomada na primeira etapa, depois de uma tarefa aprovada. |
| Qualquer outra mudança desde aquele PASS faz o gate rodar. O último resultado precisa ser PASS. | Código, teste e especificação de gate alterados, e FAIL posterior ao PASS. |

- **Onde.** `_wider_passes`, em `runner/cycle/cycle_gates.py`, só aceita na retomada os resultados da própria tarefa. Em `runner/delivery/flow.py`, `_repeat_evidence` roda antes de `records.begin`.
- **Restrições.** Uma retomada recusada continua sem mudar o estado da tarefa. A entrega de um papel continua passando pelos gates dela.
- **Fora do escopo.** Aceitar a entrega de uma sessão com ação recusada, que é de T127.
- **Documentação.** Dogfooding, e ADR se a regra de reaproveitamento mudar.

## T137

**Painel rápido.** Em 2026-12-31, com 54 MB de registros e gates rodando, a tela Status levou de 5 a 14 s para responder. Fora do painel, o mesmo cálculo levou 1,2 s. Pedido de uma pessoa em 2026-12-31.

| Aceite | Verificação |
| --- | --- |
| Status responde em menos de 1 s com esse volume e com gates rodando. | Três medições com o Mac livre e três durante os gates, na evidência. |
| Sem mudança nos registros, uma nova leitura não refaz as contas. Com mudança, refaz só as da parte afetada. | Contagem de chamadas nos dois casos. |
| Uma tela lenta não faz as outras esperarem. | Duas leituras simultâneas, uma delas presa. |
| As telas mostram os mesmos dados de antes. | Testes atuais do painel, sem mudança em asserções. |

- **Causa medida.** `status`, em `panel/source.py`, percorre todos os eventos de novo para cada tarefa recente, por `opened_with` e `openings`. A página pede a tela a cada 10 s, e quase todas as respostas passam pelo mesmo lock. A leitura do disco não é o gargalo: os registros inteiros são lidos em cerca de 0,6 s, e só os alterados são relidos.
- **Decisão.** Os arquivos continuam sendo a fonte. Um índice em SQLite só entra se a meta não for atingida com os resultados guardados em memória, e exige nova decisão de uma pessoa.
- **Documentação.** Dogfooding, se o comportamento descrito mudar.

## T138

**Declarar muitos testes alterados.** Em 2026-12-31, T134 moveu os módulos do Runner e mudou o caminho dos imports em 84 testes existentes. O Runner exige um item por teste em `test_changes`, e o schema aceita 30. A entrega foi recusada pelo formato, e dividir não resolve: uma só pasta muda 45 testes. Pedido de uma pessoa em 2026-12-31.

| Aceite | Verificação |
| --- | --- |
| Developer e tester declaram até 200 testes alterados, um item por teste, com motivo. | Handoff com 31, 200 e 201 itens, e um ciclo com mais de 30 testes alterados. |
| A conferência continua exata: um teste alterado sem declaração, ou declarado sem mudança, é recusado. | Testes atuais, sem mudança em asserções, e um caso com mais de 30. |
| A revisão recebe e avalia a lista inteira. | Prompt da revisão com mais de 30 itens. |
| Os handoffs já gravados continuam válidos pela versão deles. | Testes atuais. |

- **Decisão.** Uma versão nova do schema do handoff, sem alterar as anteriores, como no [ADR 0021](../adr/0021-conhecimento-reutilizavel-no-handoff.md). Os outros limites de 30 ficam como estão.
- **Restrições.** O motivo por teste continua obrigatório. Nenhum teste alterado deixa de ser declarado.
- **Documentação.** Instruções do developer e do tester, dogfooding e ADR.

## T139

**Retomar depois de apagar um arquivo.** Em 2027-01-01, a cota acabou enquanto o developer de T121 trabalhava. Ele tinha apagado o arquivo da aba de experimento do painel. As outras mudanças foram gravadas um segundo antes da parada, mas um arquivo apagado não tem horário, e a retomada automática foi recusada. O ciclo ficou parado até uma pessoa confirmar. Pedido de uma pessoa em 2027-01-01.

| Aceite | Verificação |
| --- | --- |
| Um arquivo apagado pelo papel antes da parada não impede a retomada automática. | Parada por cota com um arquivo apagado, sozinho e junto de outras mudanças. |
| Um arquivo apagado depois da parada continua exigindo confirmação. | Apagamento depois da parada, com e sem outras mudanças. |
| Sem prova do momento, a retomada continua recusada, e a mensagem diz quais arquivos impedem e por quê. | Registro ausente ou incompleto. |
| Arquivo renomeado segue a mesma regra. | Renomeado antes e depois da parada. |

- **Decisão do plano.** Como provar o momento. Sugestão: registrar na parada a lista das mudanças locais e comparar na retomada. O horário da pasta sozinho não basta, porque outra mudança nela o altera.
- **Restrições.** O registro guarda caminhos e resumos, nunca conteúdo. Uma queda sem registro da parada continua como hoje.
- **Documentação.** Dogfooding.
