# ADR 0014 · Retomada por etapa

**Data** 2026-12-12. **Estado** aceito.

## Contexto

Uma interrupção deixava commits e handoffs aceitos, mas o fluxo recomeçava pelo plano. O [estado persistente](0011-estado-da-execucao.md) guarda a posição, e as sessões podem alterá-lo, porque escrevem em `.git`.

## Decisão

**Um só fluxo.** `run --resume` percorre `Flow` de novo. As etapas aceitas devolvem o handoff lido do Git, sem sessão, e só a etapa pendente abre uma. Ordem, achados e correções restantes saem dos handoffs. Antes de gravar, o Runner confere estado, projeto, branch, árvore limpa, runtime, agentes, encadeamento das etapas, handoffs e o escopo de cada commit não aceito. Uma recusa não altera o estado.

**Ponto de partida.** Commits de uma sessão sem resultado confirmado não são entrega, porque uma recusa de permissão pode ter passado sem registro. A nova sessão parte deles se cada um respeita o escopo do papel e tem o ID no título. A conferência é por commit, porque uma mudança desfeita depois some do diff total. Um merge conta o que traz ao primeiro pai.

**Evidência.** O RED é repetido se o HEAD é o commit do tester, e os gates, nos demais pontos, qualquer que seja o `approved_commit`. Não há repetição quando a entrega de tester ou developer ainda passará pelo RED ou pelos gates, nem quando o HEAD é um commit já validado que o estado não escolhe: o do runtime ou, no consumidor, o inicial do ciclo, conferido pela ref.

**Aceite das etapas.** Ao aceitar um handoff, o Runner grava `refs/flexus/accepted/Txxx/N-papel` no commit aceito e só depois o estado. Cada etapa registrada precisa dessa ref no commit exato, senão uma entrega recusada, ou o commit de outro papel, contaria como aceita. O estado também precisa trazer todas as refs da tarefa, porque um aceite omitido esconderia da revisão o teste que um commit posterior alterou. Se o Runner cair entre as duas gravações, a ref da última sessão está no HEAD e a etapa segue pendente no estado. A retomada completa o registro pela ref e abre o papel seguinte. Um estado rebobinado até esse ponto tem o mesmo desfecho. Uma tentativa nova apaga as refs da anterior.

**Aprovação.** Um parecer aprovado só vale no processo que o recebeu, por isso não tem ref de aceite. Depois da verificação final, o Runner grava `refs/flexus/completed/Txxx`. Sem essa ref no commit exato, a retomada abre outra revisão.

**Bases.** Antes de gravar o estado, o Runner grava `refs/flexus/cycle-base`, na primeira tarefa do ciclo, e `refs/flexus/task-base/Txxx`, em cada tarefa. Uma base diferente no estado é recusada. Assim ele não escolhe os gates de um consumidor, que continuam os do commit inicial do ciclo para a fila inteira, nem esconde da conferência de escopo os commits anteriores à base da tarefa.

**Custo e captura.** O estado não concede uso excedente nem logs. `--allow-overage` e `--logs` precisam ser repetidos na retomada. O uso excedente informado é gravado quando o evento chega, sem esperar o fim da sessão.

**Espera humana.** `BLOCKED` com `[AGUARDA_HUMANO]` segue para a verificação do ciclo sem sessão, porque não aprova nada. Nesse caminho, o estado só é adotado depois dos gates. Quando há papel a reabrir, o [ADR 0054](0054-retomada-adotada-antes-dos-gates.md) adota o estado antes de repetir a evidência.

## Alternativas e consequências

Um segundo fluxo para a retomada duplicaria as regras. Reconstruir a posição só pelo Git perderia fila, limites e recuperações. Comparar o catálogo do ciclo com o da tarefa, como previa o plano, recusava a retomada legítima depois que uma tarefa anterior alterava os gates. Verificar autorizações gravadas exigiria um segredo que as sessões não pudessem ler. Uma ref única para a base da tarefa seria trocada antes do estado, e uma queda entre as duas gravações impediria retomar a tarefa anterior. Uma ref só com o último commit aceito deixaria o estado mover o limite entre duas etapas anteriores. Reabrir o papel quando a ref está adiantada repetiria uma sessão já aceita, e um estado rebobinado poderia refazer uma revisão que pedia correção.

Limites:

- Quem escreve em `.git` pode forjar commits, refs e estado juntos. As conferências protegem contra um estado alterado sozinho.
- Um commit feito depois de uma queda entre a ref e o estado tira a ref do HEAD, e a retomada é recusada.
- Harness, seleção, fila, limite de tarefas e recuperações vêm do estado, como a [especificação](../specs/fase-g-resiliencia.md#t015) pede. Uma alteração neles muda o que é executado e o custo, sem aprovar nada. A CLI mostra agentes, seleção, limite e recuperações, e `--dry-run` permite conferir antes.
- Um estado sem o registro de uso excedente permite no máximo a sessão seguinte, como um `run` novo.
- Falhas já vistas pelo papel não ficam no estado. Uma igual depois da retomada conta como nova, dentro das recuperações restantes.
- Alterações locais e sessão órfã ficam para T016. Só o runtime que gravou o estado o retoma.
