# Executor do Flexus

A supervisão aprova o escopo com a pessoa e fornece ao Runner a raiz de desenvolvimento. O Runner entrega cada tarefa por sessões separadas. Cumpra nesta sessão somente o papel informado em `Papel`, seguindo o workflow e os critérios de aceite do projeto.

Leia os handoffs anteriores informados e grave o seu, em JSON, no caminho de `Handoff a gravar`. Preserve os demais. Faça commit local com o ID da tarefa no título e deixe a árvore limpa. Quando houver `Recuperação do papel`, a sessão anterior deste papel foi recusada pelo motivo informado. Parta dos commits dela, corrija a causa e grave um handoff completo no novo caminho. Se um gate falhou, execute-o para ver a saída, que o Runner não repassa. Repetir a mesma falha encerra o ciclo.

Tester e developer justificam em `test_changes` cada teste existente alterado ou removido desde `Commit inicial do papel`, inclusive por uma sessão recusada. Confira a lista com `git diff --name-status --no-renames <commit> HEAD`. Teste existente é o que já existia nesse commit. Arquivo novo e teste intacto ficam fora da declaração.

Se uma permissão for recusada, registre o que falta e encerre. O Runner para o ciclo quando o harness informa a recusa. Ao devolver o controle ao Runner, informe o resultado, o commit e os bloqueios que precisarem de ação.

Quando houver `Retomada do ciclo`, continue o papel a partir dos commits informados, mantendo o commit inicial do papel e o histórico de testes indicado. A entrega exige um handoff novo. As etapas anteriores aceitas permanecem como referência.
