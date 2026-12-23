# Fase L · Painel local

**Resultado.** Uma pessoa acompanha o ciclo e compara custo, tempo e modelos em uma página local, alimentada pela telemetria existente. Valem as [regras comuns](README.md#regras-comuns).

## Ponto de partida

- `runner.report` já calcula consumo, custo e qualidade por tarefa, papel e modelo. `status` mostra a execução registrada pela CLI.
- `status` lê `.git/flexus-state/current.json` e não mostra as execuções do experimento. Os eventos de `.git/flexus-runs` mostram.
- O [PRD](../PRD.md) excluiu interface gráfica da primeira entrega. Em 2026-12-23, uma pessoa pediu o painel como ampliação posterior.
- Um protótipo de leitura está em `panel/`, com testes em `tests/panel/`. Uso: `python -m panel --project-dir .`.

## Limites da fase

- O painel é outro leitor dos registros. Não cria banco, telemetria, controlador nem lock.
- `panel/` fica fora do runtime: o ciclo não o importa, e uma falha dele não afeta uma execução.
- O servidor atende só em `127.0.0.1` e recusa outro `Host`. Não carrega recurso externo.
- Consumo e custo vêm de `runner.report`, para que painel e relatório não divirjam. Valor ausente aparece como não informado, nunca como zero.

**Fora da fase.** Trocar o modelo de uma sessão aberta, acesso pela rede, exibir transcrições e enviar avisos, que são de T029.

## T058

**Painel local de leitura.** Concluir o protótipo.

| Aceite | Verificação |
| --- | --- |
| Mostra o ciclo em execução, inclusive o de experimento, com tarefa, papel atual, modelo, esforço, tokens, custo, tempo, contexto e gates. | Eventos e registros sintéticos de um ciclo aberto, um encerrado e um cujo processo não existe mais. |
| Um número de processo reutilizado não faz um ciclo antigo parecer ativo. | Processo iniciado depois do ciclo, no macOS e no Linux. O protótipo cobre só o macOS. |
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
| Pausar e cancelar usam os pedidos existentes, com motivo no cancelamento e confirmação da pessoa. | Estado igual ao produzido pela CLI. |
| Trocar modelo ou esforço mostra a diferença em `flexus.yaml` e segue T017: vale na próxima sessão, com aceite registrado. A sessão aberta não muda. | Troca com ciclo pausado e recusa com sessão em andamento. |
| Ações exigem POST com token da página e origem local. O painel inicia em modo de leitura, e uma opção explícita habilita as ações. | Pedido de outra origem, sem token e em modo de leitura recusados. |
| Nenhuma ação dispensa gate, revisão, autorização de custo ou aceite humano. | Inventário das ações disponíveis. |

- **Decisão em aberto.** Se o painel faz o commit de `flexus.yaml` ou só prepara a mudança. Recomendação: preparar a mudança e o comando de retomada, e deixar o commit para a pessoa.

## T061

**Perfis no painel.** Mostrar os perfis da [fase J](fase-j-perfis.md) a partir dos dados de T038.

| Aceite | Verificação |
| --- | --- |
| Cada perfil mostra papéis em ordem, agente efetivo, exigência de RED, gates e limites. | Leitura dos dados versionados, sem cópia no painel. |
| Cada tarefa mostra o perfil usado e o motivo, e a comparação aceita filtro por perfil. | Tarefas de perfis diferentes. |

- **Fora do escopo.** Editar perfis pelo painel.

## Conclusão da fase

T058 e T059 entregam acompanhamento e comparação. T060 e T061 são independentes entre si e podem ser adiadas sem prejudicar as anteriores.
