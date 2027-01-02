# Instalação

O comando `flexus` é instalado uma vez por máquina e usado dentro de qualquer projeto. Cada versão tem um número, e cada projeto declara em `flexus.yaml` a que exige. A decisão está no [ADR 0043](adr/0043-comando-flexus-e-versao-minima.md).

**Versão publicada.** `v0.14.0`, em 2026-12-29.

**O que o projeto precisa ter.** Um repositório Git com `docs/TASKS.md` e o catálogo de gates `quality-gates/project.json`, descrito em [Gates](GATES.md), já em um commit. O `flexus.yaml` ajusta a [configuração](CONFIGURATION.md).

## Instalar

Requisitos: macOS, Linux ou Windows pelo [WSL2](#windows-pelo-wsl2), Python 3.9 ou mais novo, Git 2.31 ou mais novo, o harness escolhido e [uv](https://docs.astral.sh/uv/). Em Linux, o sandbox do Claude Code exige também `bubblewrap` e `socat`, e a retomada automática, o `cron`.

```sh
uv tool install 'git+https://github.com/AndreyViktor/flexus.git@v0.14.0'
flexus --version
```

A primeira chamada instala a versão em `~/.flexus`, só do dono: `source` é um repositório interno com o commit da versão, e `runtime` é a versão ativa. Não é preciso clonar o Flexus. Nada é criado ao lado dos projetos.

Também é possível instalar um pacote gerado por `release`:

```sh
uv tool install ./flexus-0.14.0-py3-none-any.whl
```

## Windows pelo WSL2

No Windows, o Flexus roda dentro do WSL2. O Windows nativo não é atendido, porque o sandbox dos agentes não funciona nele. Salvo indicação, os comandos abaixo são digitados no terminal da distribuição Linux. O guia ainda não foi conferido em um Windows real.

1. **WSL2.** No PowerShell como administrador, instale e reinicie o computador. Depois, abra o Ubuntu, crie o usuário e confira no PowerShell que a coluna `VERSION` mostra 2. Se mostrar 1, converta com `wsl --set-version Ubuntu 2`.

   ```powershell
   wsl --install
   wsl -l -v
   ```

2. **systemd.** Faz o cron iniciar junto com a distribuição. Em `/etc/wsl.conf` (`sudo nano /etc/wsl.conf`), acrescente as linhas abaixo, se ainda não existirem. Depois, rode `wsl --shutdown` no PowerShell e abra o Ubuntu de novo. [Documentação do WSL](https://learn.microsoft.com/en-us/windows/wsl/systemd).

   ```ini
   [boot]
   systemd=true
   ```

3. **Pacotes.**

   ```sh
   sudo apt-get update
   sudo apt-get install git curl python3 bubblewrap socat cron
   ```

   O Ubuntu pode impedir o `bubblewrap` de abrir o sandbox pelo AppArmor. Se `sysctl kernel.apparmor_restrict_unprivileged_userns` mostrar `1`, crie o perfil descrito na [documentação do Claude Code](https://code.claude.com/docs/en/sandbox-troubleshooting#add-an-apparmor-profile-for-bubblewrap). O diagnóstico do Flexus não confere isso.

4. **Harness.** Instale o Claude Code dentro do WSL, mesmo que ele já exista no Windows, abra um terminal novo e faça o login com `claude`. [Documentação](https://code.claude.com/docs/en/setup).

   ```sh
   curl -fsSL https://claude.ai/install.sh | bash
   claude
   ```

5. **Flexus.** Instale o [uv](https://docs.astral.sh/uv/getting-started/installation/), abra um terminal novo e instale o comando, como em [Instalar](#instalar). Se o terminal não encontrar `flexus`, rode `uv tool update-shell` e abra outro.

   ```sh
   curl -LsSf https://astral.sh/uv/install.sh | sh
   uv tool install 'git+https://github.com/AndreyViktor/flexus.git@v0.14.0'
   flexus --version
   ```

6. **Projeto.** Clone em uma pasta do Linux, como `~/projetos`, e não em `/mnt/c`. Configure nome e e-mail do Git (`git config --global user.name` e `user.email`). Se os commits forem assinados, a chave precisa funcionar sem pedir senha.

7. **Diagnóstico.** Dentro do projeto, rode antes do primeiro ciclo. Cada `FALHA` diz o que fazer, e o comando termina com 1 enquanto houver alguma. Um `AVISO` não impede o ciclo.

   ```sh
   flexus schedule check --harness claude-code
   ```

8. **Cron.** Para as retomadas automáticas, imprima a linha e acrescente-a com `crontab -e`. Sem systemd, rode `sudo service cron start` a cada vez que o WSL iniciar.

   ```sh
   flexus schedule cron --harness claude-code
   crontab -e
   ```

   O WSL encerra a distribuição ociosa, e o cron para junto. Durante uma espera de cota, mantenha um terminal do WSL aberto. A alternativa é desligar o encerramento em `%UserProfile%\.wslconfig`, no Windows, e rodar `wsl --shutdown` ([documentação](https://learn.microsoft.com/en-us/windows/wsl/wsl-config)). Com o computador suspenso, nada roda.

   ```ini
   [general]
   instanceIdleTimeout=-1
   ```

9. **Primeiro ciclo.** Com o backlog e a configuração do projeto prontos, confira sem abrir sessão e depois rode uma tarefa. O ciclo consome a cota da sua conta.

   ```sh
   flexus run --harness claude-code --dry-run
   flexus run --harness claude-code --tasks T001
   ```

10. **Painel.** Rode no WSL e abra `http://127.0.0.1:8790` no navegador do Windows. Se o navegador não abrir sozinho, digite o endereço.

    ```sh
    flexus panel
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

`run`, `status`, `pause`, `cancel`, `schedule`, `panel` e `runbook` recebem o projeto da pasta atual, a menos que `--project-dir` seja informado. Fora de um repositório Git, `run`, `pause`, `cancel`, `schedule` e `runbook` são recusados. `tick`, `limits`, `rollback` e `remove` valem para a instalação. `panel` abre o [painel da máquina](DOGFOODING.md#painel-local), em qualquer pasta, e mostra os projetos conhecidos. Os comandos e códigos de saída são os do [guia de operação](DOGFOODING.md).

## Declarar a versão no projeto

```yaml
# flexus.yaml
flexus: ">=0.14"   # mínima: roda na versão ativa, se ela atender
# flexus: "0.14.0" # fixa: roda exatamente nessa versão
```

Use aspas. Sem o campo, o projeto roda na versão ativa. A ativa é a mais nova instalada, salvo um `rollback` pedido por uma pessoa. Uma instalação que não atende recusa o projeto antes de abrir sessão e mostra o comando de atualização.

## Atualizar

```sh
uv tool install --force 'git+https://github.com/AndreyViktor/flexus.git@v0.14.0'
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
