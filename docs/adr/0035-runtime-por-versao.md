# ADR 0035 · Versão do runtime por projeto e lock por projeto

**Data** 2026-12-24. **Estado** proposto. Substitui em parte os ADRs [0004](0004-runtime-dogfooding.md) e [0010](0010-execucao-em-consumidor.md). A declaração de versão do consumidor foi substituída em parte pelo ADR [0043](0043-comando-flexus-e-versao-minima.md).

## Contexto

Um só lock no repositório do Flexus serializava os ciclos de todos os projetos, e o consumidor precisava declarar a versão ativa. Um ciclo longo bloqueava os demais, e uma promoção interrompia todos os consumidores até alguém atualizar o campo.

## Decisão

- **Lock por projeto.** `flexus-runtime.lock` no diretório Git comum do projeto. No Flexus é o mesmo arquivo de antes, que continua excluindo promoção, rollback e o ciclo dele, porque os gates da promoção usam o checkout de desenvolvimento.
- **Um worktree por versão.** `flexus-runtime` continua sendo o ponto de entrada e o worktree da versão ativa. Consumidores, e a retomada do Flexus em outra versão, executam de `flexus-runtime-<12 primeiros do hash>`, criado sob demanda sob um segundo lock curto (`flexus-versions.lock`). Nenhum comando move nem conserta esse worktree.
- **Escolha da versão.** O controlador escolhe uma vez, já com o lock do projeto: a ativa para o Flexus, o campo `runtime` para o consumidor e `cycle.runtime` na retomada e no `tick`. Só commits com ref em `refs/flexus/validated` executam, e a instalação sob demanda não cria refs.
- **Versões anteriores.** `runner/runtime_compat.py` carrega o script da versão e troca só a localização do worktree e o caminho do lock. O código do ciclo continua sendo o dela.

## Alternativas e consequências

Retomar versões anteriores com o código novo misturaria gates e instruções de dois commits. Executar consumidores na versão ativa a partir de `flexus-runtime` deixaria uma promoção mudar o código no meio do ciclo.

Depois de um rollback para uma versão anterior a esta decisão, o controlador antigo não vê o lock dos consumidores: aguarde os ciclos deles antes. Os worktrees das versões ocupam disco até T083. Execuções simultâneas disputam CPU e cota até T078. Duas execuções no mesmo projeto continuam fora (T079).

**Atualização de T087.** A localização dos worktrees de versão mudou para a [pasta de dados do usuário](0042-pasta-de-dados-do-usuario.md).
