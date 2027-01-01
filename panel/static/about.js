// The icon beside the title of a task, which says what it is without leaving the screen.
import { el, svg } from "./dom.js";

// The texts that a click holds open. They survive a new reading.
const held = new Set();

function text({ summary, milestones, dependencies }) {
  const facts = [...milestones, dependencies.length > 0 && `depende de ${dependencies.join(", ")}`].filter(Boolean);
  return [el("p", {}, summary), facts.length > 0 && el("p", { class: "soft small" }, facts.join(" · "))];
}

/** Without a sentence there is no icon. Project tells apart the same task of another one. */
export function about({ id, task, about: found }, project = "") {
  if (!found || !found.summary) return null;
  const name = id || task;
  const key = `about/${project}/${name}`;
  const tip = el("div", { class: "hint", id: key, role: "tooltip" }, text(found));
  const button = el("button", {
    class: "hint-button", type: "button", "data-key": key, "aria-describedby": key,
    "aria-label": `Descrição da tarefa ${name}`,
  }, svg("svg", { viewBox: "0 0 16 16", width: 16, height: 16, "aria-hidden": "true" },
    svg("circle", { cx: 8, cy: 8, r: 6.5 }), svg("path", { d: "M8 7.2V11.2M8 4.8V4.9" })));
  const node = el("span", { class: "task-about" }, button, tip);
  const show = shown => {
    tip.hidden = !shown;
    button.setAttribute("aria-expanded", String(shown));
    if (shown) addEventListener("keydown", escape, true);
    else removeEventListener("keydown", escape, true);
  };
  const hide = () => {
    held.delete(key);
    show(false);
  };
  // Before the page closes the detail with the same key. A node that a new reading took away only stops listening.
  function escape(event) {
    if (event.key !== "Escape") return;
    if (!node.isConnected) return removeEventListener("keydown", escape, true);
    event.stopPropagation();
    hide();
  }
  // A touch also enters and leaves, and then the click decides.
  node.addEventListener("pointerenter", event => { if (event.pointerType === "mouse") show(true); });
  node.addEventListener("pointerleave", event => { if (event.pointerType === "mouse") hide(); });
  button.addEventListener("focus", () => show(true));
  // A new reading also blurs the button that it takes away, which is not the person leaving it.
  button.addEventListener("blur", () => queueMicrotask(() => { if (node.isConnected) hide(); }));
  button.addEventListener("click", () => {
    if (held.has(key)) return hide();
    held.add(key);
    show(true);
  });
  tip.hidden = !held.has(key);
  button.setAttribute("aria-expanded", String(held.has(key)));
  if (held.has(key)) addEventListener("keydown", escape, true);
  return node;
}
