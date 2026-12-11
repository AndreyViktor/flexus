# ADR 0001 · Extração com paridade

**Data:** 2026-12-11. **Estado:** aceito.

## Contexto

O Runner do Meeting Copilot já controla seleção, sessões novas e integridade Git. Reestruturar simultaneamente execução, decisões e integração dificultaria atribuir qualquer desvio observado.

## Decisão

Criar Git local independente. Usar os mesmos caminhos e conteúdo para Python e testes na fase A. Reusar `--project-dir` como fronteira com o consumidor. Migrar configuração de caminhos e ferramentas, separação do adaptador e estrutura interna após a paridade. O consumidor mantém a entrada atual e oferece wrapper opt-in fixado ao artefato de paridade.

## Alternativas e consequências

Um fork completo vincularia o histórico e o código de produto. Uma reimplementação perderia a referência comportamental. A cópia reduz mudanças nesta fase, mantém os caminhos e limites legados e permite comparação direta. A evolução deverá rever impactos nesses limites com testes de compatibilidade.
