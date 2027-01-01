// Tools to build the page. Every value enters as text, never as HTML.

const SVG = "http://www.w3.org/2000/svg";

export const byId = id => document.getElementById(id);

function fill(node, attributes, children) {
  for (const [name, value] of Object.entries(attributes)) {
    if (value == null || value === false) continue;
    if (name === "on") {
      for (const [event, listener] of Object.entries(value)) node.addEventListener(event, listener);
    } else if (name === "css") {
      // The policy of the page refuses style attributes and allows the properties of an element.
      for (const [property, item] of Object.entries(value)) node.style.setProperty(property, item);
    } else {
      node.setAttribute(name, value === true ? "" : value);
    }
  }
  node.append(...children.flat(Infinity).filter(child => child != null && child !== false));
  return node;
}

export const el = (tag, attributes = {}, ...children) => fill(document.createElement(tag), attributes, children);

export const svg = (tag, attributes = {}, ...children) =>
  fill(document.createElementNS(SVG, tag), attributes, children);

/** Read a path of the panel, or send a body to it. */
export async function call(path, body) {
  const token = document.querySelector("meta[name=flexus-token]").content;
  const options = body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Flexus-Token": token },
    body: JSON.stringify(body),
  };
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw Error("O painel não responde. Abra-o de novo com flexus panel.");
  }
  const found = await response.json();
  if (!response.ok) throw Error(found.error || `O painel respondeu ${response.status}.`);
  return found;
}

/** Replace what the view shows. What scrolls and has a data-flow stays where the person left it. */
export function redraw(view, items) {
  // A node out of the page says that it is not scrolled, so the places are read before.
  const places = new Map([...view.querySelectorAll("[data-flow]")].map(
    ({ dataset, scrollLeft, scrollTop }) => [dataset.flow, { scrollLeft, scrollTop }]));
  view.replaceChildren(...items);
  for (const node of view.querySelectorAll("[data-flow]")) Object.assign(node, places.get(node.dataset.flow));
}

const clocks = new Set();

/** Update a node now and each second while it is in the page, without reading the records again. */
export function clock(node, update) {
  update(node);
  clocks.add([node, update]);
  return node;
}

setInterval(() => {
  for (const entry of clocks) {
    if (entry[0].isConnected) entry[1](entry[0]);
    else clocks.delete(entry);
  }
}, 1000);

/**
 * Text that follows the pointer over a mark, or stands over it when the keyboard reaches it. Every chart also has a
 * table with the same values.
 */
export function tip(node, text) {
  const box = byId("tip");
  const show = (content, x, y) => {
    box.textContent = content;
    box.hidden = false;
    const { width, height } = box.getBoundingClientRect();
    box.style.left = `${Math.max(8, Math.min(x, innerWidth - width - 8))}px`;
    box.style.top = `${Math.max(8, y - height - 12)}px`;
  };
  node.addEventListener("pointermove", event => show(typeof text === "function" ? text(event) : text,
    event.clientX + 12, event.clientY));
  node.addEventListener("pointerleave", () => { box.hidden = true; });
  // A mouse click also gives the focus, and then the pointer already said what it had to.
  if (typeof text === "string") {
    node.addEventListener("focus", () => requestAnimationFrame(() => {
      if (!node.matches(":focus-visible")) return;
      const { left, top } = node.getBoundingClientRect();
      show(text, left, top);
    }));
    node.addEventListener("blur", () => { box.hidden = true; });
  }
  return node;
}
