"""A new drawing of the page keeps what the person had scrolled."""
from __future__ import annotations

import json
import shutil
import subprocess
import unittest

from panel_case import ROOT

# As in a browser, a node that left the page says that it is not scrolled.
SCRIPT = """
const node = flow => ({
  dataset: { flow }, attached: true, left: 0, top: 0,
  get scrollLeft() { return this.attached ? this.left : 0; }, set scrollLeft(value) { this.left = value; },
  get scrollTop() { return this.attached ? this.top : 0; }, set scrollTop(value) { this.top = value; },
});
let shown = [node("diagram"), node("gates")];
const view = {
  querySelectorAll: () => shown,
  replaceChildren(...items) {
    for (const item of shown) item.attached = false;
    shown = items;
  },
};
const { redraw } = await import(process.argv[1]);
shown[0].scrollLeft = 120;
shown[1].scrollTop = 200;
redraw(view, [node("diagram"), node("gates"), node("new")]);
console.log(JSON.stringify(shown.map(({ scrollLeft, scrollTop }) => [scrollLeft, scrollTop])));
process.exit(0);
"""


class ScrollTest(unittest.TestCase):
    def test_a_new_drawing_keeps_where_the_diagram_and_the_list_were_scrolled(self) -> None:
        if not shutil.which("node"):
            self.skipTest("Node ausente")
        done = subprocess.run(
            ["node", "--input-type=module", "-e", SCRIPT, (ROOT / "panel/static/dom.js").as_uri()],
            capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), [[120, 0], [0, 200], [0, 0]])
