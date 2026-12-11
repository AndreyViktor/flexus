# Arquitetura do Flexus

## Fronteiras

| Flexus | Repositório consumidor |
| --- | --- |
| Runner determinístico, seleção, estados, sessões, Git, recuperação e eventos | Raiz de execução, autorização, árvore Git e tarefas reais |
| Metodologia, contratos de papéis, prompts e templates reutilizáveis | AGENTS.md, PRD, arquitetura, decisões, roadmap, backlog, handoff e aceite do produto |
| Perfis por stack, executor e catálogo de qualidade | Código, testes, comandos e evidências dos gates locais |
| Adaptadores de harness e schemas versionados | flexus.yaml, seleção de versão, overrides explícitos e checklist de release |

Na fase A, a única entrada executável é `scripts/run-codex-tasks.py` com a suite legada em `tests/runner/`. O supervisor chama a CLI com a raiz do consumidor. O Runner lê `docs/TASKS.md`, verifica bloqueios, seleciona uma tarefa e, fora de dry-run, valida Git e abre uma sessão Codex com entrada por stdin. O agente aplica regras locais, executa os gates e atualiza a tarefa. O Runner verifica a saída, o estado, o commit e a árvore limpa. O [inventário](EXTRACTION.md) detalha casos e limites.

A primeira parte da fase B expõe o [contrato de configuração](CONFIGURATION.md) no módulo `flexus_config`. Ele resolve defaults, perfis e overrides no checkout consumidor e pode ser chamado sem iniciar uma tarefa. A integração com adaptadores e execução segue a ordem do backlog.

## Fluxo alvo · fases B–F

```mermaid
flowchart TD
  S[Supervisor e pessoa aprovam requisitos] --> R[Runner resolve configuração e dependências]
  R --> P[Technical Planner]
  P --> T[Test Engineer e RED registrado]
  P -->|Exceção justificada| D[Developer]
  T --> D
  D --> G[Runner executa GREEN, regressão e gates]
  G -->|Falha recuperável| D
  G -->|Gates aprovados| V[Reviewer independente]
  V -->|Correção dirigida| D
  V --> C[Runner valida evidências e conclusão técnica]
  C --> F[Gates integrados da feature]
  F --> A[Release candidata e aceite humano]
  F --> R
```

- **Configuração** combina defaults versionados → perfis detectados por manifests, lockfiles, tsconfigs e Package.swift → overrides do projeto → parâmetros autorizados de execução. Validação de schema rejeita conflitos e reduções de controles obrigatórios fora da política. `provider: default` depende da identidade de harness explícita. O adaptador resolve modelo, sessão nova, cwd, aprovação, capacidades, eventos, métricas e erros. Ausência de suporte encerra a execução.
- **Papéis** recebem tarefa, responsabilidade, contratos, arquivos e evidências mínimas. Os handoffs estruturados referenciam artefatos duráveis. Runner valida estrutura e controla estado. Reviewer independente avalia o significado da evidência, suficiência e redundância dos testes.
- **Gates** declaram ID, escopo metodologia/projeto, etapa task/feature/release, aplicabilidade, comando ou verificador, modo diagnóstico/obrigatório, evidência, limites e política de exceção. O executor devolve PASS, FAIL, NOT_APPLICABLE ou BLOCKED com motivo. Promoção de gates locais e mudança de obrigatoriedade exigem revisão e versão.
- **Aceite** usa um eixo distinto dos estados técnicos. Dependências declaram conclusão técnica ou validação humana. Releases candidatas agrupam verificações manuais adiáveis. A publicação requer aceite pertinente e autorização.
- **Recuperação** usa falha, progresso, mudanças e tentativas para limitar repetição. O Runner preserva estado em erros reais de permissão/segurança, separa evidência sanitizada de logs sob demanda e mede por tarefa e papel.

Diretórios alvo conforme a necessidade: `runner/` para a máquina de estados, `providers/` para harnesses, `profiles/` para detecção e regras de stack, `quality-gates/` para a execução, `agents/` e `methodology/` para instruções, `templates/` e `schemas/` para contratos. A [sequência](ROADMAP.md) define quando cada limite passa a ser executável.
