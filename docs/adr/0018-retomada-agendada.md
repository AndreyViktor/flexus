# ADR 0018 · Retomada agendada

**Estado:** proposto em T020, pendente de revisão.

O comando `tick` continua, sem LLM e sem uma pessoa, a execução cuja espera venceu. Isso amplia a [decisão 0009](0009-recuperacao-e-observabilidade.md), que só autorizava sessões extras para falhas corrigíveis.

- **Autorização.** `run --auto-resume N`, de 0 a 20, vale para o ciclo inteiro. Sem a opção, vale `auto_resume` de `flexus.yaml`, com padrão 5 (T084, por decisão de uma pessoa), e 0 desliga. `experiment` não retoma. O consumo é gravado na mesma troca que adota o estado, antes da sessão, então uma queda não devolve a unidade. Desde o [ADR 0054](0054-retomada-adotada-antes-dos-gates.md), essa troca acontece antes dos gates repetidos.
- **Elegibilidade.** Lista fechada: espera de cota ou de provedor com causa coerente e sem uso excedente pago. Qualquer outro estado exige uma pessoa.
- **Vencimento.** Dois minutos após a renovação informada. Sem ela, intervalos de 15 a 240 minutos, com seis tentativas seguidas. A tentativa é a própria sessão pendente.
- **Mesmo caminho.** `tick` passa pelas conferências de `run --resume`, sem opções que confirmem trabalho parcial, antecipem o horário ou autorizem custo.
- **Vários projetos.** Depois de `run` ou `tick` num consumidor, o controlador registra o projeto em `flexus-projects`, no Git do Flexus, se a execução ainda tem autorização e não terminou, e remove o registro nos outros casos. `tick` sem `--project-dir` atende o Flexus e cada registrado, um por vez, então um só agendador basta. Um arquivo por projeto evita disputa entre ciclos simultâneos.
- **Aviso.** `run` consulta `launchctl print` e `crontab -l`, sem instalar nem impedir o ciclo, e distingue agendador ausente de consulta sem conclusão.
- **Concorrência.** A decisão ocorre com o lock e depois de aplicar um pedido pendente. Quem não obtém o lock termina com 0.
- **Eventos.** Um arquivo por projeto, só com valores estruturados, gravado quando a decisão muda. O evento de retomada precede a adoção, e a falha em gravá-lo impede a sessão.

Desde T078, o `tick` geral não atende mais um projeto por vez: o [ADR 0036](0036-limites-da-maquina.md) substitui essa parte.

## Alternativas e consequências

Um processo residente que esperasse a renovação manteria o lock e não sobreviveria a uma reinicialização. Uma sonda de cota gastaria uma sessão sem avançar a tarefa.

Uma sessão pode escrever no estado e aumentar N. O [ADR 0014](0014-retomada-por-etapa.md) não aceita do estado autorização de custo, e esta exceção é deliberada: o schema limita N a 20, `tick` nunca autoriza uso excedente e as entregas continuam comprovadas pelo Git e pelos gates. O [guia](../DOGFOODING.md#retomada-agendada) explica a operação, e as [evidências](../evidence/T020.md) registram os limites.
