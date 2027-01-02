# Roadmap Flexus

| Fase | Tarefas | Saída |
| --- | --- | --- |
| A | T001 | Baseline local com extração comprovada, práticas compartilhadas e entrada opt-in no piloto. |
| B · dogfooding | T010 | Runtime estável do Flexus em worktree, promoção validada e rollback. |
| B | T002–T003 | Contrato YAML, perfis determinísticos, adaptadores Codex/Claude Code e resolução de modelos. |
| C | T004–T005 | Estados de aceite e dependências tipadas, executor comum, gates de tarefa, feature e release. |
| D | T006 | Papéis, handoffs, TDD e revisão independente testados. |
| E | T007 | Recuperação autorizada, detecção de loops, eventos, logs sob demanda e métricas. |
| F | T008, T012 e T009 | Ensaio, configuração e checklist do piloto no Meeting Copilot (T008), execução real e comparação (T012) e validação de portabilidade no ZapBoy (T009). |

Cada fase depende da evidência de compatibilidade da anterior. O piloto começa em paralelo ao baseline após demonstrar paridade, com adoção dos novos recursos por versão. A comparação de execução no piloto requer tarefa elegível e autorização aplicável. Aceite físico e publicação seguem seus próprios critérios e permissões.

O [backlog](TASKS.md) contém dependências e aceites verificáveis.

## Fases G a L

| Fase | Marco | Tarefas | Saída |
| --- | --- | --- | --- |
| G | 1 · [Resiliência operacional](specs/fase-g-resiliencia.md) | T013 a T022, T043 e T084 | Estado persistente, declaração de testes por etapa, retomada por etapa, espera de cota e agendador determinístico. T017 e T022 ficam para depois da fase I. |
| H1 | 2 · [Linha de base de telemetria](specs/fase-h-telemetria.md#h1--linha-de-base) | T023 a T027 e T030 a T032 | Identidade da sessão, tokens por categoria, consumo incremental, contexto, uso de ferramentas, leituras repetidas, custo estimado, eventos essenciais, achados estruturados e relatório da linha de base. |
| I | 3 · [Engenharia de contexto](specs/fase-i-contexto.md) | T033 a T037, T047 e T048 | Protocolo do experimento, handoffs reutilizáveis, fatos do Runner, pacote por papel, validade do contexto, execução controlada e decisão com dados. |
| H2 | 4 · [Observabilidade avançada](specs/fase-h-telemetria.md#h2--observabilidade-avançada) | T028, T029 e T044 a T046 | Acompanhamento pela CLI, notificações, eventos detalhados, supervisão e relatório ampliado. |
| J | 5 · [Perfis de workflow](specs/fase-j-perfis.md) | T038 a T042, T069, T070, T074 e T076 | Versão exata do modelo, agentes por workflow, perfis declarativos, seleção auditável, verificação adicional e escalonamento. |
| K | [Eficiência do ciclo](specs/fase-k-eficiencia.md) | T049 a T057 | PROGRESS só com o que está em andamento, gates sem repetição e em paralelo, arquivos divididos por responsabilidade, correções de medição, compatibilidade de versões dos registros e arquivos do runtime derivados dos pacotes. |
| L | [Painel local](specs/fase-l-painel.md) | T058 a T068, T071 a T073 e T075 | Acompanhamento, comparação e escolha do modelo de cada etapa em uma página local, depois controles, assistente, perfis e gate em andamento. |
| M | [Execução simultânea](specs/fase-m-simultaneidade.md) | T077 a T083 | Runtime por versão, lock por projeto, limites de cota e CPU, tarefas em worktrees próprios, integração em série e seleção de tarefas sem correlação. |
| N | [Instalação única](specs/fase-n-instalacao.md) | T085 a T094, T100 a T112, T121 a T127 e T136 a T139 | Projetos sem interferência, comando `flexus` com versão mínima, dados fora da pasta de projetos, painel único, Windows pelo WSL2, diagramas e comparação de modelos e tarefas no painel, gates mais rápidos e estáveis, e andamento por milestone. |
| O | [Roteiros](specs/fase-o-roteiros.md) | T095 a T099 | Sequência autorizada de ciclos e promoções, ações pelo painel e uma lista única do que espera uma pessoa. |
| P | [Qualidade](specs/fase-p-qualidade.md) | T113 a T120 e T128 a T135 | Entrega conferida antes de encerrar, limites de complexidade e tamanho, mudanças que nenhum teste nota e divisão dos três maiores arquivos do Runner, sem ciclos novos de dependência, e Runner em pastas por assunto. |

Por decisão de uma pessoa em 2026-12-14, a prioridade é formar a linha de base de consumo, contexto e execução dos agentes, depois implementar as melhorias de contexto e usar os dados para comprovar se houve ganho. A observabilidade avançada vem depois. Por decisão de 2026-12-12, as fases G a J não esperam a conclusão de T008. Elas partem do código de T008 já presente em `main`. A conclusão do piloto no Meeting Copilot (T012) e T009 dependem dela e de suas próprias autorizações. Cada especificação define quando a fase está concluída.

### Ordem de execução

1. **H1:** T023, T024, T032, T026, T025, T027, T030 e T031.
2. **I:** T047, T033 e T034.
3. **K:** T051, T049, T050 e T052, por decisão de uma pessoa em 2026-12-16, com promoção ao final.
4. **I:** T035, T036 e T048.
5. **Experimento:** com o runtime promovido após T048 e o custo autorizado, uma pessoa executa as tarefas do protocolo de T047 nas condições A e B. Por decisão de uma pessoa em 2026-12-22, as tarefas são as do [ADR 0026](adr/0026-tarefas-do-experimento-de-contexto.md).
6. **Avaliação:** T056, por decisão de uma pessoa em 2026-12-21, porque o relatório do desenvolvimento precisa ler os registros reais, e T037. Com amostra insuficiente, o pacote continua desligado.
7. **Depois:** T057, T055, T053, T054, T017, T022 e H2.
8. **J:** T038 a T042, depois T069, T074 e T070, por pedido de uma pessoa em 2026-12-23.
9. **L:** T058 e T059 após T057. T062 a T067, T060, T068, T071 e T073 na ordem do backlog, T061 após T042, T075 após T070 e T072 no ciclo de T078.
10. **G, J e M:** T077 primeiro, com promoção, para que os projetos deixem de se bloquear. Depois T084 e T076, com promoção. Em seguida, num ciclo, T078, T083, T072 e T029, que não dependem entre si, e por fim T079 e T080. T081 e T082 vêm no item 11. Pedidos de uma pessoa em 2026-12-24.
11. **N, M e O:** T085 e T086, com promoção, para que um projeto deixe de parar outro. Depois, em um só ciclo e sem promoção, T102, T101, T087, T088, T089, T090, T092, T100, T093, T094, T081, T082 e T091. Em seguida T095, T096 e T097, com promoção, T098 e T099. A migração dos projetos vem depois da promoção. Pedidos de uma pessoa em 2026-12-25 e 2026-12-26. T110, a prova de T091 em Linux e em um Windows real, espera uma pessoa e não segura as demais. T106, T107, T108, T103, T109, T104 e T105, nessa ordem, rodam em um só ciclo antes de T095, com promoção no fim. Pedidos de uma pessoa em 2026-12-26 e 2026-12-27.
12. **N e P:** T111, T113, T114, T118, T115, T120, T116 e T117, nessa ordem. As refatorações rodam uma por vez. T112, T121, T122, T124, T125, T126, T127, T136, T137 e T139 entram em qualquer ponto, e T138 antes de T134, T123 depois de T121 e T119 depois de T114. Em seguida T128, com promoção antes e depois, T130, T129 e T131, nessa ordem. Por fim T135, T132, T133 e T134, nessa ordem. Pedidos de uma pessoa em 2026-12-28, 2026-12-29, 2026-12-30 e 2026-12-31.

A linha de base são as execuções feitas entre a promoção após T030 e a promoção após T048. A promoção após T052 corta esse período: antes dela os papéis leem o PROGRESS completo e os gates se repetem, depois não. Uma comparação entre tarefas dos dois lados deve considerar isso. Ela valida a telemetria e descreve o comportamento atual, mas não entra na amostra que comprova ganho. Essa amostra vem só do experimento, com as mesmas tarefas nas duas condições e configurações equivalentes. Enquanto T037 espera o experimento, o Runner pode avançar as tarefas seguintes, mas o runtime não é promovido até o fim do experimento.

```mermaid
flowchart LR
  T007 --> T013 --> T015 --> T016 --> T018
  T007 --> T014 --> T018
  T014 --> T043 --> T015
  T015 --> T017
  T015 --> T019
  T018 --> T020
  T018 --> T022
  T019 --> T020 --> T021
  T013 --> T023 --> T024 --> T026 --> T031
  T024 --> T032 --> T031
  T020 --> T025
  T023 --> T025 --> T031
  T019 --> T030
  T023 --> T030 --> T031
  T007 --> T027 --> T031
  T031 --> T047 --> T037
  T027 --> T033 --> T034 --> T035 --> T036 --> T048 --> T037
  T030 --> T048
  T025 --> T034
  T025 --> T044
  T024 --> T028
  T044 --> T028
  T044 --> T029
  T030 --> T045
  T031 --> T046
  T044 --> T046
  T045 --> T046
  T017 --> T069 --> T070
  T038 --> T070
  T069 --> T074
  T019 --> T038 --> T039 --> T040 --> T042
  T025 --> T039 --> T041 --> T042
  T031 --> T042
  T025 --> T049 --> T050 --> T052
  T050 --> T055
  T031 --> T053
  T024 --> T054
  T044 --> T056 --> T037 --> T057
  T026 --> T054
  T056 --> T058 --> T059
  T059 --> T062 --> T063 --> T060
  T017 --> T060
  T062 --> T064
  T062 --> T065
  T062 --> T066
  T062 --> T067
  T062 --> T068
  T060 & T063 & T064 & T065 & T066 & T067 & T068 & T069 --> T071 --> T073 --> T061
  T042 --> T061
  T061 & T070 --> T075
  T057 & T071 --> T072
```

### Promoções

Uma pessoa promove o runtime entre tarefas, com o HEAD limpo e aprovado. Até a promoção, o ciclo roda com a versão anterior, sem o recurso recém-entregue.

Desde a T095, a promoção autorizada antes, como passo de um [roteiro](DOGFOODING.md#roteiro-de-ciclos), também vale.

| Promover após | O que passa a valer |
| --- | --- |
| T008 | Uso no consumidor. |
| T016 | Retomada explícita e declaração de testes por etapa. Antes disso, execute uma ou duas tarefas por ciclo, porque uma interrupção ainda recomeça a tarefa. |
| T020 | Espera de cota e `tick`. Pré-requisito do aceite manual de T021. |
| T030 | Registro completo da linha de base, com parecer por critério. A partir daqui as execuções formam a linha de base com o contexto atual. |
| T031 | Relatório da linha de base. Não muda o que os papéis recebem. |
| T052 | PROGRESS enxuto, gates sem repetição e em paralelo e arquivos divididos. Corta a linha de base. Nenhuma outra promoção até T048. |
| T048 | Handoffs, fatos do Runner, pacote de contexto, ainda desligado, e execução controlada. Pré-requisito do experimento. |
| T074 | Versão exata do modelo em `flexus.yaml` (T069) e aliases na linha 5.6. Antes disso, o runtime recusa o arquivo que usa uma versão exata. |
| T070 | Agentes próprios em cada etapa de cada workflow. |
| T041 | Perfis e escalonamento. Necessário para coletar os dados de T042. |
