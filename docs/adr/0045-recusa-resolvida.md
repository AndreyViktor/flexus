# ADR 0045 · Seguir depois de uma recusa resolvida

**Data** 2026-12-28. **Estado** substituído pelo [ADR 0055](0055-recusa-como-aviso.md). Substituía em parte o [ADR 0012](0012-causa-das-interrupcoes.md): a recusa deixa de parar o ciclo em todos os casos.

## Contexto

Qualquer permissão recusada parava o ciclo, mesmo quando a sessão resolvia por um caminho permitido e entregava tudo. Em 2026-12-26 e 2026-12-27, isso ocorreu em T092, por um formato de `rm` que a própria checagem mandava reescrever, e em T081, por documentos gravados fora da sandbox sem necessidade.

## Decisão

O ciclo segue só quando se sabe o que foi recusado e que a recusa foi automática, a ação é local, não houve repetição e a entrega está completa. As condições ficavam no guia de dogfooding. A dúvida para o ciclo.

O adaptador classifica a chamada em memória e entrega ao Runner só valores de listas fechadas e caminhos relativos. O Runner decide, sem conhecer o formato do harness. A revisão recebe cada recusa como fato e confere que a ação não foi feita por outro meio.

Nenhuma permissão muda: sandbox, modo de permissão e regras de push continuam iguais.

## Alternativas e consequências

Interpretar o texto do motivo levaria texto do harness para a decisão. Liberar qualquer recusa com entrega válida dispensaria a conferência da repetição.

A leitura do shell é aproximada e fechada: programa ou opção fora da lista, `$`, crase, substituição de processo ou heredoc sem aspas viram `unknown` e param. Comentários são descartados como o shell os trata, e um glob que possa alcançar uma credencial conta como credencial, também no filtro de arquivos de uma busca. Um `cd` só é seguido quando todos os comandos estão ligados por `&&`; fora disso o diretório é desconhecido. Um comando composto recusado como `subcommandResults` continua parando. O Runner não prova que um script ou teste não refez a ação recusada; isso fica com a revisão.
