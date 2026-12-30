# ADR 0048 · Outras regras de análise do código

**Data** 2026-12-30. **Estado** proposto.

## Contexto

O [ADR 0046](0046-limites-do-codigo.md) mede complexidade, tamanho e nomes. Código sem uso, erro engolido, camada atravessada, segredo gravado e documento com link morto dependiam de a revisão notar.

## Decisão

O verificador `code-limits` aplica também as [outras regras](../GATES.md#outras-regras), sobre o que a tarefa introduziu. A duplicação informa a revisão e não reprova.

- **Regras próprias com a biblioteca padrão.** O Ruff não encontra função sem uso entre arquivos, `BLE001` também aponta quem registra o erro e as regras `S105` a `S107` imprimem o valor do segredo.
- **Mesmo verificador.** Um identificador novo exigiria outra promoção em duas etapas.
- **Arquivo declarado no projeto.** Só fronteiras e nomes usados vêm do projeto. Formatos e limiares são do runtime. A fronteira da referência continua valendo, e um uso novo exige motivo e aparece na revisão.
- **Avisos no canal da revisão.** Seguem com as mudanças que nenhum teste nota, inclusive nos consumidores que declaram o gate.

## Alternativas e consequências

Conferência de tipos e vulnerabilidades em dependências ficaram de fora. A busca de uso só compara nomes, então erra para o lado de não reprovar. Projetos que declaram `code-limits` passam a ter as novas regras na versão que as traz. O gate lê todos os `.py` e `.md` do projeto e leva cerca de 5 s no Flexus ([medição](../evidence/T119.md)).
