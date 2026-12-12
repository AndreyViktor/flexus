# ADR 0011 · Estado persistente da execução

**Data** 2026-12-12. **Estado** aceito.

## Contexto

A posição de um ciclo existia só na memória do Runner. Depois de uma parada, sobravam commits, handoffs e métricas, e o fluxo recomeçava pelo plano. A [fase G](../specs/fase-g-resiliencia.md) precisa de um registro que sobreviva ao encerramento forçado, sem criar uma segunda fonte para o backlog.

## Decisão

**Local.** `.git/flexus-state/current.json`, no diretório Git comum do projeto alvo, ao lado de `flexus-runs`. Fica fora das árvores de trabalho, e cada consumidor guarda o próprio estado. O arquivo tem modo 0600, e o diretório, 0700.

**Confiança.** As sessões escrevem em `.git` e podem alterar o arquivo. Durante o ciclo, o Runner usa a cópia em memória e regrava o documento inteiro a cada transição. Entre ciclos, o estado só orienta: Git e gates comprovam o que foi aceito, e T015 confere tudo antes de retomar. Um arquivo ilegível, fora do schema ou de outra versão é recusado antes da primeira sessão e preservado.

**Conteúdo.** Commits, caminhos, nomes e valores de listas fechadas. O texto do RED, dos achados e dos motivos continua só nos handoffs commitados, para os quais o estado aponta. O ID da sessão do harness só entra em um formato restrito.

**Transições.** Cada gravação já traz a próxima etapa pendente. O aceite de um handoff, o RED ou os gates que o sustentam e a etapa seguinte entram juntos, então nenhuma interrupção deixa um papel aceito como pendente. Se as correções acabam, a etapa continua em `reviewer`, com o handoff dele aceito.

**Início adiado.** O estado muda somente quando uma tarefa vai abrir. Dry-run, opção inválida, recusa por `IN_PROGRESS` e ausência de tarefa elegível preservam o registro da interrupção anterior.

**Tentativas.** O estado anterior é arquivado como `TNNN-tentativa.json` por link físico antes da troca de `current.json`. O número seguinte vem dos arquivados. Uma falha entre os dois passos pode ser repetida sem pular número, e um arquivado com outro conteúdo nunca é substituído.

**Falha de gravação.** Para o ciclo. Se ocorrer durante o encerramento por outro erro, aparece como aviso, e o erro original prevalece.

**Versão.** O schema é estrito e identificado por `version`. O formato pode mudar sem migração até a primeira promoção que o inclua. Depois dela, uma mudança exige outra versão.

## Alternativas e consequências

Um diretório do usuário ficaria fora do alcance das sessões, mas separaria o estado do repositório e não dispensaria a conferência. Um registro por linhas, como o de métricas, exigiria reconstruir a posição e tratar a última linha incompleta. Guardar o estado no backlog misturaria planejamento e execução.

O Runner ainda não lê o estado para retomar. `SIGKILL` e `SIGTERM` deixam o documento em `running`. Com o lock livre, isso indica interrupção, e a interpretação cabe a T015 e T016.
