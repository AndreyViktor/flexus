# Gates do repositório Flexus

A [metodologia compartilhada](../methodology/ENGINEERING-STANDARDS.md) define as regras gerais. Na fase A, execute `python3 -m unittest discover -s tests/runner -v` e `git diff --check`. Para mudanças na integração, valide também a CLI, códigos de saída e os gates aplicáveis no consumidor. A suíte base usa Git real em repositórios temporários e processo Codex simulado. Registre o ambiente, os resultados e as limitações no backlog e no handoff.

No dogfooding, o [catálogo de gates](../quality-gates/dogfood.json) é a fonte dos comandos automatizados. O runtime usa os comandos do commit fixado e executa as suítes sobre o desenvolvimento. Trate novos gates e mudanças em gates existentes como parte da validação de uma promoção.

Para alterações de configuração, instale as versões de `requirements-config.txt` em um ambiente virtual e execute `python -m unittest discover -s tests/config -v` e `python -m pip check`. Reexecute também a suíte legada do Runner, compare seus arquivos com o baseline `v0.1.0` e valide a CLI de inspeção com um checkout consumidor.
