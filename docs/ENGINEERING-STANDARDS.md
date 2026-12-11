# Gates do repositório Flexus

A [metodologia compartilhada](../methodology/ENGINEERING-STANDARDS.md) define as regras gerais. Na fase A, execute `python3 -m unittest discover -s tests/runner -v` e `git diff --check`. Para mudanças na integração, valide também a CLI, códigos de saída e os gates aplicáveis no consumidor. A suíte base usa Git real em repositórios temporários e processo Codex simulado. Registre o ambiente, os resultados e as limitações no backlog e no handoff.
