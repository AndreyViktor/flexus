# Gates de metodologia e de projeto

O executor em [runner/gates/gates.py](../runner/gates/gates.py) aplica na mesma rodada o [catálogo de metodologia](../quality-gates/methodology.json) do Flexus e o catálogo do projeto. O ciclo por papéis o usa sozinho, no Flexus e em um consumidor com `run --project-dir`. No consumidor, o catálogo do projeto é o `quality-gates/project.json` do commit inicial do ciclo, e o ciclo exige que esse commit passe antes da primeira sessão. Para uma execução manual, use o checkout de desenvolvimento do Flexus com o ambiente do [guia de configuração](CONFIGURATION.md):

```sh
.venv/bin/python -m runner.gates --project-dir /caminho/do/projeto --stage task --base main --catalog quality-gates/project.json
```

O retorno é 0 quando a etapa pode ser concluída, 1 quando há impedimento ou erro e 2 para sintaxe inválida. As etapas são `task`, `feature` e `release`. As duas últimas exigem árvore limpa. Em `task`, alterações locais são aceitas para conferir a entrega antes do commit.

`--base` indica o commit aprovado com o qual a entrega é comparada. Os gates, as exceções e os perfis desse commit continuam valendo. Uma definição nova ou alterada roda além da anterior. Remover, adiar ou rebaixar um gate só tem efeito depois que uma pessoa adota o commit como base.

## Catálogo

```json
{
  "version": "0.1.0",
  "gates": [
    {"id": "lint", "command": ["npm", "run", "lint"], "stages": ["task"], "profiles": ["typescript"]},
    {"id": "verify", "command": ["npm", "run", "verify"], "stages": ["feature", "release"], "timeout": 1800},
    {"id": "coverage", "command": ["npm", "run", "coverage"], "mode": "diagnostic", "evidence": "coverage/summary.json"}
  ]
}
```

| Campo | Significado |
| --- | --- |
| `id` | Nome único, inclusive em relação aos gates de metodologia. |
| `command`, `python` ou `verifier` | Exatamente um. `command` é a lista de argumentos, sem shell. `python` usa o interpretador do Runner. `verifier` usa uma verificação do Flexus. |
| `stages` | Etapas em que o gate roda. Padrão: todas. |
| `mode` | `required`, padrão, ou `diagnostic`, que relata sem impedir. |
| `profiles` | Roda se o projeto tiver ao menos um dos [perfis](CONFIGURATION.md#configuração-mínima). Padrão: sempre. |
| `evidence` | Arquivo que o comando precisa gravar nesta execução. Mantenha-o ignorado pelo Git. |
| `timeout` | Limite em segundos. Ao exceder, o comando e seus filhos são encerrados. No ciclo, antes da sessão, o gate é [repetido uma vez](#excesso-de-tempo-antes-da-sessão). |
| `exceptions` | `never`, padrão, ou `allowed`. |
| `description` | Frase simples sobre o que o gate confere, de uma linha e até 240 caracteres. Só o [painel](PAINEL.md) a lê: mudá-la não muda o que roda nem o reaproveitamento. Sem ela, o painel mostra o comando. |

Uma versão do Flexus anterior a `description` recusa o catálogo com `campo desconhecido`. Promova uma versão que conheça o campo antes de usá-lo.

No topo, o campo opcional `parallel`, inteiro a partir de 1, limita quantos gates de comando rodam ao mesmo tempo. Sem ele, o limite é o número de CPUs (`os.cpu_count()`), então um consumidor sem o campo também passa a rodar em paralelo. Use `"parallel": 1` para voltar à execução em sequência, por exemplo quando duas suítes disputam porta, diretório fixo ou lock. Na rodada, vale o `parallel` do catálogo confiável do commit inicial.

O [schema](../schemas/gates-0.1.0.schema.json) recusa campos desconhecidos. Uma lista de `{id, python}`, como a do [catálogo de dogfooding](../quality-gates/dogfood.json), equivale a gates obrigatórios em todas as etapas.

## Resultados

| Resultado | Quando | Gate obrigatório |
| --- | --- | --- |
| `PASS` | Comando aprovado e evidência gravada. | Atende |
| `FAIL` | Código diferente de zero, limite excedido ou verificação reprovada. | Impede |
| `BLOCKED` | Comando indisponível ou evidência ausente. | Impede |
| `NOT_APPLICABLE` | Gate de outra etapa ou perfil. | Não impede |

Todos os gates são relatados com o motivo, mesmo após uma falha. A etapa também fica impedida quando nenhum gate obrigatório do projeto se aplica.

**Execução em paralelo.** Antes de iniciar qualquer processo, o executor decide os gates não aplicáveis, as execuções repetidas e os reaproveitados. Uma rodada com comando a rodar espera a vez e, ao tomá-la, decide de novo, com os registros lidos nesse momento: um `PASS` gravado durante a espera evita o comando, e um `FAIL` ou `BLOCKED` gravado nela faz o gate rodar. As condições para aceitar um resultado são as mesmas. Os resultados são gravados antes de a vez ser devolvida. A exceção é a retomada sem papel a reabrir, que grava os gates só ao adotar a tarefa, e por isso quem espera por ela pode rodar o mesmo gate. Os verificadores rodam primeiro, no processo do Runner, e depois os comandos rodam juntos até o limite de `parallel`, cada um na própria sessão de processos e com a saída num arquivo próprio. O limite de tempo encerra só o grupo do gate que o excedeu. Uma interrupção, por `SIGINT` ou `SIGTERM`, encerra os grupos de todos os gates em execução, mesmo quando o processo herdou SIGINT como ignorado, como num início em segundo plano. A árvore do projeto é comparada antes e depois da rodada inteira: qualquer alteração descarta todos os resultados, sem relatar nenhum, e o erro nomeia os gates da rodada. Só então as saídas, os resultados e os eventos seguem a ordem do catálogo, mesmo quando um gate anterior termina depois. Suítes que rodam juntas não podem depender de estado compartilhado. No ciclo de dogfooding, a abertura da rodada e o fim de cada gate são registrados antes da conferência, como andamento [provisório](DOGFOODING.md#eventos-do-ciclo): não valem como resultado e nenhuma saída de gate os acompanha.

Gates com `profiles` ficam `NOT_APPLICABLE` quando o projeto não tem o perfil. Os perfis valem os do commit inicial, juntados aos atuais, então uma entrega não escapa de um gate ao removê-lo do `flexus.yaml`.

Esta CLI e a promoção mostram a saída dos comandos no terminal. O ciclo de dogfooding mostra só os resultados e grava a saída [a pedido](DOGFOODING.md#métricas-e-logs). Nele, quando todos os impedimentos são `FAIL`, a entrega pode voltar ao developer por uma [recuperação autorizada](DOGFOODING.md#recuperação-autorizada). Um `BLOCKED` sempre para o ciclo.

**Deduplicação.** Gates com o mesmo comando, evidência e limite compartilham uma execução, e cada um mantém seu resultado e sua obrigatoriedade. O executor não deduz que um comando agregado cobre outro. Para evitar repetição entre `npm run verify` e seus componentes, separe-os por etapa, como no exemplo. Mantenha o `verify` ao menos em `feature` e `release` enquanto ele for a referência de compatibilidade.

**Reaproveitamento.** Na etapa task do ciclo de dogfooding, um gate de comando não roda de novo quando o último evento dele, com a mesma definição e o mesmo runtime, na mesma tentativa da tarefa, é `PASS`, o commit existe e é ancestral do HEAD, a árvore está limpa e, desde aquele commit, só mudaram `docs/TASKS.md`, `docs/PROGRESS.md`, `docs/history/progress/{tarefa}.md`, `docs/handoffs/{tarefa}/`, `docs/evidence/{tarefa}.md` e `docs/FINDINGS.md`. O resultado é `PASS` com `reused_from`. Os verificadores sem comando sempre rodam, e a promoção, esta CLI e a confirmação do RED nunca reaproveitam. Antes da sessão vale ainda a [regra do mesmo commit](#mesmo-commit-antes-da-sessão). Um consumidor cuja suíte lê esses arquivos deve saber que a mudança neles não faz o gate rodar de novo. Os eventos lidos ficam em `.git/flexus-runs`, ao alcance de uma sessão com escrita em `.git`, que pode forjar um `PASS` para o próprio HEAD; o reaproveitamento, inclusive na repetição antes da sessão retomada, dá a esses eventos a mesma confiança que a retomada dá ao estado registrado.

### Mesmo commit antes da sessão

Antes da sessão, no início de um ciclo novo e na retomada, no Flexus e nos consumidores, um gate de comando reaproveita o último `PASS` do próprio HEAD, com a mesma definição, o mesmo runtime e as mesmas versões de ferramentas, mesmo que venha de outra tarefa, de outro ciclo ou de uma promoção. Havendo qualquer resultado desse gate no HEAD, só os do HEAD decidem: um `FAIL` ou `BLOCKED` mais recente faz o gate rodar. Sem nenhum, vale a lista mais ampla do caso: a da [conferência inicial](#conferência-inicial) num ciclo novo do Flexus, a da [retomada](#conferência-inicial) do Flexus, a da mesma tentativa numa tarefa retomada de consumidor e nenhuma num ciclo novo de consumidor e num commit de merge. Depois de uma sessão, vale só a regra da mesma tentativa acima.

A árvore precisa estar limpa. Um registro ilegível faz rodar tudo, com um aviso que cita o arquivo. Experimentos, a promoção, a etapa `release` e a CLI `runner.gates` não usam esta regra. A etapa `feature` só a usa antes da sessão, e só com o mesmo commit. Um gate que depende de arquivos ignorados pelo Git, ou de uma ferramenta fora da lista, como o Xcode, pode mudar de resultado no mesmo commit sem que o Runner perceba.

### Excesso de tempo antes da sessão

No ciclo, um gate de comando que excede o `timeout` antes da sessão roda mais uma vez, inclusive na confirmação do RED de uma retomada que o excesso não confirmou. O resultado é o da segunda execução, com `repeated` no [evento](DOGFOODING.md#eventos-do-ciclo), e o motivo diz que a primeira excedeu o limite. Um excesso nunca vira `PASS`, e uma falha por código não é repetida. O segundo excesso de um gate que impede encerra o ciclo. Numa retomada, os resultados ficam gravados, para o que passou ser reaproveitado, e na [agendada](DOGFOODING.md#retomada-agendada) a unidade já foi ou é consumida.

### Conferência inicial

Antes da primeira tarefa de um ciclo novo do Flexus, um gate de comando reaproveita o último resultado dele quando todas as condições valem:

- o resultado é `PASS`, com a mesma definição, o mesmo runtime e as mesmas versões do Python, dos pacotes instalados, do Git e do Node;
- o commit dele existe e é ancestral do HEAD, e a árvore está limpa;
- desde aquele commit, só mudaram `docs/TASKS.md`, `docs/PROGRESS.md`, `docs/ROADMAP.md`, `docs/FINDINGS.md` e arquivos de `docs/specs/` e `docs/design/`.

O último resultado é o mais recente entre os registros de todos os ciclos, em `.git/flexus-runs`, e das promoções, em `.git/flexus-promotions`, de qualquer tarefa e branch. `FAIL` e `BLOCKED` nunca são reaproveitados. Um registro ilegível desliga o reaproveitamento, com um aviso que cita o arquivo, até uma pessoa removê-lo, e um registro de versão mais nova, como depois de um rollback, tem o mesmo efeito. Quando o HEAD é um commit de merge, só vale o `PASS` do próprio commit. Os verificadores sem comando rodam sempre. Consumidores, experimentos e a promoção não usam esta regra dos documentos, só a do [mesmo commit](#mesmo-commit-antes-da-sessão).

A retomada do Flexus usa, antes da primeira sessão, a mesma regra com duas diferenças: além dos documentos de planejamento, podem ter mudado `docs/history/progress/{tarefa}.md`, `docs/evidence/{tarefa}.md` e `docs/handoffs/{tarefa}/` da própria tarefa, e um `PASS` de commit fora da história do HEAD é ignorado, enquanto `FAIL` e `BLOCKED` contam de qualquer branch ([ADR 0054](adr/0054-retomada-adotada-antes-dos-gates.md)).

Nenhum gate de comando pode ler um documento dessa lista: `tests/config/test_planning_documents.py` reprova a leitura que encontrar. A busca é estática e não substitui a revisão. Os registros ficam ao alcance de uma sessão com escrita em `.git`, que pode forjar um `PASS`, e ele agora também vale no início de outro ciclo.

**Testes que falharam.** Quando um gate de comando reprova, o Runner tira da saída até 20 identificadores das linhas `FAIL:` e `ERROR:` do unittest, só nome e classe, e a recuperação os traz mascarados na linha `Testes que falharam`. Nenhuma outra linha da saída entra no prompt. O terminal mostra a mesma linha, mascarada, depois do resultado do gate no resumo da etapa: no ciclo, inclusive nos gates iniciais, na promoção e na CLI. Um gate reprovado sem teste identificado, como o de um verificador, não ganha a linha.

**Exceções.** Um gate com `"exceptions": "allowed"` pode ser dispensado até uma data, inclusive:

```json
"exceptions": [{"gate": "coverage", "reason": "motivo e decisão", "expires": "2027-01-31"}]
```

O gate continua rodando e aparece com o resultado real e a exceção. A exceção vale depois de fazer parte da base e deixa de valer ao vencer.

## RED na entrega por papéis

O tester indica um gate obrigatório do projeto, aplicável à etapa task e sem exceção vigente. O Runner executa esse gate no commit do tester e exige falha com o nome do teste e a causa declarados na saída. O GREEN é a aprovação do mesmo gate na rodada completa após a implementação. Um teste em uma suíte que o catálogo fixado ainda não executa não serve como RED. Use uma suíte existente ou a [exceção](WORKFLOW.md#entrega-por-papéis).

## Gates de metodologia

- `diff-check` recusa erros de espaço e marcadores de conflito introduzidos desde a base.
- `task-evidence` exige que cada tarefa marcada `DONE` desde a base tenha na linha do backlog um link `[Evidências](caminho)` para um arquivo versionável do projeto. Ele confere a existência do arquivo. O mérito cabe à revisão.

### Limites do código

O verificador `code-limits` compara o código `.py` e `.js` alterado com o commit inicial da tarefa. Depois de uma atualização com a origem, compara com o commit da origem integrado. Na CLI, compara com `--base`. Entram os arquivos alterados, renomeados e novos, inclusive os ainda não rastreados e os de teste. O Flexus o declara no catálogo de dogfooding, obrigatório na etapa task. Veja o [ADR 0046](adr/0046-limites-do-codigo.md).

| Regra | Reprova |
| --- | --- |
| Complexidade de função Python | Função nova, ou que estava dentro do limite, acima de 10. Função alterada que já passava de 10 e não saiu menos complexa. |
| Tamanho de arquivo `.py` ou `.js` | Arquivo com mais de 500 linhas que é novo, que cresceu ou que passou de 500. |
| Tamanho de classe Python | Classe com mais de 300 linhas que é nova, que cresceu ou que passou de 300. |
| Ciclo de imports | Módulos Python do projeto que passaram a depender uns dos outros em círculo, ou módulo que entrou num círculo. Sem exceção. |
| `F401`, `F821` e `F841` | Import sem uso, nome inexistente ou variável local sem uso em quantidade maior que a da referência, por arquivo e mensagem. |
| Sintaxe | Arquivo Python alterado que não é lido com o alvo Python 3.9. |

Função ou classe intocada ou só movida não é julgada: a comparação usa a árvore sintática, sem comentários, formatação e recuo, inclusive o da docstring. Uma função renomeada conta como nova. A classe vai da linha `class` à última, sem decoradores e com comentários e linhas em branco; renomeá-la não a altera. A medição roda o Ruff 0.17.8 fora do projeto, com `--isolated` e `--ignore-noqa`, então configuração, `noqa` e módulos do projeto julgado não mudam o limite. Sem essa versão exata no Python do Runner, o gate é indisponível e o ciclo para.

A falha traz arquivo, função, valor e limite, até 20 itens no motivo e todos na saída. O developer pode pedir, em `limit_exceptions` do [handoff](../schemas/handoff-0.6.0.schema.json), uma exceção de complexidade ou de tamanho, de arquivo ou de classe (`function` recebe o nome da classe, como `Externa.Interna`), com motivo e valor. Ela vale só até o valor declarado, para o mesmo arquivo e função, e o último handoff do developer prevalece. O prompt das revisões traz cada exceção para avaliação. As regras de nomes e de sintaxe não aceitam exceção: um import mantido para reexportar usa `import x as x` ou `__all__`.

#### Ciclos de imports

O verificador compara os grupos de módulos que se alcançam por imports, na referência e na entrega. Reprova o grupo que não cabe num grupo da referência: ciclo novo, módulo que entra e dois grupos que se juntam. A falha traz o caminho, como `a → b → a`, com o arquivo e a linha do import que o fechou. Imports dentro de função contam. Um ciclo fechado só por imports no corpo de `if TYPE_CHECKING` vira o aviso `Ciclo só de anotação`. Renomear um módulo não torna o ciclo novo, quando o Git reconhece a renomeação. Veja o [ADR 0049](adr/0049-ciclos-de-imports-e-tamanho-de-classe.md).

Limites da regra:

- Um import novo entre dois módulos que já estavam no mesmo grupo passa: eles já dependiam um do outro em círculo.
- O `__init__.py` que o Python executa ao importar um submódulo não conta.
- O nome do módulo sai do caminho a partir da raiz do projeto. Imports que dependem de outra pasta em `sys.path`, e imports por texto, não são vistos.
- Um módulo renomeado com menos da metade do conteúdo igual aparece como novo.
- JavaScript não é julgado.

#### Outras regras

O mesmo verificador reprova, sempre no que a tarefa introduziu e sem exceção de limite. Veja o [ADR 0048](adr/0048-outras-regras-do-codigo.md).

| Regra | Reprova |
| --- | --- |
| Sem uso | Função, classe, método ou variável de módulo Python cujo nome nada lê fora do próprio corpo, quando na referência não existia ou tinha uso. |
| `except` | `except` sem tipo, de `Exception` ou de `BaseException`, novo ou alterado, que não relança nem lê o erro capturado. |
| Fronteira | Import novo de um pacote por outro que uma fronteira declarada proíbe, inclusive relativo ou dentro de função. |
| Import interno | Import dentro de função ou de classe, sem motivo escrito, que a referência não tinha. A saída traz arquivo, linha e módulo. |
| Segredo | Chave privada ou token em formato conhecido, em qualquer arquivo alterado. A saída traz arquivo e linha, nunca o valor. |
| Documentos | Link ou âncora quebrados em qualquer `.md`, e caminho inexistente entre crases num `.md` alterado. |

`quality-gates/code-rules.json` ([schema](../schemas/code-rules-0.1.0.schema.json)) declara `used`, com os nomes chamados por texto ou por outro projeto, e `boundaries`, com `from`, `to` e `reason`. Sem o arquivo, não há fronteiras nem nomes. Um arquivo inválido reprova. As fronteiras da referência continuam valendo na entrega que as retira. Uma entrada nova em `used` vale na própria entrega e vira a linha `Uso declarado` no prompt das revisões.

O motivo de um import interno é um comentário, `# import interno: <motivo>` no fim de uma linha do import ou sozinho na linha de cima. Para o arquivo inteiro, `# imports internos: <motivo>` sozinho na coluna 0. Marca sem texto não vale. Cada motivo novo vira a linha `Motivo de import interno` ou `Motivo de imports internos` no prompt das revisões. Veja o [ADR 0051](adr/0051-imports-no-topo.md).

Limites das regras:

- Import sob `if` ou `try` no nível do módulo não é interno, e import por texto, como `importlib`, não é visto. A comparação é pelo nome do módulo: o import que só mudou de lugar passa.
- Num arquivo com motivo para o arquivo inteiro, um import interno novo passa sem linha própria para a revisão.
- A busca de uso compara só o nome, sem tipos: um homônimo em uso esconde código morto. Texto e anotação entre aspas não contam, salvo `__all__`.
- Não são julgados nomes iniciados por `__`, funções `test*`, classes de arquivos `test*.py`, métodos de classe que herda de outra, atributos de classe e parâmetros.
- Ficam fora dos documentos `docs/history/progress/` e `docs/FINDINGS.md`, que recebem texto movido de outros lugares. Um caminho é citado quando começa por uma pasta do projeto, tem extensão e não tem espaço nem curinga. Título setext não gera âncora.
- O que já estava quebrado, sem uso ou gravado na referência passa.

A revisão também recebe avisos que nunca reprovam: blocos Python copiados com nomes trocados (ao menos 6 linhas e 60 nós, até 10), texto literal de 16 ou mais caracteres atribuído a nome sensível, caminho removido que um documento não alterado ainda cita, arquivo Python alterado com mais de 400 linhas (`Arquivo grande`), módulo que passou a importar mais módulos do projeto (`Mais imports`), ambos com o número antes e depois, e `Ciclo só de anotação`.

Um verificador novo do código fica em `runner/gates/`, com os demais.

O verificador `progress` não é de metodologia. Ele recusa, em `paths.progress` da configuração, uma seção `## ` cujo título cita uma tarefa `DONE` no backlog, com ou sem aceite, e lista as tarefas encontradas. Sem o arquivo, passa. O Flexus o declara no seu catálogo de dogfooding, obrigatório na etapa task. Esse catálogo usa o formato de objeto, com `version` e `gates`.
