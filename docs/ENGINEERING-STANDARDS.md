# Gates do repositório Flexus

O [catálogo de dogfooding](../quality-gates/dogfood.json) define os comandos automatizados. Para validação manual, rode as entradas aplicáveis do catálogo e `git diff --check` com o ambiente virtual do [guia de configuração](CONFIGURATION.md). Inclua os gates do consumidor, a CLI e seus códigos de saída quando a integração fizer parte do aceite.

Em mudanças na configuração, valide a CLI de inspeção com um checkout consumidor e compare o Runner e a suíte legada com o baseline `v0.1.0`. Use o [workflow](WORKFLOW.md#condução-da-tarefa) para registrar a execução e a [metodologia](../methodology/ENGINEERING-STANDARDS.md) para avaliar a evidência.
