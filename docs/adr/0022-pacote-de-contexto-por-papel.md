# 0022 · pacote de contexto por papel

**Estado.** Proposto.

**Contexto.** Cada sessão de papel recebe as regras e redescobre no repositório o que os papéis anteriores já sabiam. A [especificação de T035](../specs/fase-i-contexto.md#t035) pede um pacote inicial determinístico, com manifesto e limite, desligado até o experimento de T047 e T048.

**Decisão.** `runner/context.py` monta o pacote lendo só o commit do HEAD com `git`: linha da tarefa, seções e ADRs ligados e `docs/PROGRESS.md` ao planner; plano e testes ou fixtures do plano ao tester; plano, handoff do tester e arquivos do plano e do tester ao developer; diff da tarefa e evidência ao reviewer, cujo requisito e fatos continuam nos blocos de T034. Um símbolo vira trecho localizado por texto; sem símbolo, o arquivo inteiro. O manifesto tem uma linha por item e por regra, com origem, caminho, commit, sha256, tamanho e motivo. As regras ficam inteiras no prompt e fora do limite de 40.000 bytes, que só reduz itens do papel a referência com intervalo e tamanho. Caminho absoluto ou fora do projeto, `.env` e `.env.*`, arquivo ignorado, link simbólico e caminho em `.git` não são lidos e viram aviso, como arquivo ausente, símbolo inexistente e conteúdo que não é UTF-8. O texto incluído passa por `telemetry.mask`. O recurso é ligado por `run --context-builder`, gravado em `cycle.context_builder` do estado e recusado com `--resume`; não entra em `flexus.yaml`, que uma sessão pode alterar.

**Consequências.** Sem a opção, o prompt e o estado ficam iguais. Com ela, o prompt cresce até o limite. Um estado com `context_builder` é recusado por um runtime anterior a T035. Validade e reaproveitamento ficam para T036.
