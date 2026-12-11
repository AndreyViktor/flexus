# ADR 0003 · Contrato versionado de configuração

**Data:** 2026-12-11. **Estado:** aceito.

## Contexto

Flexus precisa inspecionar consumidores de forma previsível e testar a precedência de configurações antes de conectar harnesses, gates e transições. O piloto usa um artefato de paridade fixado e sua entrada deve continuar executando o Runner legado.

## Decisão

Declarar a versão 0.1.0 do contrato em JSON Schema e armazenar defaults junto ao Flexus. Usar o parser seguro de YAML com rejeição de chaves repetidas, âncoras e aliases e validar antes de combinar as fontes. Fazer detecção local com regras determinísticas e limitadas aos arquivos documentados. O override de inspeção permite informar somente a lista de perfis. Disponibilizar a resolução como módulo independente e CLI que imprime dados, preservando o Runner legado e sua suíte.

## Alternativas e consequências

Alterar a CLI legada já nesta tarefa acoplaria a definição do contrato à execução. Um parser manual exigiria reproduzir sintaxe YAML e validação de schema. Bibliotecas fixadas em um ambiente isolado mantêm a implementação verificável. Cada recurso que usar novos campos precisa ampliar o schema, incluir testes de compatibilidade e registrar a mudança de versão quando alterar o contrato.
