# Backlog Flexus

Os IDs são locais ao Flexus. Na fase A, o parser usa as três primeiras colunas e os marcadores descritos em [Workflow](WORKFLOW.md). As tarefas posteriores preservam este contrato até existir migração explícita.

| ID | Estado | Depende de | Entrega | Critério verificável |
| --- | --- | --- | --- | --- |
| T001 | DONE | — | A · formalização, extração e paridade do Runner | Origem e licença inventariadas. Python e testes preservados. Comparar CLI, seleção, dependências, aprovações, Git e esperas humanas, incluindo integração inicial opt-in com o consumidor. [Evidências](evidence/T001.md). |
| T002 | DONE | T001 | B · contrato e resolução de configuração | YAML mínimo, defaults versionados, detecção determinística de TS/React/Electron/Swift e overrides autorizados. Fixtures provam ordem, conflitos, schema estrito e erros de configuração. Templates de backlog, handoff e ADR documentam o contrato. 16 testes de configuração e 26 legados aprovados. [Evidências](evidence/T002.md). |
| T003 | TODO | T002 | B · adaptadores Codex e Claude Code | CLI simulada comprova sessão nova, cwd, permissões, eventos, métricas e erros. Harness explícito resolve default e aliases por papel, sem editar YAML ao trocar harness. Falhar para alias, flags ou capacidades indisponíveis. Smoke real depende de ambiente e autorização. |
| T004 | TODO | T003 | C · conclusão técnica e aceite manual | Dependências indicam evidência técnica ou manual. Testes provam que trabalho independente continua e que dependentes de aceite, permissão ou segurança continuam bloqueados. Migração mantém significado do backlog legado. |
| T005 | TODO | T003,T004 | C · catálogo e executor de gates | Gates de metodologia e produto compartilham executor em task/feature/release. Falha obrigatória, bloqueio ou evidência ausente impedem conclusão. Diagnóstico, aplicabilidade, exceções e deduplicação preservam verificações, inclusive as do verify legado. |
| T006 | TODO | T005 | D · papéis, TDD e revisão | Ensaiar plano, teste mínimo RED pela causa esperada, GREEN/regressão, revisão independente e correção dirigida. Handoffs validados, alteração de teste de aceite revisada, exceções justificadas e fluxo simplificado para tarefa trivial. |
| T007 | TODO | T006 | E · recuperação e observabilidade | Simular falha recuperável e loop sem progresso. Runner corrige a primeira dentro da autorização e para no segundo preservando estado. Evidenciar métricas por papel, logs sob demanda, proteção de dados e parada após recusa. |
| T008 | TODO | T007 | F · ampliar piloto no Meeting Copilot | Fixar versão e configurar o consumidor, executar gates reais do produto conforme aplicabilidade, verificar rollback, preparar checklist de release e comparar duração, tokens, repetição e intervenção com baseline equivalente. Aceite físico mantém evidência e autorizações próprias. |
| T009 | TODO | T008 | F · validar portabilidade no ZapBoy | Replicar workflow em outro stack sem exportar código ou invariantes do Meeting Copilot. Demonstrar seleção, gates, troca de harness e handoff a partir da configuração local. |

Um gate aplicável precisa de evidência para concluir a tarefa. Registre resultados e limites no backlog ou em evidência ligada pela linha e mantenha o [handoff](PROGRESS.md) curto.
