# Piloto · Meeting Copilot

A entrada original `python3 scripts/run-codex-tasks.py` permanece disponível no consumidor. Após comprovar a paridade, a primeira integração oferece `python3 scripts/run-flexus-tasks.py` no checkout do Meeting Copilot. O Flexus fica em `side-prj/flexus`, com Git próprio. A partir da raiz do consumidor, o wrapper procura o Runner em `../flexus` e depois em `../../flexus`. No checkout local `side-prj/meeting-copilot/meeting-copilot-codex`, o segundo caminho aponta para o Flexus. A variável `FLEXUS_DIR` permite indicar outro checkout. O wrapper verifica o hash do script da fase A e encaminha flags, saída e status. O projeto de execução continua o checkout do Meeting Copilot por padrão.

```sh
python3 scripts/run-flexus-tasks.py --dry-run
FLEXUS_DIR=/caminho/do/flexus python3 scripts/run-flexus-tasks.py --dry-run
python3 scripts/run-flexus-tasks.py --tasks Tnnn --dry-run
```

Substitua Tnnn por um ID válido e elegível. Enquanto T038 estiver bloqueada sem espera humana, a CLI encerra a seleção pelo contrato legado. Para voltar à entrada anterior, use `scripts/run-codex-tasks.py`. Para avançar de versão, valide a alteração de pin em conjunto com a configuração do projeto e a regressão da CLI.

## Duas entradas

| Entrada | Quando usar | Workflow que vale |
| --- | --- | --- |
| `scripts/run-codex-tasks.py` e `scripts/run-flexus-tasks.py` (fase A) | Uma sessão Codex por tarefa, sem papéis, gates, métricas nem modelo escolhido. | O `docs/WORKFLOW.md` e o `AGENTS.md` do consumidor. |
| `flexus-worktree.py run --project-dir` no runtime promovido | Uma sessão por papel, com gates do catálogo, métricas e esforço por papel. | O workflow e a metodologia do runtime, junto com o `AGENTS.md` e o `docs/ENGINEERING-STANDARDS.md` do consumidor. O `docs/WORKFLOW.md` do consumidor descreve a fase A e não entra no prompt. |

As duas entradas coexistem no mesmo consumidor. O `AGENTS.md` do consumidor ainda manda seguir o `docs/WORKFLOW.md` local e diz que o Flexus não fornece perfis nem gates do produto. Antes do primeiro ciclo real, uma pessoa deve propor no consumidor um ajuste que aponte o ciclo por papéis para o workflow do runtime, preservando a entrada da fase A. O Flexus não grava no consumidor.

Texto proposto para o `AGENTS.md` do consumidor, no lugar da frase que diz que o Flexus ainda não fornece perfis nem gates do produto, com o mesmo ajuste em `docs/ENGINEERING-STANDARDS.md`:

> O Flexus fornece os gates do produto em `quality-gates/project.json` e executa o ciclo por papéis com `flexus-worktree.py run --project-dir`, na versão fixada em `flexus.yaml`. Nesse ciclo valem o workflow e a metodologia do runtime, este `AGENTS.md` e `docs/ENGINEERING-STANDARDS.md`. As sessões da entrada da fase A seguem `docs/WORKFLOW.md`. As regras locais continuam em vigor, inclusive a de não assinar nem fazer push sem autorização.

A autorização para assinar commits fora da sandbox não passa do Flexus ao consumidor. Se a pessoa quiser a mesma regra lá, ela a registra em `docs/ENGINEERING-STANDARDS.md` do consumidor.

## Configuração proposta

`flexus.yaml` na raiz do consumidor. O `runtime` é o hash completo de uma versão validada do runtime. A ativa aparece em `status`. O valor abaixo é um marcador. Com `profiles` completo, o `verify:swift` roda em toda etapa task e exige o toolchain Apple fora da sandbox do agente.

```yaml
flexus_version: "0.1.0"
project: meeting-copilot
runtime: "0000000000000000000000000000000000000000"
profiles: [typescript, react, electron, swift]
agents:
  technical_planner: { model: reasoning, effort: high }
  tester: { model: efficient, effort: max }
  developer: { model: coding, effort: medium }
  reviewer: { model: reasoning, effort: high }
```

`quality-gates/project.json`. Os componentes do `verify` rodam na etapa task, o que dá um gate específico ao RED. O `verify` agregado fica em feature e release, como referência de compatibilidade. A captura real e `test:native-capture` ficam fora do catálogo.

```json
{
  "version": "0.1.0",
  "gates": [
    { "id": "lint", "command": ["npm", "run", "lint"], "stages": ["task"], "profiles": ["typescript"] },
    { "id": "format", "command": ["npm", "run", "format:check"], "stages": ["task"] },
    { "id": "typecheck", "command": ["npm", "run", "typecheck"], "stages": ["task"], "profiles": ["typescript"] },
    { "id": "test", "command": ["npm", "run", "test"], "stages": ["task"], "profiles": ["typescript"] },
    { "id": "test-python", "command": ["npm", "run", "test:runner"], "stages": ["task"] },
    { "id": "build", "command": ["npm", "run", "build"], "stages": ["task"], "profiles": ["electron"] },
    { "id": "verify", "command": ["npm", "run", "verify"], "stages": ["feature", "release"], "timeout": 1800 },
    { "id": "verify-swift", "command": ["npm", "run", "verify:swift"], "profiles": ["swift"], "timeout": 1800 },
    { "id": "test-helper", "command": ["npm", "run", "test:helper"], "stages": ["feature", "release"], "profiles": ["swift"], "timeout": 1800 },
    { "id": "test-smoke", "command": ["npm", "run", "test:smoke"], "stages": ["feature", "release"], "profiles": ["electron"], "timeout": 1800 }
  ]
}
```

Ajustes no consumidor, aplicados no ensaio:

- Node 26 primeiro no `PATH`. Com o Node 20, o padrão desta máquina, os testes do consumidor falham.
- `docs/handoffs/` no `.prettierignore`. Sem isso o primeiro handoff reprova `format:check`. Os demais arquivos novos seguem o formato do Prettier.
- O ciclo precisa de uma tarefa elegível. T038 está `BLOCKED` sem espera humana, e a decisão é de uma pessoa.

## Checklist de release

Nenhum item abaixo foi cumprido no consumidor real. O ensaio de [T008](evidence/T008.md) executou só os gates npm, em clone, com agente simulado. A coluna Etapa usa as do [catálogo](GATES.md). Uma pessoa autoriza cada item que pede ambiente, permissão ou custo, e o resultado vai para a evidência da tarefa do consumidor.

| Item | Comando ou ação | Etapa | Autorização | Evidência exigida |
| --- | --- | --- | --- | --- |
| Lint, formato, tipos, Vitest, testes Python, build | `npm run lint`, `format:check`, `typecheck`, `test`, `test:runner`, `build`, com Node 26 | task | Nenhuma além do ciclo | Resultado do gate no ciclo e commit avaliado |
| Verificação geral | `npm run verify` | feature e release | Nenhuma | Código e commit. Referência de compatibilidade |
| Smoke do Electron | `npm run test:smoke`, que executa o build e o Playwright | feature e release | Sessão gráfica no Mac | Resultado, versão do Electron e capturas do teste sem dados reais |
| Swift | `npm run verify:swift`, com Xcode 26 e swift-format 6.3.0 | task, feature e release | Execução fora da sandbox do agente | Resultado e versões do toolchain. Não rodou dentro da sandbox da sessão |
| Helper | `npm run test:helper`, que reconstrói e assina o helper sem captura | feature e release | Identidade de assinatura local | Resultado e identidade usada, sem segredo |
| Diagnóstico Swift | `npm run probe:swift`, sem TCC nem captura | Manual | Nenhuma | Capacidades informadas, rotuladas como diagnóstico |
| Dependências | `npm audit --json` e conferência da versão do Electron | Release | Rede | Relatório e decisão sobre cada achado |
| Captura nativa sintética | `npm run test:native-capture`, com áudio sintético e sem registrar a transcrição | Manual | Autorização humana explícita | Resultado sem conteúdo transcrito. Não comprova STT real |
| Microfone, áudio do sistema, STT Apple e permissões | Ensaio físico no Mac compatível, com TCC | Aceite | Pessoa responsável e captura local autorizada | Roteiro, ambiente, resultado e limpeza. Item pendente |
| UX e jornada DEMO offline | Inspeção da interface e jornada com rede bloqueada | Aceite | Pessoa responsável | Registro da inspeção. Item pendente |
| Empacotamento e publicação | `scripts/package-macos-local.sh` e demais passos do release | Release | Aceite pertinente e autorização de publicação | Artefato, assinatura e aceite. Item pendente |

## Protocolo de comparação

A comparação mede a entrada da fase A, como baseline, e o ciclo por papéis em tarefas equivalentes. O ensaio não mede nada: seu registro é simulado e só mostra de onde sai cada número. Nenhum ganho é afirmado. A medição real fica em T012.

| Aspecto | Regra |
| --- | --- |
| Tarefa e commit inicial | A mesma tarefa elegível do backlog, a partir do mesmo commit inicial, em duas cópias do consumidor. Mais de uma tarefa, de tamanhos parecidos, melhora a leitura. |
| Harness, modelo e esforço | Codex nas duas entradas, com o mesmo modelo e esforço para os quatro papéis, o que a CLI da fase A permite. Execuções com modelos ou esforços diferentes por papel, como o `flexus.yaml` acima, entram em uma coluna separada. |
| Gates | O mesmo comando e o mesmo resultado exigido nas duas entradas. A fase A os executa pelo agente, e o ciclo, pelo Runner. |
| Duração | Ciclo: soma de `duration_seconds` das sessões em `.git/flexus-runs`, mais o tempo dos gates medido no terminal. Baseline: tempo de parede do comando, porque a fase A não registra duração. A coluna diz qual critério foi usado. |
| Tokens | Ciclo: `input_tokens`, `cached_input_tokens` e `output_tokens` das métricas. Baseline: a CLI do Codex, se informar. Valor ausente fica vazio, com o motivo. Não estime nem some parcial sem avisar. |
| Repetição | Ciclo: sessões de recuperação e correções dirigidas. Baseline: execuções extras do mesmo comando para a mesma tarefa. |
| Intervenção | Número de vezes em que uma pessoa precisou agir: aprovações, recusas, edições manuais e retomadas. Cada uma com o motivo. |
| Resultado | Tarefa `DONE` com gates aprovados no commit final e revisão, ou o motivo da parada. |
| Exclusões | Tarefas que dependem de aceite físico, rede ou hardware, execuções interrompidas por causa externa e diferenças de commit inicial ficam fora, com o motivo. |

Colunas do lado do ciclo, geradas pelo ensaio e rotuladas como simuladas:

| Tarefa | Papel | Harness | Modelo | Esforço | Duração da sessão (s) | Tokens de entrada | Resultado |
| --- | --- | --- | --- | --- | --- | --- | --- |
| T900 | technical_planner | codex | gpt-6.2-astra | high | 0.07 | 0 | accepted |
| T900 | tester | codex | gpt-6-luna | max | 0.07 | 0 | accepted |
| T900 | developer | codex | gpt-6.2-sol | medium | 0.07 | 0 | accepted |
| T900 | reviewer | codex | gpt-6.2-astra | high | 0.08 | 0 | accepted |

**Simulado.** A tarefa é fictícia, o agente é um script e os valores de duração e tokens não dizem nada sobre uso real. Servem para mostrar que o registro do ciclo traz modelo, esforço, duração e resultado por papel. Os gates do ciclo levaram cerca de 129 s por tarefa no ensaio, dos quais as sessões simuladas ocupam menos de 1 s. Repetição e intervenção ficam vazias, e o lado da fase A não foi medido. O lado da fase A precisa de execução real em T012.
