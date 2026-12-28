"""The section of the progress, drawn by Node over a document of fiction with the data that Source gives."""
from __future__ import annotations

import json
import shutil
import subprocess
import unittest

from panel_case import ROOT
import test_milestones as data
from test_milestones import BACKLOG, ROADMAP, line

STATIC = ROOT / "panel/static"
# A node keeps its attributes, its text and its listeners. Press names a button to click before the second drawing.
PAGE = """
const node = tag => ({
  tag, attributes: {}, children: [], listeners: {}, style: { setProperty() {} },
  setAttribute(name, value) { this.attributes[name] = String(value); },
  append(...items) { this.children.push(...items); },
  addEventListener(name, listener) { this.listeners[name] = listener; },
});
globalThis.document = { createElement: node };
const { default: section } = await import(process.argv[2]);
const { found, argument, press } = JSON.parse(process.argv[3]);
let all;
const text = item => {
  if (typeof item === "string") return item;
  const inner = item.children.map(text).join(" ");
  all.push({ tag: item.tag, ...item.attributes, text: inner, node: item });
  return inner;
};
const page = { project: "p", argument, opened: section.opened(argument) || null, redraw() {} };
const draw = () => {
  all = [];
  return section.draw(found, page).flat().filter(Boolean).map(text).join(" ");
};
let drawn = draw();
if (press) {
  all.find(item => item["data-key"] === press).node.listeners.click();
  drawn = draw();
}
console.log(JSON.stringify({ nodes: all.map(({ node: _, ...item }) => item), text: drawn,
  path: section.path(argument) }));
process.exit(0);
"""
BUTTON = "andamento:concluidos"


@unittest.skipUnless(shutil.which("node"), "Node ausente")
class ProgressPageTest(unittest.TestCase):
    # The module keeps the class out of this one, so that its tests do not run twice.
    setUp = data.MilestoneProgressTest.setUp
    written = data.MilestoneProgressTest.written

    def page(self, found, *argument, press=None):
        script = self.project.parent / "page.mjs"
        script.write_text(PAGE, encoding="utf-8")
        done = subprocess.run(["node", str(script), (STATIC / "sections/progress.js").as_uri(),
                               json.dumps({"found": found, "argument": list(argument), "press": press})],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def links(self, page):
        return [item for item in page["nodes"] if item.get("class") == "milestone"]

    def test_a_milestone_is_a_link_that_opens_and_closes_its_tasks(self):
        found = self.written(BACKLOG, ROADMAP)
        closed = self.page(found)
        link, = self.links(closed)
        # A link answers to the mouse, to Enter and to the touch.
        self.assertEqual((link["tag"], link["href"], link["data-key"], link["aria-expanded"]),
                         ("a", "#andamento/g", "#andamento/g", "false"))
        self.assertNotIn("primeira", closed["text"])
        opened = self.page(found, "g")
        link, = self.links(opened)
        self.assertEqual((link["href"], link["aria-expanded"]), ("#andamento", "true"))
        for expected in ("T001", "A · primeira", "feito.", "Concluída", "T003", "A fazer", "T004", "Adiada"):
            self.assertIn(expected, opened["text"])
        self.assertIn("#tarefas/T004", [item.get("href") for item in opened["nodes"]])
        self.assertIn("conta tarefas, não esforço", opened["text"])
        self.assertEqual(opened["path"], "progress")

    def test_acceptance_and_waiting_have_their_own_text(self):
        wait = "[AGUARDA_HUMANO] Autorizar."
        found = self.written(line("T001", "DONE + ACEITE_PENDENTE", wait) + line("T002", "TODO", wait), ROADMAP)
        page = self.page(found)
        self.assertIn("Aceite pendente: T001", page["text"])
        self.assertIn("Espera uma pessoa: T002", page["text"])
        summary, = [item for item in page["nodes"] if item.get("aria-label") == "Resumo do projeto"]
        for expected in ("Aceite pendente 1 T001", "Esperam uma pessoa 1 T002"):
            self.assertIn(expected, summary["text"])

    def test_finished_milestones_wait_for_the_button_or_the_address(self):
        found = self.written(line("T001"), ROADMAP)
        hidden = self.page(found)
        self.assertEqual(self.links(hidden), [])
        self.assertIn("Mostrar 1 concluído", hidden["text"])
        self.assertEqual(len(self.links(self.page(found, press=BUTTON))), 1)
        self.assertEqual(len(self.links(self.page(found, "g"))), 1)

    def test_an_address_that_no_longer_exists_keeps_the_list_and_warns(self):
        found = self.page(self.written(BACKLOG, ROADMAP), "z")
        self.assertIn("não existe mais", found["text"])
        self.assertEqual(len(self.links(found)), 1)

    def test_without_phases_only_the_total_and_without_tasks_a_message(self):
        total = self.page(self.written(BACKLOG))
        self.assertIn("66%", total["text"])
        self.assertNotIn("Milestones", total["text"])
        self.assertEqual(self.links(total), [])
        self.assertIn("Nenhuma tarefa no formato", self.page(self.written("", ROADMAP))["text"])


class ProgressMenuTest(unittest.TestCase):
    def test_the_section_opens_the_third_group_of_the_menu(self):
        self.assertIn("[progress, workflows, configuration]", (STATIC / "app.js").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
