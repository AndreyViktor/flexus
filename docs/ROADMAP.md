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

## Fases G a J

| Fase | Marco | Tarefas | Saída |
| --- | --- | --- | --- |
| G | 1 · [Resiliência operacional](specs/fase-g-resiliencia.md) | T013 a T022 e T043 | Estado persistente, declaração de testes por etapa, retomada por etapa, espera de cota e agendador determinístico. |
| H | 2 · [Telemetria e supervisão](specs/fase-h-telemetria.md) | T023 a T031 | Métricas incrementais, eventos, custo estimado, qualidade da revisão, acompanhamento e relatórios. |
| I | 3 · [Engenharia de contexto](specs/fase-i-contexto.md) | T032 a T037 | Linha de base, handoffs reutilizáveis, pacote por papel e decisão com dados. |
| J | 4 · [Perfis de workflow](specs/fase-j-perfis.md) | T038 a T042 | Perfis declarativos, seleção auditável, verificação adicional e escalonamento. |

A prioridade é a retomada automática após o fim da cota: T013, T014, T043, T015, T016, T018, T019, T020 e T021, nesta ordem. T043 entra antes da retomada porque T015 precisa reconstruir o histórico de testes alterados. Por decisão de uma pessoa em 2026-12-12, as fases G a J não esperam T008, que está adiada. Elas partem do código de T008 já presente em `main`, ainda sem a segunda revisão. A conclusão do piloto no Meeting Copilot e T009 dependem dessa revisão e de suas próprias autorizações. Cada especificação define quando a fase está concluída.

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
  T020 --> T025
  T023 --> T025
  T024 --> T028
  T025 --> T028
  T025 --> T029
  T019 --> T030
  T023 --> T030 --> T031
  T025 --> T031
  T007 --> T027 --> T031
  T024 --> T032 --> T037
  T027 --> T033 --> T034 --> T035 --> T036 --> T037
  T025 --> T034
  T031 --> T037
  T019 --> T038 --> T039 --> T040 --> T042
  T025 --> T039 --> T041 --> T042
  T031 --> T042
```

### Promoções

Uma pessoa promove o runtime entre tarefas, com o HEAD limpo e aprovado. Até a promoção, o ciclo roda com a versão anterior, sem o recurso recém-entregue.

| Promover após | O que passa a valer |
| --- | --- |
| T008 | Uso no consumidor. |
| T016 | Retomada explícita e declaração de testes por etapa. Antes disso, execute uma ou duas tarefas por ciclo, porque uma interrupção ainda recomeça a tarefa. |
| T020 | Espera de cota e `tick`. Pré-requisito do aceite manual de T021. |
| T025 | Métricas incrementais e eventos. A partir daqui as execuções servem de dados para as fases seguintes. |
| T031 | Parecer por critério e relatório. |
| T036 | Pacote de contexto, ainda desligado. Necessário para coletar os dados de T037. |
| T041 | Perfis e escalonamento. Necessário para coletar os dados de T042. |
