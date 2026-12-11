# ADR 0007 · Catálogo e executor de gates

**Data** 2026-12-11. **Estado** aceito.

## Contexto

O dogfooding tinha um executor próprio, restrito a comandos Python obrigatórios. Consumidores dependiam do relato do agente. Faltavam etapas, aplicabilidade, diagnóstico e exceções, sem que uma entrega pudesse usá-los para aprovar a si mesma. O runtime ativo também precisa continuar capaz de promover o próximo commit, e ele só lê uma lista de `{id, python}`.

## Decisão

Usar um executor em `runner/gates.py` para metodologia e projeto, com um [contrato](../GATES.md) versionado em schema próprio. O escopo vem do arquivo de origem, e os IDs não podem se repetir entre os dois.

Comparar toda entrega com uma base aprovada. Gates, exceções e perfis da base prevalecem, e definições novas ou alteradas somam. No ciclo, a base confiável é o runtime fixado, e suas definições são as únicas aplicadas. Na promoção, as do candidato também rodam, na etapa release. Uma exceção do candidato não vale na própria promoção.

Deduplicar somente execuções idênticas. Declarar que um agregado cobre outros gates dependeria de uma afirmação que o executor não consegue verificar.

Manter `dogfood.json` no formato de lista, aceito como forma curta do contrato.

## Alternativas e consequências

Incluir os gates em `flexus.yaml` mudaria o schema 0.1.0 e misturaria configuração com comandos executáveis. O caminho do catálogo fica explícito na CLI até o piloto definir uma convenção.

Remover um gate obsoleto exige que ele ainda passe na entrega que o remove. Um formato, campo ou verificador novo precisa de duas promoções: primeiro o código que o reconhece, depois o catálogo que o usa. Isso vale para converter `dogfood.json` em objeto.

A base protege contra mudanças no catálogo e nos perfis. Um comando como `npm run verify` ainda executa scripts e testes da própria entrega, então enfraquecê-los é assunto da revisão independente.
