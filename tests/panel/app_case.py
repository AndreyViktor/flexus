"""Loads app.js in Node over a document, an address, a storage and API answers of fiction, and says what the page shows."""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from panel_case import ROOT

STATIC = ROOT / "panel/static"
# A fake node keeps its attributes, its children and its listeners. Selectors cover the forms that app.js and dom.js use.
SCRIPT = r"""
const TOKEN = "token-de-teste";
const COMPOUND = /^([a-z0-9]*)(?:\.([\w-]+))?(?:\[([\w-]+)(?:=([^\]]+))?\])?$/;

class Fake {
  constructor(tag, id = null) {
    this.tag = tag;
    this.attributes = {};
    this.dataset = {};
    this.children = [];
    this.listeners = {};
    this.style = { setProperty() {} };
    this.classList = { toggle() {} };
    Object.assign(this, { hidden: false, value: "", textContent: "", scrollLeft: 0, scrollTop: 0,
      offsetLeft: 0, offsetWidth: 0, clientWidth: 0 });
    if (id) this.setAttribute("id", id);
  }
  setAttribute(name, value) {
    this.attributes[name] = String(value);
    if (name.startsWith("data-")) this.dataset[name.slice(5)] = String(value);
  }
  getAttribute(name) { return Object.hasOwn(this.attributes, name) ? this.attributes[name] : null; }
  removeAttribute(name) { delete this.attributes[name]; }
  append(...items) { this.children.push(...items); }
  replaceChildren(...items) { this.children = items; }
  addEventListener(name, listener) { this.listeners[name] = listener; }
  focus() {}
  scrollIntoView() {}
  contains(other) { return other !== null && walk(this).includes(other); }
  matches(selector) { return selector.split(",").some(one => matchesOne(this, one)); }
  querySelectorAll(selector) { return walk(this).filter(node => node.matches(selector)); }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
}

function matchesOne(node, selector) {
  const found = COMPOUND.exec(selector.trim());
  if (!found) throw new Error(`seletor sem suporte: ${selector}`);
  const [, tag, cls, attr, value] = found;
  if (tag && node.tag !== tag) return false;
  if (cls && !(node.attributes.class || "").split(" ").includes(cls)) return false;
  if (attr && (!Object.hasOwn(node.attributes, attr) || (value !== undefined && node.attributes[attr] !== value))) {
    return false;
  }
  return true;
}

function walk(node, found = []) {
  for (const child of node.children) if (child instanceof Fake) { found.push(child); walk(child, found); }
  return found;
}

const args = JSON.parse(process.argv[3]);
const elements = new Map();
const byIdOf = id => {
  if (!elements.has(id)) elements.set(id, new Fake("div", id));
  return elements.get(id);
};
const meta = new Fake("meta");
meta.setAttribute("name", "flexus-token");
meta.content = TOKEN;
const head = new Fake("head");
head.append(meta);
const body = new Fake("body");
const root = new Fake("html");
root.append(head, body);
const requests = [];
const listeners = {};
let pending = 0;

globalThis.window = globalThis;
globalThis.document = {
  createElement: tag => new Fake(tag),
  createElementNS: (space, tag) => new Fake(tag),
  getElementById: byIdOf,
  querySelector: selector => root.querySelector(selector),
  querySelectorAll: selector => root.querySelectorAll(selector),
  addEventListener(name, listener) { listeners[`document.${name}`] = listener; },
  activeElement: null, hidden: false, title: "", body,
};
globalThis.location = { hash: args.address, reload() {} };
globalThis.history = {
  replaceState(_state, _title, url) { location.hash = new URL(url, "http://painel.invalid/").hash; },
};
globalThis.localStorage = {
  getItem(key) {
    if (args.storageFails) throw new Error("armazenamento indisponível");
    return Object.hasOwn(args.storage, key) ? args.storage[key] : null;
  },
  setItem(key, value) {
    if (args.storageFails) throw new Error("armazenamento indisponível");
    args.storage[key] = String(value);
  },
};
globalThis.addEventListener = (name, listener) => { listeners[name] = listener; };
globalThis.scrollTo = () => {};
const answer = path => {
  if (!Object.hasOwn(args.answers, path)) {
    return { ok: false, status: 404, json: async () => ({ error: `sem resposta para ${path}` }) };
  }
  return { ok: true, status: 200, json: async () => args.answers[path] };
};
globalThis.fetch = async path => {
  requests.push(path);
  pending += 1;
  await new Promise(done => setTimeout(done, 1));
  pending -= 1;
  return answer(path);
};

const links = menu => menu.querySelectorAll("a").map(link => ({
  href: link.getAttribute("href"),
  text: link.children.filter(child => typeof child === "string").join(""),
}));
const words = node => (typeof node === "string" ? node
  : [node.textContent, ...node.children.map(words)].join(" "));
// The page is still when nothing is being read for a while.
async function still() {
  const deadline = Date.now() + 5000;
  for (let quiet = 0; quiet < 3 && Date.now() < deadline; quiet = pending ? 0 : quiet + 1) {
    await new Promise(done => setTimeout(done, 10));
  }
}
let seen = 0;
let before = [];
function shown() {
  const view = byIdOf("view");
  const tabs = byIdOf("tabs").querySelectorAll("a");
  const found = {
    menus: { "of-project": links(byIdOf("of-project")), "of-flexus": links(byIdOf("of-flexus")) },
    tabs: links(byIdOf("tabs")), tabsHidden: byIdOf("tabs").hidden,
    current: tabs.filter(link => link.getAttribute("aria-current")).map(link => link.getAttribute("href")),
    // The same nodes as before, so that the one with the focus is still in the page.
    kept: before.length > 0 && before.every((link, index) => link === tabs[index]),
    hash: location.hash, error: byIdOf("error").textContent, title: byIdOf("title").textContent,
    text: words(view), navs: view.querySelectorAll("nav").map(nav => nav.getAttribute("aria-label")),
    links: view.querySelectorAll("a").map(link => link.getAttribute("href")),
    storage: { ...args.storage }, requests: requests.slice(seen),
  };
  seen = requests.length;
  before = tabs;
  return found;
}

await import(process.argv[2]);
await still();
const steps = [shown()];
for (const visit of args.visits) {
  // A visit is an address or the data-key of a control of the view, which is clicked.
  if (visit.startsWith("#")) {
    location.hash = visit;
    listeners.hashchange();
  } else {
    const control = byIdOf("view").querySelector(`[data-key=${visit}]`);
    if (!control) throw new Error(`controle ausente: ${visit}`);
    control.listeners.click();
  }
  await still();
  steps.push(shown());
}
console.log(JSON.stringify({ ...steps[steps.length - 1], steps }));
process.exit(0);
"""


def run(answers: dict, *, address: str = "", storage: dict | None = None, storage_fails: bool = False,
        visits: tuple = ()) -> dict:
    """Loads the panel with the answers of the API, the address and the storage given, and follows the visits, which are
    addresses or the data-key of a control to click.

    Says what the page shows at the end and, in steps, after the load and after each visit.
    """
    if not shutil.which("node"):
        raise unittest.SkipTest("Node ausente")
    arguments = {"answers": answers, "address": address, "storage": dict(storage or {}),
                 "storageFails": storage_fails, "visits": list(visits)}
    with tempfile.TemporaryDirectory() as directory:
        script = Path(directory) / "app.mjs"
        script.write_text(SCRIPT, encoding="utf-8")
        done = subprocess.run(["node", str(script), (STATIC / "app.js").as_uri(), json.dumps(arguments)],
                              capture_output=True, text=True, timeout=60)
    if done.returncode != 0:
        raise AssertionError(f"Node não carregou app.js: {done.stderr.strip()}")
    return json.loads(done.stdout)


def overview() -> dict:
    """The answer of /api/overview for one project."""
    return {"version": "teste", "projects": [{"id": "projeto", "name": "projeto"}],
            "actions": False, "chat": {"enabled": False}}


def status(experiment: dict | None = None) -> dict:
    """The answer of the status of the project, without alerts and without cycles running."""
    return {"at": "2026-12-23T02:00:00Z", "attention": [], "cycles": [], "experiment": experiment}
