# Fase L · Painel local

**Resultado.** Uma pessoa acompanha o ciclo e compara custo, tempo e modelos em uma página local, alimentada pela telemetria existente. Valem as [regras comuns](README.md#regras-comuns).

## Ponto de partida

- `runner.report` já calcula consumo, custo e qualidade por tarefa, papel e modelo. `status` mostra a execução registrada pela CLI.
- `status` lê `.git/flexus-state/current.json` e não mostra as execuções do experimento. Os eventos de `.git/flexus-runs` mostram.
- O [PRD](../PRD.md) excluiu interface gráfica da primeira entrega. Em 2026-12-23, uma pessoa pediu o painel como ampliação posterior.

## Limites da fase

- O painel é outro leitor dos registros. Não cria banco, telemetria, controlador nem lock.
- `panel/` fica fora do runtime: o ciclo não o importa, e uma falha dele não afeta uma execução.
- O servidor atende só em `127.0.0.1` e recusa outro `Host`. Não carrega recurso externo.
- Consumo e custo vêm de `runner.report`, para que painel e relatório não divirjam. Valor ausente aparece como não informado, nunca como zero.

**Fora da fase.** Trocar o modelo de uma sessão aberta, acesso pela rede, exibir transcrições e enviar avisos, que são de T029.

## T058

**Painel local de leitura.** Acompanhar e comparar sem interferir no ciclo.

| Aceite | Verificação |
| --- | --- |
| Mostra o ciclo em execução, inclusive o de experimento, com tarefa, papel atual, modelo, esforço, tokens, custo, tempo, contexto e gates. | Eventos e registros sintéticos de um ciclo aberto, um encerrado e um cujo processo não existe mais. |
| Um número de processo reutilizado não faz um ciclo antigo parecer ativo. | Processo iniciado depois do ciclo, no macOS e no Linux. |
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
| A atualização periódica não apaga o que a pessoa está digitando ou lendo. | Seções com formulário não são refeitas pela atualização. |

## T063

**Status e backlog.**

| Aceite | Verificação |
| --- | --- |
| Lista o que pede atenção: ciclo cujo processo sumiu, ciclo sem atividade há mais de 10 min, último ciclo parado, espera humana e aceite pendente. | Um caso por aviso. |
| Mostra cada tarefa com título, estado e dependências que faltam, e indica a próxima elegível pela regra do backlog. | Dependência técnica, comum e de aceite. |

## T064

**Custos.** Todos os valores vêm das sessões do relatório.

| Aceite | Verificação |
| --- | --- |
| Mostra custo por dia, por modelo e por tarefa e papel, com o mesmo filtro de finalidade. | Totais iguais entre as visões. |
| Mostra custo por mil linhas do relatório e a parcela da entrada lida do cache. | Valores do relatório, com amostra insuficiente identificada. |
| Sessão sem custo é contada e informada. | Registro do Codex. |

## T065

**Desempenho e qualidade.**

| Aceite | Verificação |
| --- | --- |
| Mostra o tempo de cada tarefa dividido em sessões, gates, RED e espera do Runner. | Valores iguais aos do relatório. |
| Mostra mediana, percentil 90 e reprovações de cada gate. Resultado reaproveitado não entra. | Eventos sintéticos com reaproveitamento. |
| Mostra contexto e saída de ferramentas por papel, e achados por categoria e origem. | Valores iguais aos do relatório. |

## T066

**Vários projetos.**

| Aceite | Verificação |
| --- | --- |
| `--project-dir` pode ser repetido, e cada projeto tem dados separados. Nomes iguais recebem identificadores diferentes. | Dois projetos de teste com o mesmo nome. |
| Um projeto ilegível mostra o erro e não derruba os demais. | Projeto com registro inválido. |
| Só projetos informados na linha de comando são lidos. | Identificador desconhecido recusado. |

## T067

**Configuração.**

| Aceite | Verificação |
| --- | --- |
| Mostra agentes efetivos, modelo de cada alias por harness, preços e gates, lidos das fontes do runtime. | Comparação com as fontes. |
| A troca de modelo ou esforço gera a diferença de `flexus.yaml`, preservando comentários, e os comandos para aplicá-la. Nada é gravado. | Arquivo igual antes e depois. Resultado aceito pelo validador. |
| Valor fora do schema é recusado. | Modelo e esforço desconhecidos. |

- **Decisão.** O painel só prepara a mudança. A pessoa faz o commit, e a troca vale na próxima sessão, conforme T017.

## T068

**Assistente.** Conversa que ajuda a pessoa sem agir no projeto.

| Aceite | Verificação |
| --- | --- |
| A skill é escolhida pelo texto, sem chamar modelo, aparece antes do envio e pode ser trocada. | Uma frase por skill e uma sem correspondência. |
| Sem `--enable-chat`, nenhuma chamada é possível. Com ele, só o envio da pessoa chama o modelo. | Pedido recusado no modo padrão. |
| A sessão só tem ferramentas de leitura, sem MCP, sem escrita e com teto de custo por mensagem. | Argumentos do comando simulado. |
| Resposta parcial, custo, erro e interrupção aparecem na conversa. O texto não é gravado pelo painel. | CLI simulada com sucesso, erro e interrupção. |

- **Limite.** O consumo do assistente não entra em `.git/flexus-runs` nem nos gráficos.
- **Pendente de pessoa.** A primeira chamada real, porque consome cota.

## T061

**Perfis no painel.** Mostrar os perfis da [fase J](fase-j-perfis.md) a partir dos dados de T038.

| Aceite | Verificação |
| --- | --- |
| Cada perfil mostra papéis em ordem, agente efetivo, exigência de RED, gates e limites. | Leitura dos dados versionados, sem cópia no painel. |
| Cada tarefa mostra o perfil usado e o motivo, e a comparação aceita filtro por perfil. | Tarefas de perfis diferentes. |

- **Fora do escopo.** Editar perfis pelo painel.

## Conclusão da fase

T058 e T059 entregam acompanhamento e comparação, e T062 a T067, as seções. T060, T061 e T068 podem ser adiadas sem prejudicar as demais. T061 espera T038 e T039.
