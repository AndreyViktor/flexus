# ADR 0002 · Governança do Runner

**Data:** 2026-12-11. **Estado:** aceito para as fases B–F.

## Contexto

Gates executados pelo mesmo agente que registra o resultado e relatos livres de progresso dificultam a verificação. Transportar o histórico integral entre sessões eleva exposição de dados e consumo de contexto.

## Decisão

Usar Runner determinístico e adaptadores de harness intercambiáveis, com sessões por tarefa e papel, modelo resolvido explicitamente e handoffs mínimos. Executor único registra gates de metodologia e consumidor. Revisão semântica fica independente do executor. Separar conclusão técnica e aceite manual. Tratar recuperação autorizada e repetição sem progresso com evidências e métricas, preservando os limites de autorização.

## Alternativas e consequências

Coordenação livre pelo supervisor ofereceria flexibilidade, com menos previsibilidade de transições. A máquina determinística exige schemas, estados e critérios explícitos. Pareceres semânticos e aceite de hardware ou UX permanecem responsabilidades do papel ou da pessoa apropriada. O Runner deve concluir e registrar Git somente após gates exigidos, usando o mecanismo normal de permissão.
