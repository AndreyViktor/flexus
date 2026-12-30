"""Links quebrados e caminhos citados nos documentos, pela CLI do gate, com Git real."""
import unittest

from code_case import CodeCase


class DocLinksTests(CodeCase):
    def test_renamed_file_breaks_the_link_of_an_untouched_document(self):
        self.start({"docs/a.md": "ver [guia](b.md)\n", "docs/b.md": "# Guia\n"})
        self.fails({"docs/c.md": "# Guia\n"}, r"docs/a\.md:1 link quebrado: b\.md", removed=("docs/b.md",))

    def test_anchor_has_to_exist(self):
        target = "# Ação, `rápida`!\n\n## Item\n\n## Item\n\n<a id=\"fixo\"></a>\n"
        self.start({"docs/b.md": target, "docs/pasta/x.txt": ""})
        good = ("[a](b.md#ação-rápida) [b](b.md#item-1) [c](<b.md#fixo>) [d](pasta/ \"t\") [e](b%2Emd)\n"
                "[f](https://example.invalid/x) `[g](nada.md)`\n\n```\n[h](nada.md)\n```\n")
        self.passes({"docs/a.md": good})
        self.fails({"docs/a.md": "[a](b.md#item-2)\n"}, r"docs/a\.md:1 link quebrado: b\.md#item-2")
        self.fails({"docs/a.md": "# T\n\n[ref]: nada.md\n"}, r"docs/a\.md:3 link quebrado: nada\.md")

    def test_cited_path_is_judged_only_in_changed_documents(self):
        self.start({"runner/x.py": "", "docs/old.md": "`runner/gone.py` e `runner/x.py`\n"})
        self.passes({"docs/old.md": "`runner/gone.py` segue citado\n"})
        self.passes({"docs/new.md": "`runner/x.py:3` `runner/*.py` `outro/y.py` `docs/{tarefa}.md`\n"})
        self.fails({"docs/new.md": "usa `runner/missing.py`\n"},
                   r"docs/new\.md:1 caminho inexistente: runner/missing\.py")
        # An untouched document that cites a removed path only warns.
        self.passes({}, removed=("runner/x.py",))

    def test_broken_link_that_existed_passes_even_when_it_moved(self):
        self.start({"docs/a.md": "[x](nada.md)\n", "docs/history/progress/T001.md": "[y](fora.md)\n"})
        self.passes({"docs/b.md": "[x](nada.md)\n"}, removed=("docs/a.md",))
        self.passes({"docs/history/progress/T002.md": "[y](fora.md)\n"})


if __name__ == "__main__":
    unittest.main()
