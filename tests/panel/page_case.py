"""Runs functions of a page module in Node over a document of fiction, and returns what each one draws."""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from panel_case import ROOT

STATIC = ROOT / "panel/static"
# A node keeps its attributes and its text, which is all that the assertions read. Listeners are not run.
SCRIPT = """
const node = tag => ({
  tag, attributes: {}, children: [], style: { setProperty() {} }, classList: { toggle() {} },
  setAttribute(name, value) { this.attributes[name] = String(value); },
  append(...items) { this.children.push(...items); },
  replaceChildren(...items) { this.children = items; },
  addEventListener() {},
});
globalThis.document = {
  createElement: node, createElementNS: (space, tag) => node(tag),
  getElementById: () => null, querySelector: () => null,
};
const { calls } = JSON.parse(process.argv[3]);
const module = await import(process.argv[2]);
const drawn = [];
for (const [name, ...args] of calls) {
  const found = [];
  const visit = items => [items].flat(Infinity).filter(item => item != null && item !== false).map(item => {
    if (typeof item === "string") return item;
    const inner = visit(item.children);
    found.push({ tag: item.tag, ...item.attributes, text: inner });
    return inner;
  }).join(" ");
  drawn.push({ nodes: found, text: visit(module[name](...args)) });
}
console.log(JSON.stringify(drawn));
process.exit(0);
"""


def draw(module: str, *calls: list) -> list[dict]:
    """Runs each call, [function, *arguments], of a page module in order and returns what each one draws."""
    if not shutil.which("node"):
        raise unittest.SkipTest("Node ausente")
    with tempfile.TemporaryDirectory() as directory:
        script = Path(directory) / "page.mjs"
        script.write_text(SCRIPT, encoding="utf-8")
        done = subprocess.run(["node", str(script), (STATIC / module).as_uri(), json.dumps({"calls": calls})],
                              capture_output=True, text=True, timeout=60)
    if done.returncode != 0:
        raise AssertionError(f"Node não desenhou {module}: {done.stderr.strip()}")
    return json.loads(done.stdout)
