# Fase O · roteiros e decisões pelo painel

**Resultado esperado.** Uma pessoa encadeia ciclos e promoções, autoriza uma vez e só volta quando houver uma decisão a tomar, sem precisar de um agente para vigiar o fim de cada ciclo. Pedido de uma pessoa em 2026-12-25.

## Ponto de partida

- Uma pessoa pede a um agente que espere o ciclo acabar, promova e inicie outro ciclo. Isso gasta cota e depende de uma sessão aberta.
- `tick` já retoma execuções em espera, sem LLM, mas não inicia ciclos nem promove.
- O painel só pausa e cancela. Iniciar, retomar e promover exigem o terminal.
- Usar outro agente em uma só tarefa exige alterar `flexus.yaml`, o que vale para todas.

## Contratos da fase

**O Runner executa, o painel edita.** O roteiro é um estado durável do Flexus. Fechar o painel ou o editor não o interrompe.

**A autorização vale para uma lista exata.** Ela cobre os passos, as tarefas e a ordem que a pessoa confirmou. Qualquer mudança exige outra autorização, e até lá vale a versão anterior. Commits locais estão incluídos. Push, deploy e uso além do plano ficam fora sempre.

**Falha para, espera não.** Uma tarefa sem aprovação, um gate reprovado, uma recusa ou uma pausa interrompe o roteiro naquele passo. Uma espera de cota ou de provider continua sozinha, dentro do limite de retomadas do ciclo.

**Sem LLM para decidir o próximo passo.** O roteiro é uma lista em série, sem condições nem ramos.

Duas regras mudam, com ADR em T095 e T096: "uma pessoa promove o runtime entre tarefas" passa a aceitar uma promoção autorizada antes, em um roteiro, e "o painel não decide" passa a significar que ele só age depois de uma confirmação que mostra o efeito.

## Conclusão da fase

1. Um roteiro com ciclo, promoção e outro ciclo termina sem agente nem painel aberto, atravessa uma espera de cota e usa a versão nova no segundo ciclo.
2. Uma pessoa inicia, retoma e promove pelo painel.
3. Uma tela mostra tudo o que espera uma decisão, em todos os projetos.

## T095

**Roteiro no Runner.** Um comando registra, autoriza, mostra e encerra uma sequência de passos do projeto. Tipos de passo: ciclo, com as tarefas; promoção, só no Flexus; e espera por uma pessoa.

| Aceite | Verificação |
| --- | --- |
| O roteiro é validado antes da autorização: ciclo sem tarefa, tarefa repetida ou concluída, dependência que não vem antes e promoção sem entrega nova são recusados com o passo e o motivo. | Um caso de cada recusa. |
| Mostrar o roteiro não inicia nada. A autorização registra a lista exata, e uma alteração sem nova autorização não muda o que é executado. | Alteração antes e depois de autorizar. |
| O passo seguinte começa quando o anterior termina bem. Se o processo morrer entre os dois, o `tick` continua sem repetir um passo concluído. | Processo encerrado em cada transição. |
| A promoção só começa se todas as tarefas dos ciclos anteriores estiverem aprovadas e o HEAD for o commit em que o último ciclo terminou, com a árvore limpa. Ela roda os gates de release. | Commit de fora entre os passos, árvore suja e gate reprovado. |
| Depois de promover, o passo seguinte roda em um processo da versão nova, que lê o roteiro gravado pela anterior. | Duas versões reais do runtime. |
| Uma falha, recusa, pausa ou cancelamento para o roteiro no passo e preserva o que foi entregue. Uma espera de cota não. | Um caso de cada. |
| Uma pessoa pode retomar do passo que parou, parar depois do passo atual ou encerrar. Encerrar não cancela o ciclo ativo sem pedido próprio. | Os três comandos durante um ciclo e entre passos. |
| O fim, a parada e a espera por uma pessoa usam as notificações existentes. | Comando simulado de notificação. |
| Há no máximo um roteiro aberto por projeto, e `run` avulso é recusado enquanto ele tiver passo em execução. | Segundo roteiro e `run` concorrente. |

- **Restrições.** O roteiro não guarda credencial, prompt nem saída de sessão. Os locks de ciclo e de promoção não mudam. O executor não herda opções de uso além do plano.
- **Documentação.** ADR, configuração, dogfooding e regra de promoção do roadmap.
- **Fora do escopo.** Condições, horário marcado, passos em paralelo, push, atualização da versão nos projetos (T088) e roteiro que envolva mais de um projeto.

## T096

**Ações pelo painel.** Iniciar um ciclo, retomar e promover, com prévia e confirmação. Um ciclo iniciado pelo painel é um roteiro de um passo.

| Aceite | Verificação |
| --- | --- |
| As tarefas a fazer aparecem agrupadas pela fase do backlog, com o objetivo dela, quantas faltam e quantas foram concluídas. Cada fase abre e fecha. | Backlog com três fases, uma concluída, e projeto sem fases. |
| Cada tarefa mostra o nome, uma descrição curta do que muda para quem usa, o workflow, as dependências e o custo típico. O código da tarefa fica em segundo plano. | Tarefa com e sem descrição. |
| A pessoa escolhe as tarefas no backlog e vê, antes de confirmar, a ordem, o workflow, os agentes, as dependências e o custo típico, ou "sem histórico". | Tarefas com e sem histórico. |
| Uma recusa do Runner aparece na prévia, com o motivo, e impede a confirmação. | Backlog inválido e dependência pendente. |
| Retomar mostra de onde a tarefa continua. Uma recusa mostra o comando ou a mudança necessária. | Espera, pausa e configuração alterada. |
| Promover mostra as tarefas ainda não promovidas e os gates que vai rodar. Só aparece no Flexus. | Projeto Flexus e consumidor. |
| O processo continua depois que o painel fecha, e um segundo clique não inicia outro. | Painel encerrado e dois pedidos simultâneos. |
| As ações ficam desligadas por padrão e usam as proteções de origem e token que já existem. | Pedido sem token, de outra origem e com a opção desligada. |

- **Restrições.** Fase e descrição vêm de `docs/TASKS.md`, sem LLM. A descrição curta é a primeira frase da coluna Descrição. O painel chama os comandos do runtime e não reproduz as validações deles.
- **Documentação.** ADR, princípio 6 do guia do painel e dogfooding.
- **Fora do escopo.** Push, edição do backlog e acesso por outra máquina.

## T097

**Agente só para uma tarefa.** Ao retomar, uma pessoa troca o modelo ou o esforço de um papel apenas naquela tarefa. Serve para sair de um modelo fora do plano ([T086](fase-n-instalacao.md#t086)) sem mudar o projeto.

| Aceite | Verificação |
| --- | --- |
| A troca vale para o papel e a tarefa indicados. As tarefas seguintes usam `flexus.yaml`, que não muda. | Duas tarefas no mesmo ciclo. |
| A troca passa pelas mesmas validações da configuração, inclusive modelos diferentes nas duas revisões e versão exata. | Um caso de cada recusa. |
| Etapas concluídas não se repetem, e a retomada automática preserva a troca. | Troca no segundo reviewer, seguida de espera de cota. |
| O registro e os relatórios mostram o agente usado e que ele foi trocado por uma pessoa. | Evento, status e relatório. |

- **Documentação.** Configuração e dogfooding.
- **Fora do escopo.** Troca automática de modelo.

## T098

**Editor de roteiros.** Uma tela mostra o roteiro como caixas em sequência e permite montá-lo. [Desenho](../design/painel/README.md): `Roteiro`.

| Aceite | Verificação |
| --- | --- |
| Cada passo mostra tipo, estado e custo real ou típico. Clicar ou focar abre as tarefas e o estado de cada uma. | Preparação, andamento, espera de cota e falha. |
| Escolher as tarefas de um ciclo usa a mesma lista por fase de T096. | Montagem com tarefas de duas fases. |
| Só passos que não começaram podem ser alterados, movidos ou removidos. | Tentativa em cada estado. |
| Uma alteração aparece como não autorizada, com o que está incluído e o que fica fora, e pode ser desfeita. | Alteração, desfazer e nova autorização. |
| Os problemas apontados pelo Runner aparecem com o número do passo e bloqueiam a autorização. | As recusas de T095. |
| A tela usa as peças do diagrama de T092 e funciona por teclado e nos temas claro e escuro. | Teclado, toque e contraste. |

- **Documentação.** Guia do painel e dogfooding.
- **Fora do escopo.** Modelos de roteiro salvos.

## T099

**Precisa de você.** Uma tela reúne as decisões pendentes de todos os projetos e deixa resolver ali. [Desenho](../design/painel/README.md): `PrecisaDeVoce`.

| Aceite | Verificação |
| --- | --- |
| Entram modelo fora do plano, falta de avanço, parada por falha, pausa, promoção recusada, espera por uma pessoa no roteiro e aceite manual. Cada item diz o motivo, desde quando e o que está preservado. | Um caso de cada, em dois projetos. |
| O que volta sozinho fica separado, com o horário, e não conta como decisão. | Espera de cota com e sem horário. |
| Cada item oferece só as ações que o Runner aceita naquele estado, com o efeito e o custo típico antes da confirmação. | Ações por estado. |
| Um item sai da lista quando o estado registrado muda, e não quando a pessoa clica. | Ação aceita e ação recusada. |
| Um projeto ilegível aparece como tal e não esconde os outros. | Registro corrompido em um de três projetos. |
| O menu mostra a quantidade de decisões em qualquer seção. | Zero, uma e várias. |

- **Restrições.** Investigar com o assistente segue as regras de T068: só lê e só chama o modelo quando a pessoa envia.
- **Documentação.** Guia do painel e dogfooding.
- **Fora do escopo.** Avisos fora do computador e aprovação automática de aceite manual.
