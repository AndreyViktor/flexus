"""The optional sentence of a gate: the catalog reads it within one line of 240 characters and refuses other texts."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from flexus_config.configuration import ConfigError
from runner.gates import gates


def catalog(**gate) -> str:
    return json.dumps({"version": "0.1.0", "gates": [{"id": "unit", "python": ["-m", "unittest"], **gate}]})


class GateDescriptionTest(unittest.TestCase):
    def test_the_sentence_is_read_and_changes_nothing_in_the_gate(self):
        # T112 C4: a frase fica fora do Gate, que a comparação de reaproveitamento usa.
        with_sentence = gates.read_catalog(catalog(description="Roda os testes de unidade."), "catálogo", "projeto")
        plain = gates.read_catalog(catalog(), "catálogo", "projeto")
        self.assertEqual(with_sentence.gates, plain.gates)

    def test_an_empty_long_or_two_line_sentence_is_refused(self):
        for sentence in ("", "x" * 241, "primeira\nsegunda"):
            with self.subTest(sentence=sentence[:12]), self.assertRaises(ConfigError):
                gates.read_catalog(catalog(description=sentence), "catálogo", "projeto")

    def test_a_version_without_the_field_refuses_it_by_name(self):
        # T112 C5: a versão que não conhece o campo recusa com o arquivo, o gate e o nome do campo.
        schema = json.loads(gates.SCHEMA.read_text(encoding="utf-8"))
        schema["$defs"]["gate"]["properties"].pop("description", None)
        with tempfile.TemporaryDirectory() as directory:
            older = Path(directory) / "gates-older.schema.json"
            older.write_text(json.dumps(schema), encoding="utf-8")
            with mock.patch.object(gates, "SCHEMA", older), \
                    self.assertRaisesRegex(ConfigError, r"quality-gates/dogfood\.json\.gates\.0\.description: campo desconhecido"):
                gates.read_catalog(catalog(description="Roda os testes."), "quality-gates/dogfood.json", "projeto")


if __name__ == "__main__":
    unittest.main()
