"""The section of the past cycles, drawn by Node over a document of fiction with the data that Source gives."""
from __future__ import annotations

import json
import shutil
import subprocess
import unittest

from panel_case import DEVELOPER, ROOT, at, event, record
from test_cycles import FIRST, SECOND, CyclesTest, ended, session, started

STATIC = ROOT / "panel/static"
# A node keeps its attributes and its text, which is all that the assertions read.
PAGE = """
const node = tag => ({
  tag, attributes: {}, children: [], style: { setProperty() {} }, classList: { toggle() {} },
  setAttribute(name, value) { this.attributes[name] = String(value); },
  append(...items) { this.children.push(...items); },
  replaceChildren(...items) { this.children = items; },
  addEventListener() {},
});
globalThis.document = { createElement: node, createElementNS: (space, tag) => node(tag) };
const { default: section } = await import(process.argv[2]);
const { found, argument } = JSON.parse(process.argv[3]);
const page = { project: "p", argument, chosen: section.chosen(argument) || null, redraw() {} };
const all = [];
const text = item => {
  if (typeof item === "string") return item;
  const inner = item.children.map(text).join(" ");
  all.push({ tag: item.tag, ...item.attributes, text: inner });
  return inner;
};
const drawn = section.draw(found, page).flat().filter(Boolean).map(text).join(" ");
console.log(JSON.stringify({ nodes: all, text: drawn, path: section.path(argument),
  opened: section.opened(argument) || null }));
process.exit(0);
"""


@unittest.skipUnless(shutil.which("node"), "Node ausente")
class CyclesPageTest(CyclesTest):
    def page(self, *argument):
        source = self.source()
        asked = argument[:2] if len(argument) > 1 and argument[1].startswith("T") else None
        found = {"cycles": source.cycles(), "open": asked and source.cycles(*asked)}
        script = self.project.parent / "page.mjs"
        script.write_text(PAGE, encoding="utf-8")
        done = subprocess.run(["node", str(script), (STATIC / "sections/cycles.js").as_uri(),
                               json.dumps({"found": found, "argument": list(argument)})],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def boxes(self, page):
        return [item for item in page["nodes"] if "box" in item.get("class", "").split()]

    def setUp(self):
        super().setUp()
        self.written(FIRST, [started(0), session(1, DEVELOPER, 1), ended(2, "stopped", "permission")],
                     [record(1, cost_usd=None, duration_seconds=None, models=None, result="failed",
                             cause="permission")])

    def test_boxes_of_the_cycle_and_of_the_task_say_what_was_not_measured(self):
        found = self.page(FIRST, "T001")
        boxes = self.boxes(found)
        self.assertIn(f"#ciclos/{FIRST}/T001", [item["data-key"] for item in boxes])
        self.assertIn(f"#ciclos/{FIRST}/T001/developer", [item["data-key"] for item in boxes])
        self.assertIn("não medido", found["text"])
        self.assertNotIn("US$ 0,00", found["text"])
        self.assertNotIn(" 0 s", found["text"])
        self.assertEqual((found["path"], found["opened"]),
                         (f"cycles/{FIRST}/T001", f"#ciclos/{FIRST}/T001"))

    def test_a_cycle_without_recorded_results_does_not_count_the_finished_tasks(self):
        self.written(SECOND, records=[record(1), record(2, task="T002")])
        titles = [item["text"] for item in self.page()["nodes"] if item["tag"] == "h2"]
        self.assertIn("2 tarefas, resultado não registrado", titles[0])
        self.assertNotIn("0 de", titles[0])
        # A cycle with its results keeps the count.
        self.assertIn("0 de 1 tarefa concluída", titles[1])

    def test_the_open_box_closes_to_its_cycle(self):
        box, = [item for item in self.boxes(self.page(FIRST, "parada")) if item["aria-expanded"] == "true"]
        self.assertEqual((box["href"], box["data-key"]), (f"#ciclos/{FIRST}", f"#ciclos/{FIRST}/parada"))

    def test_a_resumed_cycle_has_no_links_to_the_others_and_keeps_its_box(self):
        # T112 C7: a página não traz os dois links entre ciclos; a caixa Retomada continua.
        self.written(SECOND, [started(40), event("resume", 40, previous_state="waiting_quota", cause="quota",
                                                 stopped_at=at(3)),
                              session(3, DEVELOPER, 41), event("task_end", 45, result="done"), ended(45)],
                     [record(3)])
        found = self.page(SECOND)
        self.assertNotIn("Ciclo que este continua", found["text"])
        self.assertNotIn("Ciclo que continuou este", found["text"])
        self.assertIn("Retomada", found["text"])

    def test_an_address_that_no_longer_exists_keeps_the_list_and_warns(self):
        found = self.page("20261201T000000-1", "T001")
        self.assertIn("não existe mais", found["text"])
        self.assertTrue(self.boxes(found))


class CyclesMenuTest(unittest.TestCase):
    def test_the_section_comes_after_status_with_a_filter_by_result(self):
        self.assertIn("[[status, cycles, tasks, assistant]", (STATIC / "app.js").read_text(encoding="utf-8"))
        section = (STATIC / "sections/cycles.js").read_text(encoding="utf-8")
        self.assertIn('done: ["Concluídos", cycle => cycle.state === "finished"]', section)
        self.assertIn('halted: ["Que pararam", cycle => HALTED.includes(cycle.state)]', section)


if __name__ == "__main__":
    unittest.main()
