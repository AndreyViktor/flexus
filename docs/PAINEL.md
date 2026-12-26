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
| O que o agente fez nesta etapa? | Detalhe da sessão, em Status e em Tarefas |
| Para onde vai o dinheiro? O que dá para reduzir? | Custos |
| Por que demora? | Desempenho |
| O que as revisões mais reprovam? | Qualidade |
| Qual modelo usar em cada etapa? | Workflows |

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
| Status | `#status` | Progresso do backlog, atenção agora, ciclo ativo com fase, ritmo, custo e etapas, próxima tarefa, o que espera uma pessoa, ciclos anteriores |
| Tarefas | `#tarefas`, `#tarefas/T080` | Abertas e concluídas, com filtro. Na página da tarefa: resumo, dependências, problemas da revisão e linha do tempo de cada ciclo |
| Assistente | `#assistente` | Conversa sobre o projeto, desligada por padrão |
| Custos | `#custos` | Totais, custo por workflow, por tarefa, por tipo de token, do retrabalho e por modelo |
| Desempenho | `#desempenho` | Tempo de cada entrega, rodadas de gates, tempo de cada gate e contexto de cada papel |
| Qualidade | `#qualidade` | Aprovação na primeira revisão, categorias, origem e lista de problemas |
| Experimento | `#experimento` | Só aparece em projeto com experimento |
| Workflows | `#workflows` | Comparação dos três workflows em tabela, escolha de modelo por etapa e histórico de cada agente |
| Configuração | `#configuracao` | Valores do projeto, quem definiu cada um e gates |
| Runtime | `#runtime` | Versão ativa, responsabilidades, aliases e preços |
| Projetos | `#projetos` | Resumo de cada projeto, com dois ou mais, e como ocultar um |

**Detalhe da sessão.** Abre sob a etapa clicada, em Status e em Tarefas. Mostra custo, duração, entrega, crescimento do contexto, ferramentas e arquivos lidos. O endereço guarda a sessão aberta, então dá para voltar e compartilhar o link no mesmo computador. Esc fecha.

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
- **Temas.** Claro e escuro, pela preferência do sistema.
- **Tela estreita.** Abaixo de 760 px, o menu vai para o topo.
- **Cores.** Variáveis no início de `style.css`. Cada papel tem uma cor fixa, usada em todas as telas:

| Papel | Variável | Claro | Escuro |
| --- | --- | --- | --- |
| Planner | `--technical_planner` | `#257de0` | `#338ced` |
| Tester | `--tester` | `#f47230` | `#e76624` |
| Developer | `--developer` | `#00b894` | `#00a888` |
| Reviewer | `--reviewer` | `#f2a600` | `#d28e05` |
| Segundo reviewer | `--second_reviewer` | `#6a4ce2` | `#9887ef` |

- **Estado.** Sempre com ícone e texto, além da cor: `●` rodando, `✓` concluído, `✕` parou, `◌` pausado, `○` a fazer, `↺` pediu correção, `‖` parou sem falha.
- **Peças prontas.** `parts.js` tem cartão, tabela, estatísticas, aviso, etiqueta, dobra e comando com botão de copiar. `charts.js` tem barras horizontais, legenda e linha. `format.js` tem todos os nomes em português e a formatação de dinheiro, tempo e datas.

## Dados disponíveis

A página lê uma API local em JSON, a cada 10 s, ou a cada 60 s com a aba oculta. `{id}` vem de `/api/overview`.

| Endereço | Conteúdo |
| --- | --- |
| `/api/overview` | Projetos, versão do painel, ações permitidas e opções do assistente. A lista de projetos muda com o painel aberto, e a página recarrega quando `version` muda |
| `/api/projects` | Resumo de cada projeto |
| `/api/projects/{id}/status` | Ciclos recentes, etapas, alertas, próxima tarefa, fila e medianas |
| `/api/projects/{id}/tasks` e `/tasks/T080` | Backlog. Uma tarefa com dependências, dependentes, histórico e problemas |
| `/api/projects/{id}/sessions/{ciclo}/T080/{número}` | Detalhe de uma sessão |
| `/api/projects/{id}/costs`, `/performance`, `/quality`, `/experiment` | As telas de análise |
| `/api/projects/{id}/workflows` | Workflows resolvidos para o projeto, agentes, modelos, preços e histórico |
| `/api/projects/{id}/configuration`, `/flexus` | Configuração do projeto e regras do runtime |

## Pedidos em aberto

Pedidos da pessoa responsável em 2026-12-25. O [desenho](design/painel/README.md) já existe para os itens 1, 2 e 4.

### 1. Workflows como diagramas

Hoje a tela Workflows compara os três em uma tabela, e a sequência das etapas é uma lista. O pedido é mostrar cada workflow como um diagrama.

- Deve mostrar etapas, agente de cada uma (modelo e esforço), gates e o retorno da revisão para o Developer.
- Precisa diferenciar os três workflows de relance.
- A escolha de modelo por etapa continua existindo e pode partir do diagrama.
- **Dados:** prontos em `flows`, em `/workflows`: `roles`, `red`, `gates`, `corrections`, `recoveries`, `escalation` e `agents`.

### 2. Diagrama por tarefa em Status

Hoje o ciclo ativo mostra as sessões como uma fila de blocos, e as etapas futuras tracejadas. O pedido é usar o mesmo diagrama do workflow, preenchido com o que aconteceu, também nas tarefas anteriores e nas próximas.

| Tarefa | O diagrama mostra | Dados |
| --- | --- | --- |
| Atual | Etapas feitas, a etapa de agora e as que faltam, com tempo e custo | Prontos, em `cycles` e `execution`, em `/status` |
| Anteriores | O caminho percorrido, com correções e recuperações | Parciais: `/status` traz só os ciclos recentes. O histórico completo vem de `/tasks/T080`, uma tarefa por vez |
| Próximas | O caminho previsto e o agente de cada etapa | Combina `next` e `execution.queue`, em `/status`, com `flows`, em `/workflows` |

Uma etapa repetida precisa caber no diagrama sem esconder as passagens. Com o Flexus rodando várias tarefas do mesmo projeto ao mesmo tempo, a tela também terá mais de uma tarefa atual.

### 3. Detalhes de cada etapa no custo por tarefa

No gráfico "Custo por tarefa", o detalhe ao passar o mouse mostra só tarefa, papel e valor. Ele precisa responder por que a etapa custou aquilo.

| Nível | O que mostrar |
| --- | --- |
| Resumo, no detalhe do gráfico | Modelo, esforço, custo, parte do custo da tarefa e comparação com o usual da etapa |
| Completo, com um clique | Duração, sessões, quanto foi refeito e por quê, tokens de entrada e saída, parte lida do cache, chamadas, pico de contexto e, nas revisões, resultado e número de achados |

- **Dados:** o Runner já registra tudo por sessão, mas `/costs` agrupa a tarefa só por papel. É preciso ampliar `panel/costs.py`.
- A mesma etapa pode ter usado mais de um modelo e mais de uma sessão na mesma tarefa. O desenho precisa mostrar essa divisão.
- O detalhe hoje depende do mouse. Ele também precisa funcionar por teclado e em tela de toque.
- Um valor não medido aparece como não medido, nunca como zero.

### 4. Comparação entre modelos e entre tarefas

Os gráficos atuais são quase só barras somadas. O pedido é comparar modelos e tarefas com gráficos mais dinâmicos.

- **Modelos:** por etapa, um ponto por tarefa em custo, tempo e contexto, com mediana, aprovação e evolução. É a T093.
- **Tarefas:** dispersão de custo e tempo, diferença entre duas tarefas e mapa de calor por etapa. É a T094.
- **Dados:** já registrados por sessão. Falta agrupá-los por tarefa, etapa e agente em `panel/*.py`.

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
