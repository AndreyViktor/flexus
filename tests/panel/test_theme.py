"""The choice of theme of the page, with theme.js run by Node over a document, a system and a storage of fiction."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import unittest

from panel_case import ROOT

STATIC = ROOT / "panel/static"
# Each step: what the person chooses or the system changes to. Then the theme of the page and the choice shown.
PAGE = """
const [script, options] = [require("fs").readFileSync(process.argv[1], "utf8"), JSON.parse(process.argv[2])];
const saved = options.saved === undefined ? {} : { "flexus-tema": options.saved };
const fail = () => { throw Error("sem armazenamento"); };
const storage = options.broken ? { getItem: fail, setItem: fail, removeItem: fail } : {
  getItem: key => (key in saved ? saved[key] : null), setItem: (key, value) => { saved[key] = value; },
  removeItem: key => { delete saved[key]; },
};
const listeners = {};
const system = { matches: options.dark, addEventListener: (name, listener) => { listeners.system = listener; } };
const field = { value: "", addEventListener: (name, listener) => { listeners.field = listener; } };
let theme = null;
const document = {
  documentElement: { setAttribute: (name, value) => { theme = value; } }, getElementById: () => field,
  addEventListener: (name, listener) => { listeners.ready = listener; },
};
new Function("document", "matchMedia", "localStorage", script)(document, () => system, storage);
const found = [[theme, null]];
listeners.ready();
found.push([theme, field.value]);
for (const [kind, value] of options.steps) {
  if (kind === "choose") { field.value = value; listeners.field(); }
  else { system.matches = value; listeners.system(); }
  found.push([theme, field.value]);
}
console.log(JSON.stringify({ found, saved }));
"""


def page(dark=False, steps=(), **options) -> dict:
    arguments = json.dumps({"dark": dark, "steps": list(steps), **options})
    done = subprocess.run(["node", "-e", PAGE, str(STATIC / "theme.js"), arguments], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@unittest.skipUnless(shutil.which("node"), "Node ausente")
class ThemeScriptTest(unittest.TestCase):
    def test_each_choice_with_each_system(self):
        for dark, system in ((False, "light"), (True, "dark")):
            for choice, expected in (("system", system), ("light", "light"), ("dark", "dark")):
                with self.subTest(dark=dark, choice=choice):
                    found = page(dark, [("choose", choice)])
                    self.assertEqual(found["found"][-1], [expected, choice])
                    self.assertEqual(found["saved"], {} if choice == "system" else {"flexus-tema": choice})

    def test_only_the_system_choice_follows_a_change_of_the_system(self):
        self.assertEqual(page(False, [("system", True)])["found"][-1], ["dark", "system"])
        self.assertEqual(page(False, [("system", True)], saved="light")["found"][-1], ["light", "light"])

    def test_the_choice_is_there_before_the_first_paint_when_the_page_opens_again(self):
        self.assertEqual(page(False, saved="dark")["found"][:2], [["dark", None], ["dark", "dark"]])

    def test_an_unknown_saved_value_is_the_system(self):
        self.assertEqual(page(True, saved="roxo")["found"][1], ["dark", "system"])

    def test_without_storage_the_choice_lasts_in_the_page(self):
        self.assertEqual(page(False, [("choose", "dark"), ("system", True), ("system", False)], broken=True)["found"][-1],
                         ["dark", "dark"])


class ThemePageTest(unittest.TestCase):
    def test_the_menu_has_the_control_and_the_head_applies_it_before_the_style(self):
        text = (STATIC / "index.html").read_text(encoding="utf-8")
        head, menu = text.split("<head>")[1].split("</head>")[0], text.split("<aside>")[1].split("</aside>")[0]
        self.assertLess(head.index('<script src="/theme.js"></script>'), head.index("/style.css"))
        select = re.search(r'<select id="theme">(.*?)</select>', menu, re.DOTALL)[1]
        self.assertEqual(re.findall(r'value="(\w+)">(\w+)<', select),
                         [("system", "Sistema"), ("light", "Claro"), ("dark", "Escuro")])


if __name__ == "__main__":
    unittest.main()
