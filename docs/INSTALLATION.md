# Instalação

O comando `flexus` é instalado uma vez por máquina e usado dentro de qualquer projeto. Cada versão tem um número, e cada projeto declara em `flexus.yaml` a que exige. A decisão está no [ADR 0043](adr/0043-comando-flexus-e-versao-minima.md).

**Publicação pendente.** Os comandos com o endereço do GitHub só funcionam depois que uma pessoa publicar a tag da versão.

## Instalar

Requisitos: macOS ou Linux, Python 3.9 ou mais novo, Git 2.31 ou mais novo, o harness escolhido e [uv](https://docs.astral.sh/uv/).

```sh
uv tool install 'git+https://github.com/AndreyViktor/flexus.git@v0.12.0'
flexus --version
```

A primeira chamada instala a versão em `~/.flexus`, só do dono: `source` é um repositório interno com o commit da versão, e `runtime` é a versão ativa. Não é preciso clonar o Flexus. Nada é criado ao lado dos projetos.

Também é possível instalar um pacote gerado por `release`:

```sh
uv tool install ./flexus-0.12.0-py3-none-any.whl
```

## Usar

Dentro do projeto, inclusive numa subpasta:

```sh
flexus run --harness claude-code --dry-run
flexus run --harness claude-code --tasks T001
flexus status
flexus pause
flexus run --resume
flexus cancel --reason scope
flexus panel
flexus panel --stop
```

`run`, `status`, `pause`, `cancel`, `schedule` e `panel` recebem o projeto da pasta atual, a menos que `--project-dir` seja informado. Fora de um repositório Git, `run`, `pause`, `cancel` e `schedule` são recusados. `tick`, `limits`, `rollback` e `remove` valem para a instalação. `panel` abre o [painel da máquina](DOGFOODING.md#painel-local), em qualquer pasta, e mostra os projetos conhecidos. Os comandos e códigos de saída são os do [guia de operação](DOGFOODING.md).

## Declarar a versão no projeto

```yaml
# flexus.yaml
flexus: ">=0.12"   # mínima: roda na versão ativa, se ela atender
# flexus: "0.12.0" # fixa: roda exatamente nessa versão
```

Use aspas. Sem o campo, o projeto roda na versão ativa. A ativa é a mais nova instalada, salvo um `rollback` pedido por uma pessoa. Uma instalação que não atende recusa o projeto antes de abrir sessão e mostra o comando de atualização.

## Atualizar

```sh
uv tool install --force 'git+https://github.com/AndreyViktor/flexus.git@v0.13.0'
flexus status
```

A primeira chamada depois da atualização ativa a versão nova. Um ciclo aberto termina na versão em que começou, e um pausado é retomado nela. Instalar um pacote mais antigo só acrescenta a versão, para um projeto que a fixe, sem trocar a ativa. Evite atualizar enquanto um gate abre um processo `python`, porque o `uv` pode recriar o ambiente.

## Migrar um projeto

1. Numa instalação anterior à pasta de dados, com o runtime ao lado do checkout, rode antes [`migrate --apply`](DOGFOODING.md#pasta-de-dados). Sem isso, o pacote cria uma segunda instalação, com limites separados.
2. Em `flexus.yaml`, troque o campo `runtime` pelo campo `flexus`. O campo antigo continua aceito, com aviso, e os dois juntos são recusados.
3. Troque o comando `python <caminho>/flexus-worktree.py run --project-dir <projeto>` por `flexus run` dentro do projeto.
4. Se o projeto tem agendamento, gere e instale de novo com `flexus schedule launchd` ou `flexus schedule cron`.

## Instalação de desenvolvimento

Quem desenvolve o Flexus continua com [`init` e `promote`](DOGFOODING.md#promover-e-reativar) no checkout. Se `~/.flexus/runtime` pertence a esse checkout, o pacote não importa nada: o comando `flexus` só chama o runtime ativo, e só `promote` o atualiza. O pacote conhece apenas `~/.flexus`. Uma instalação feita com `init --home` segue pela CLI do runtime.

## Numerar e publicar uma versão

O número fica no arquivo `VERSION`, no formato `0.MINOR.PATCH`. Aumente `MINOR`, começando `PATCH` em zero, para comportamento ou contrato novo, e `PATCH` para correção. Promoções intermediárias não exigem número novo.

```sh
.venv/bin/python ~/.flexus/runtime/scripts/flexus-worktree.py promote
.venv/bin/python ~/.flexus/runtime/scripts/flexus-worktree.py release HEAD --output dist
```

`release` só aceita um commit que passou nos gates da promoção, grava o pacote e cria a tag local `v<versão>`. Um número já usado por outro commit é recusado. Publicar a tag é um passo de uma pessoa, com o comando que `release` mostra.
