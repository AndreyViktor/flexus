# ADR 0008 · Papéis, TDD e revisão independente

**Data** 2026-12-11. **Estado** aceito.

## Contexto

Uma única sessão planejava, testava, implementava e declarava a tarefa concluída. O Runner conferia o commit e os gates, sem saber se o teste falhou antes da implementação, se um teste foi enfraquecido ou se alguém além do autor avaliou a entrega.

## Decisão

Abrir uma sessão por papel, na ordem planner, tester, developer e reviewer. O fluxo vive em `runner/delivery.py`, separado da seleção em `runner/cycle.py`.

**Handoff no Git.** Cada papel grava um JSON validado por schema próprio e faz o commit. O Runner lê o conteúdo do commit, confere quais arquivos a sessão alterou e compara com o escopo do papel. A sessão seguinte recebe só os caminhos.

**RED por gate fixado.** O tester aponta um gate do catálogo, o nome do teste e a causa. O Runner executa o gate e procura os dois textos na saída. Aceitar um comando livre no handoff permitiria que uma sessão executasse, por meio do Runner, algo que sua sandbox recusaria.

**Conclusão pela revisão.** Somente o reviewer marca `DONE`, depois dos gates. Se o ciclo parar antes, a tarefa continua em `IN_PROGRESS` e nenhuma dependente é liberada.

**Testes existentes.** Toda alteração ou remoção é detectada pelo diff, declarada pelo autor e avaliada pela revisão. Arquivos de teste são reconhecidos por convenções de nome e diretório fixadas no Runner, para que uma entrega não redefina o que conta como teste.

**Dispensas.** A exceção ao RED parte do planner, e a tarefa trivial, de uma pessoa no backlog. Ambas mantêm gates e revisão.

## Alternativas e consequências

Entregar o handoff pela mensagem final dispensaria arquivos, mas dependeria do formato de saída de cada harness e não deixaria registro. Deixar o Runner fazer os commits retiraria essas operações da trilha de aprovação do harness.

Uma tarefa comum usa quatro sessões e duas rodadas de gates, e a trivial, duas sessões. O custo real será medido no piloto. A causa do RED é uma comparação de texto, então julgar se ela corresponde ao requisito cabe à revisão. Convenções de teste fora das reconhecidas e mudanças na configuração do executor de testes também dependem dela.

Uma recusa do Runner para o ciclo, mesmo quando outra sessão poderia corrigi-la. A recuperação automática pertence a T007.
