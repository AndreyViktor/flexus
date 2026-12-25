# Fase L · Painel local

**Resultado.** Uma pessoa acompanha o ciclo e compara custo, tempo e modelos em uma página local, alimentada pela telemetria existente. Valem as [regras comuns](README.md#regras-comuns).

## Ponto de partida

- `runner.report` já calcula consumo, custo e qualidade por tarefa, papel e modelo. `status` mostra a execução registrada pela CLI.
- `status` lê `.git/flexus-state/current.json` e não mostra as execuções do experimento. Os eventos de `.git/flexus-runs` mostram.
- O fim de um ciclo só registra `finished` ou `stopped`. Espera, pausa e cancelamento estão no estado.
- O Runner grava os resultados de uma rodada juntos, no fim dela. Desde T072, a abertura e o fim de cada gate aparecem antes, como andamento provisório.
- O [PRD](../PRD.md) excluiu interface gráfica da primeira entrega. Em 2026-12-23, uma pessoa pediu o painel como ampliação posterior.

## Limites da fase

- O painel é outro leitor dos registros. Não cria banco, telemetria, controlador nem lock.
- `panel/` fica fora do runtime: o ciclo não o importa, e uma falha dele não afeta uma execução.
- O servidor atende só em `127.0.0.1` e recusa outro `Host`. Não carrega recurso externo.
- Consumo e custo vêm de `runner.report`, para que painel e relatório não divirjam. Valor ausente aparece como não informado, nunca como zero.

**Fora da fase.** Trocar o modelo de uma sessão aberta, acesso pela rede, exibir transcrições e avisar com a página fechada, que é de T029.

## T058

**Painel local de leitura.** Acompanhar e comparar sem interferir no ciclo.

| Aceite | Verificação |
| --- | --- |
| Mostra o ciclo em execução, inclusive o de experimento, com tarefa, papel atual, modelo, esforço, tokens, custo, tempo, contexto e gates. | Eventos e registros sintéticos de um ciclo aberto, um encerrado e um cujo processo não existe mais. |
| Um número de processo reutilizado não faz um ciclo antigo parecer ativo. | Processo iniciado depois do ciclo, no macOS. No Linux, o cálculo do início, com `/proc/stat` simulado. |
| Compara tarefas por papel em custo, tempo e tokens, e mostra a mediana por papel, modelo e esforço. Experimento e entrega ficam separados. Soma com sessão sem dado é identificada. | Totais iguais aos do relatório para a mesma entrada. |
| Ler não grava nada, e consultas sem mudança nos registros não refazem o relatório. | Árvore e diretório de registros iguais antes e depois. Contagem de chamadas ao relatório. |
| O servidor recusa outro `Host`, caminho desconhecido e método diferente de GET. | Requisições reais ao servidor local. |
| A suíte `tests/panel` é um gate obrigatório da etapa task. | Catálogo do dogfooding. |

- **Restrições.** Biblioteca padrão do Python e uma página sem etapa de build.
- **Documentação.** ADR da escolha e uso no guia de dogfooding.

## T059

**Qualidade e detalhe da tarefa.** Evitar que o custo seja lido sozinho.

| Aceite | Verificação |
| --- | --- |
| Cada grupo de papel, modelo e esforço traz aprovação na primeira revisão, correções e retrabalho do relatório, com o aviso de amostra insuficiente. | Valores iguais aos do relatório. |
| O detalhe da tarefa mostra, em ordem, sessões, gates, RED, correções, recuperações e esperas, com início e duração. | Tarefa com correção e espera de cota. |
| As execuções do experimento aparecem por condição, A ou B, sem indicar vencedor. A decisão continua em T037. | Registro com as duas condições. |

## T060

**Controles do ciclo.** Agir pelo painel com as mesmas regras da CLI.

| Aceite | Verificação |
| --- | --- |
| Pausar e cancelar chamam o comando do runtime promovido, com motivo no cancelamento e confirmação da pessoa. | Comando simulado que registra os argumentos. |
| Sem `--allow-actions`, o painel não oferece nem aceita as ações. | Pedido recusado no modo padrão. |
| A ação é recusada quando não há execução aberta, quando a tarefa mostrada não é a registrada e quando o ciclo é do experimento, cujo estado fica em outro clone. | Um caso por recusa, sem chamar o comando. |
| Todo POST exige origem local, token da página e JSON. | Um caso por item ausente. |

- **Fora do escopo.** Iniciar ou retomar um ciclo, que consome cota, e aceite humano.

## T062

**Painel em seções.** Dividir por assunto sem etapa de build.

| Aceite | Verificação |
| --- | --- |
| Cada seção tem endereço próprio, que sobrevive à recarga, e funciona em tela estreita e nos dois temas. | Renderização de todas as seções em 1200 px e 480 px, sem erro nem rolagem lateral. |
| A página não usa script nem estilo embutido, e o servidor só entrega arquivos de uma lista fechada. | Cabeçalho de política e pedido fora da lista. |
| A atualização periódica não apaga o que a pessoa está digitando, escolhendo ou lendo. | Interação em cada seção com formulário, com uma atualização no meio. |

## T063

**Status e backlog.**

| Aceite | Verificação |
| --- | --- |
| Separa o que pede atenção: falha que parou o ciclo, Runner ausente, espera de cota ou de provedor com o horário, pausa, cancelamento, sessão sem resposta, etapa bem acima do maior tempo que já levou, backlog que o Runner recusa, espera humana e aceite pendente. Só falha, Runner ausente e backlog recusado são críticos. | Um caso por aviso, com registros gravados pelas classes do Runner. |
| Mostra cada tarefa com título, estado e dependências que faltam. Indica a próxima pela fila do ciclo e, sem fila, pela regra do backlog. | Dependência técnica, comum e de aceite, com e sem ciclo aberto. |

## T064

**Custos.** Todos os valores vêm das sessões do relatório.

| Aceite | Verificação |
| --- | --- |
| Mostra custo por modelo e por tarefa e papel, com o mesmo filtro de finalidade. | Totais iguais entre as visões. |
| Diz se uma entrega típica está mais cara ou mais barata, sem depender de quantas tarefas rodaram. | Mediana das últimas dez concluídas contra as dez anteriores. |
| Mostra o que pesa no custo, por tipo de token, com a parcela do total que tem esse dado, e o que foi refeito, em correção e recuperação. | As partes somam o custo de cada sessão. |
| Mostra custo por mil linhas do relatório e a parcela da entrada lida do cache. | Valores do relatório, com amostra insuficiente identificada. |
| Sessão sem custo é contada e informada. | Registro do Codex. |

## T065

**Desempenho e qualidade.**

| Aceite | Verificação |
| --- | --- |
| Mostra o tempo de cada tarefa dividido em sessões, gates, RED e espera do Runner. | Valores iguais aos do relatório. |
| Mostra mediana, percentil 90 e reprovações de cada gate, e qual gate segura a rodada depois que os outros acabam. Resultado reaproveitado não entra. | Eventos sintéticos com reaproveitamento e com gates em paralelo. |
| Mostra contexto e saída de ferramentas por papel, e achados por categoria e origem, com o texto do problema. | Valores iguais aos do relatório. |

## T066

**Vários projetos.**

| Aceite | Verificação |
| --- | --- |
| `--project-dir` pode ser repetido, e cada projeto tem dados separados. Nomes iguais recebem identificadores diferentes. | Dois projetos de teste com o mesmo nome. |
| Um projeto ilegível mostra o erro e não derruba os demais. | Projeto com registro inválido. |
| Só projetos informados na linha de comando são lidos. | Identificador desconhecido recusado. |

## T067

**Workflows e configuração.** Escolher o modelo, a versão e o esforço de cada etapa.

| Aceite | Verificação |
| --- | --- |
| Workflows mostra as etapas de cada fluxo com alias, versão que vai rodar, esforço, preço e o que cada combinação já entregou. | Comparação com as fontes. |
| Cada etapa oferece as versões e os esforços que o harness aplica e mostra o custo de uma entrega típica com os mesmos tokens. | Catálogo do adaptador e soma dos registros. |
| A escolha gera a diferença de `flexus.yaml`, preservando comentários, e os comandos para aplicá-la. Nada é gravado. | Arquivo igual antes e depois. Comando executado como a pessoa o cola, em um repositório de teste, e aceito pelo Runner. Com o arquivo mudado ou outro arquivo no índice, o commit não leva nada além do que a página mostra. |
| Se o runtime promovido só aceita alias, a mudança usa o alias da mesma versão ou diz que falta uma promoção. | Runtime com e sem T069. |
| Valor fora do schema, ou que o harness trocaria em silêncio, é recusado. | Um caso por recusa. |

- **Decisão.** O painel só prepara a mudança. A pessoa faz o commit, e a troca vale na próxima sessão, conforme T017.
- **Fora do escopo.** Agente diferente em cada workflow, que é de [T075](#t075).

## T068

**Assistente.** Conversa que ajuda a pessoa sem agir no projeto.

| Aceite | Verificação |
| --- | --- |
| A skill é escolhida pelo texto, sem chamar modelo, aparece antes do envio e pode ser trocada. | Uma frase por skill e uma sem correspondência. |
| A skill recebe só os números do painel de que precisa, com limite de tamanho e separados do texto da pessoa, que decide se eles vão e vê o que foi enviado. | Um caso por skill e um acima do limite. |
| Sem `--enable-chat`, nenhuma chamada é possível. Com ele, só o envio da pessoa chama o modelo. | Pedido recusado no modo padrão. |
| A sessão só tem ferramentas de leitura, sem MCP, sem escrita, sem acesso a segredos e com teto de custo por mensagem. | Argumentos do comando e sonda com a CLI real e API simulada. |
| Resposta parcial, custo, erro e interrupção aparecem na conversa. O texto não é gravado pelo painel. | CLI simulada com sucesso, erro e interrupção. |

- **Limite.** O consumo do assistente não entra em `.git/flexus-runs` nem nos gráficos.
- **Pendente de pessoa.** A primeira chamada real, porque consome cota.

## T061

**Perfis no painel.** Mostrar os perfis da [fase J](fase-j-perfis.md) a partir dos dados de T038 a T042. Na página, eles se chamam workflows: Leve, Padrão e Crítico.

| Aceite | Verificação |
| --- | --- |
| Cada perfil mostra papéis em ordem, agente efetivo, exigência de RED, gates, limites e escalonamento, e diz se o projeto o ajustou. | Leitura dos dados versionados, sem cópia no painel, em projeto com e sem ajuste. |
| Cada tarefa mostra o perfil usado, a origem e o motivo. O que o ciclo registrou prevalece sobre o backlog. | Tarefa comum, `[TRIVIAL]` e `[FLUXO:critical]`, com e sem registro do ciclo. |
| Tarefas filtra por perfil, e Custos compara a entrega típica de cada um. A tendência do custo não muda só porque rodaram tarefas de outro perfil. | Entregas de perfis diferentes na mesma lista. |
| A segunda revisão aparece em todas as seções, com nome e cor próprios. Escalonamento aparece nas etapas da tarefa, com o agente original e o usado. | Fixture 0.9.0 e ciclo simulado em `critical`. |
| A mudança preparada avisa quando os dois revisores ficariam com o mesmo modelo, e não oferece comando para uma etapa que o runtime promovido não conhece. | Runtime de teste com o schema anterior e com o atual. |
| Com um runtime anterior aos perfis, o painel avisa que ele ignora a marca da tarefa. | Projeto com tarefa `[FLUXO:critical]` e runtime anterior. |
| Experimento mostra a decisão de `runner.experiment_report`, com redução, variação, qualidade e motivos. | Valores iguais aos do módulo. |

- **Fora do escopo.** Agentes diferentes por perfil, que são de [T075](#t075), e editar os outros campos do perfil.

## T071

**Revisão do painel.** Julgar cada função pela pergunta que ela responde e corrigir o que engana.

| Aceite | Verificação |
| --- | --- |
| Cada função tem utilidade, defeito encontrado, mudança e limite registrados. | [Evidência](../evidence/T071.md). |
| Cada sessão tem detalhe próprio, com contexto por resposta, ferramentas, leituras repetidas, tempo usual da mesma configuração e o que foi entregue. | Sessão encerrada, aberta e antiga, sem os campos novos. |
| Os números exibidos são iguais aos do relatório e aos registros brutos. | Testes contra o relatório e conta independente sobre os registros reais. |
| Os estados que o projeto real não tem agora também são conferidos na página. | Projetos descartáveis com registros das classes do Runner. |

- **Restrições.** Função sem uso claro sai. O que exige mudar o Runner vira tarefa.

## T072

**Gate em andamento.** Uma rodada mediana dura mais de 9 min, e até ela acabar ninguém sabe qual gate roda ou já reprovou. O Runner só informa os resultados depois de conferir que a rodada não alterou o projeto.

| Aceite | Verificação |
| --- | --- |
| O Runner registra a abertura da rodada, com etapa, commit e gates que vão rodar, sem os reaproveitados. A confirmação do RED também é registrada na abertura. | Ciclo simulado com gate lento, lido durante a rodada. |
| O fim de cada gate fica visível durante a rodada, identificado como provisório. O evento `gate` continua gravado só depois da conferência. | Rodada que altera o projeto: nenhum evento `gate`, e o provisório é descartado. |
| `status`, `status --follow` e o painel mostram os gates que faltam e há quanto tempo a rodada está aberta. | Leitura nos três durante a mesma rodada. |
| O relatório não muda, e os registros anteriores continuam lidos. | Fixtures de todas as versões. |

- **Onde muda.** `execute` em `runner/gates.py`, eventos em `runner/telemetry.py` e `runner/versions.py`, `runner/status.py` e `panel/live.py`.
- **Restrições.** Só vale depois de promovido. A falha provisória não encerra a rodada antes do fim.
- **Fora do escopo.** Saída dos gates e mudança na ordem ou no paralelismo.

## T073

**Ajustes do primeiro uso.** Corrigir o que atrapalhou a pessoa ao usar o painel em 2026-12-23.

| Aceite | Verificação |
| --- | --- |
| No assistente, a conversa rola sozinha e a caixa de mensagem fica fixa. A conversa acompanha o texto só quando a pessoa está no fim dela. | Resposta longa em duas larguras: posição da caixa igual do começo ao fim, e leitura no meio da conversa sem salto. |
| O detalhe do agente abre na própria página, abaixo das etapas, e fecha com outro clique na etapa, com **Fechar**, com Esc ou com o voltar do navegador. | Interação em Status e em Tarefas, com uma leitura periódica no meio e com o ciclo terminando com o detalhe aberto. |
| Nenhum gráfico depende de quantas tarefas rodaram no período. Custo por dia sai. | Leitura das seções e teste da tendência. |
| O menu separa o que é do projeto do que é do Flexus. Configuração mostra os valores do projeto, se cada um é dele ou padrão do Flexus e o que falta para o Runner aceitar um ciclo. Runtime mostra a versão que executa, aliases, preços e o que o Flexus fixa em qualquer projeto. | Projeto com e sem `flexus.yaml`. |
| No projeto Flexus, Runtime diz quantos commits e quais tarefas concluídas ainda não foram promovidos. | Repositório de teste com runtime no commit anterior. |
| Cada gate aparece como do projeto, do Flexus ou fora dos catálogos atuais, e o do projeto diz quando roda e se é obrigatório. | Eventos com um gate de cada tipo e catálogo com um gate só de diagnóstico. |
| Uma tarefa retomada em outro ciclo mostra em Status todas as etapas da entrega, com o tempo e o custo somados, sem as esperas. O cartão diz sempre o workflow. | Dois ciclos da mesma tentativa, com e sem o fim gravado, e comparação com o relatório nas entregas reais retomadas. |
| A lista de ciclos conta cada ciclo uma vez, com todas as tarefas dele. | Ciclo com mais de uma tarefa. |

- **Restrições.** Nenhuma seção nova sem pergunta própria. Os números continuam iguais aos do relatório.

## T075

**Agente por workflow no painel.** Escolher modelo, versão e esforço de cada etapa em cada workflow, sobre os agentes por perfil de [T070](fase-j-perfis.md#t070).

| Aceite | Verificação |
| --- | --- |
| Workflows mostra o agente efetivo de cada etapa nos três workflows, lado a lado, e diz se ele é próprio do workflow, do projeto ou padrão do Flexus. | Leitura igual à do Runner, em projeto com e sem `workflows.<perfil>.agents`, inclusive com o agente próprio incompleto. |
| A pessoa escolhe o agente de todos os workflows ou de um só, e pode voltar ao de todos. Escolhas em mais de um workflow viram uma mudança só. | Diferença gerada nas formas de YAML aceitas, com os comentários preservados, e commit aceito por `config_commit`. |
| A mudança preparada diz quais workflows mudam de fato, inclusive os que só herdam. | Mudança no agente de todos com um workflow que tem o próprio. |
| Com um runtime sem T070, o painel avisa antes da escolha e não oferece o comando, porque ele recusaria o arquivo inteiro. | Runtime de teste com o schema anterior. |
| São recusados, com o motivo, papel que o workflow não tem, esforço removido só no workflow e as duas revisões com o mesmo modelo. | Um caso por recusa ou aviso. |
| O efeito no custo aparece por workflow e só onde há entregas concluídas. | Parte de cada papel nas entregas daquele workflow. |

- **Restrições.** O painel continua sem gravar. A regra de herança é a do Flexus, sem cópia no painel.
- **Fora do escopo.** Mudar papéis, gates, limites e escalonamento pelo painel, e escolher `provider`.

## Conclusão da fase

T058 e T059 entregam acompanhamento e comparação, T062 a T067, as seções, e T071, a revisão delas. T061 e T075 acompanham os perfis da fase J. T060, T068 e T072 podem ser adiadas sem prejudicar as demais.
