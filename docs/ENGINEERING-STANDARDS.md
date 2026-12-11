# Gates do repositório Flexus

O [catálogo de dogfooding](../quality-gates/dogfood.json) define os comandos do projeto, e o [de metodologia](../quality-gates/methodology.json) define `diff-check` e `task-evidence`. Antes do commit da entrega, rode os dois com o ambiente virtual do [guia de configuração](CONFIGURATION.md):

```sh
.venv/bin/python -m runner.gates --project-dir . --stage task --base HEAD --catalog quality-gates/dogfood.json
```

O [guia de gates](GATES.md) descreve etapas, resultados e exceções. Inclua os gates do consumidor, a CLI e seus códigos de saída quando a integração fizer parte do aceite.

Em mudanças na configuração, valide a CLI de inspeção com um checkout consumidor e compare o Runner e a suíte legada com o baseline `v0.1.0`. Use o [workflow](WORKFLOW.md#condução-da-tarefa) para registrar a execução e a [metodologia](../methodology/ENGINEERING-STANDARDS.md) para avaliar a evidência.
