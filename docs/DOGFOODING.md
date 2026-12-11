# Operar o runtime de dogfooding

Execute os comandos da raiz de desenvolvimento. O exemplo usa o checkout principal `flexus`, Python 3.9 ou posterior, Git com suporte a `git worktree list --porcelain -z` e um ambiente virtual com [as dependências de configuração](CONFIGURATION.md). Para executar tarefas, configure também o Codex CLI com suporte a `codex exec --approve-for-me`.

```sh
python scripts/flexus-worktree.py init HEAD
python ../flexus-runtime/scripts/flexus-worktree.py status
python ../flexus-runtime/scripts/flexus-worktree.py run --dry-run
python ../flexus-runtime/scripts/flexus-worktree.py run --tasks T003
```

`init` valida um commit ou tag que aponta para o HEAD limpo de desenvolvimento e cria o worktree irmão `flexus-runtime`. A tag histórica `v0.1.0` antecede a CLI de worktrees. Nas operações seguintes, use a CLI do runtime. `run` aceita `--tasks`, `--max-tasks` e `--dry-run` com a seleção e os códigos de saída do Runner legado. O alvo é sempre o checkout principal.

Ao revisar um candidato, conclua e faça commit no desenvolvimento. Use `status` para obter os commits validados.

```sh
python ../flexus-runtime/scripts/flexus-worktree.py promote HEAD
python ../flexus-runtime/scripts/flexus-worktree.py rollback COMMIT_VALIDADO
```

Substitua `COMMIT_VALIDADO` por um hash listado em `status` ou por uma tag que aponte para ele. A troca testa o candidato com os gates ativos e com as definições novas ou alteradas. Rollback troca apenas o runtime. Os comandos concorrem pelo mesmo lock e falham imediatamente se houver ciclo ativo. Em dogfooding, reserve o worktree de execução para a CLI e faça edições e commits no desenvolvimento. A CLI detecta alterações manuais no runtime e interrompe. O lock coordena processos da CLI sob o mesmo usuário.

Um gate com falha interrompe o ciclo e preserva o commit e o estado registrados pelo executor. Corrija a falha no desenvolvimento antes do próximo ciclo. O gate fixado será reavaliado antes que outra sessão comece.
