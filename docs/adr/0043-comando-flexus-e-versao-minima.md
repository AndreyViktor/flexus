# ADR 0043 · Comando `flexus` e versão mínima

**Data** 2026-12-26. **Estado** proposto. Substitui em parte o ADR [0035](0035-runtime-por-versao.md): a declaração de versão do consumidor.

## Contexto

Cada projeto chamava o Flexus pelo caminho de um clone e declarava o hash de um commit. Outra pessoa não conseguia instalar sem o clone, e toda promoção pedia que alguém atualizasse os projetos para usá-la.

## Decisão

- **Pacote com o commit inteiro.** O pacote leva um comando pequeno e o pack Git de um só commit. O Runner lê instruções, catálogo e versões pelo Git, então o commit vai para um repositório interno, `~/.flexus/source`, com o mesmo hash em toda máquina. O backend é do repositório, usa só a biblioteca padrão e não acessa a rede.
- **Número.** `VERSION` no formato `0.MINOR.PATCH`, a partir de 0.12.0. Uma versão é a tag `v<número>` num commit validado. Só `release` cria a tag, e só para commit promovido.
- **Declaração.** `flexus` em `flexus.yaml` aceita `>=X.Y`, `>=X.Y.Z` ou `X.Y.Z`. A mínima roda na versão ativa, e a fixa, na tag do número. O campo `runtime` continua aceito, com aviso, e os dois juntos são recusados. Sem nenhum, vale a ativa.
- **Ativa.** Promoção e atualização por pacote ativam a mais nova, e um `rollback` a troca. Escolher sempre o maior número anularia o `rollback`.
- **Adoção.** A primeira chamada de um pacote importa o commit, valida e, se o número for maior, ativa. A tag é gravada por último, e uma instalação interrompida termina na chamada seguinte.
- **Instalação de desenvolvimento.** Continua atualizada só por `promote`.

## Alternativas e consequências

Empacotar só o código importável exigiria trocar as leituras pelo Git no Runner. O `setuptools` não grava o pack e precisaria de dependências para construir.

O pacote leva todos os arquivos rastreados do commit, como a tag no GitHub já faz. A validação de uma versão instalada por pacote vem de quem a gerou: uma pessoa ainda pode criar e publicar uma tag à mão, sem os gates. O pacote não é assinado.
