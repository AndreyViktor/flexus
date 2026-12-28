# Desenho do painel

Fontes do desenho iniciado em 2026-12-25 com o [guia do painel](../../PAINEL.md). São referência de estrutura, textos e interação, e não código para copiar. Os dados são inventados ou simulados.

| Arquivo | Tela | Tarefa | Situação |
| --- | --- | --- | --- |
| [Workflow](Workflow.dc.html) | Status, com o workflow de cada tarefa | T092 e T082 | Estilo aprovado por uma pessoa em 2026-12-25 |
| [Paradas](Paradas.dc.html) | Status, com tarefas paradas | T092 e T082 | Segue o estilo aprovado |
| [Workflows](Workflows.dc.html) | Workflows em diagrama | T092 | Segue o estilo aprovado |
| [CompararModelos](CompararModelos.dc.html) | Comparar, aba Modelos | T093 | Aprovado por uma pessoa em 2026-12-25 |
| [CompararTarefas](CompararTarefas.dc.html) | Comparar, aba Tarefas | T094 | Aprovado por uma pessoa em 2026-12-25 |
| [Roteiro](Roteiro.dc.html) | Roteiro | T098 | Aprovado por uma pessoa em 2026-12-26 |
| [PrecisaDeVoce](PrecisaDeVoce.dc.html) | Precisa de você | T099 | Aprovado por uma pessoa em 2026-12-26 |
| [Gates](Gates.dc.html) | Status, com a rodada de gates por dentro | T106 | Aprovado por uma pessoa em 2026-12-26 |
| [Ciclos](Ciclos.dc.html) | Ciclos anteriores em diagramas | T107 | Aprovado por uma pessoa em 2026-12-26 |
| [Andamento](Andamento.dc.html) | Andamento do projeto por milestone | T108 | Aprovado por uma pessoa em 2026-12-26 |
| [GatesLista](GatesLista.dc.html) | Gates em lista lateral e descrição da tarefa | T112 | Aprovado por uma pessoa em 2026-12-28 |

## Tema e peças

O painel implementado segue os temas claro e escuro do sistema, pelas variáveis de [style.css](../../../panel/static/style.css). Onde o desenho e o painel divergirem em fonte, espaço, borda ou altura de controle, vale o painel. O desenho decide estrutura, conteúdo e interação.

- **Cores existentes.** Os arquivos usam os mesmos nomes e valores: `--bg`, `--card`, `--ink`, `--soft`, `--line`, `--hover`, `--single`, `--good`, `--warning`, `--critical` e as cores dos papéis.
- **Cores novas.** `--mute` para pontos sem destaque, `--good-text`, `--warning-text`, `--critical-text` e `--accent-text` para texto de estado, e `--heat-1` a `--heat-6`, com `--heat-low` e `--heat-high`, para o mapa de calor e o texto sobre ele. Os valores dos dois temas estão no início de cada arquivo. Os textos têm contraste de pelo menos 4,5 em cada tema.
- **Verde mais claro.** Uma pessoa pediu em 2026-12-26 um tom menos forte. `Gates`, `Ciclos` e `Andamento` já usam `--good: #4fb56a` e `--good-text: #28763d` no tema claro, e `#5cc474` e `#93dba4` no escuro. T106 leva os valores ao painel. Os outros arquivos ainda trazem o verde anterior.
- **Escolha do tema.** Uma pessoa pediu em 2026-12-27 um controle com Sistema, Claro e Escuro. Fica no menu, entra com T106 e não tem desenho próprio: usa os controles que o painel já tem.
- **Peças comuns.** A caixa de etapa e o diagrama ficam em `parts.js`. O ponto, os eixos e o mapa de calor ficam em `charts.js`. Cada seção usa essas peças, sem cor nem estilo próprio.

Os arquivos dependem de um editor de desenho para abrir. Leia a marcação dentro de `<x-dc>` e a classe `Component`, que calcula os valores. O painel não os serve.
