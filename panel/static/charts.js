// Charts without a library. Color is the identity of a role or of a part of the time, never the rank of a bar.
import { el, svg, tip } from "./dom.js";
import { total } from "./format.js";

export const swatch = color => el("span", { class: "swatch", css: { background: `var(--${color})` } });

/** Names of the colors, and of the line that crosses the bars when there is one. */
export const legend = (names, reference) => el("div", { class: "row legend" },
  Object.entries(names).map(([color, label]) => el("span", {}, swatch(color), label)),
  reference && el("span", {}, el("span", { class: "reference" }), reference));

const segment = ({ color, text, link }, share) => el(link ? "a" : "div", {
  class: "segment", css: { "--share": share, background: `var(--${color})` },
  ...(link && { href: link.href, "data-key": link.key, "aria-expanded": String(link.open), "aria-label": text }),
});

/**
 * Horizontal bars. Rows: {label, parts: [{color, value, text, link}], end, note, under}. Width and end reserve space for
 * texts, and reference is a value that a line marks on every bar. A part with a link, {href, key, open}, opens something,
 * and under is what stays open below its row.
 */
export function bars(rows, width = "56px", end = "190px", reference = null) {
  const longest = Math.max(...rows.map(row => total(row.parts.map(part => part.value))), 1e-9);
  const marked = reference != null && reference <= longest;
  const css = { "--label": width, "--end": end, ...(marked ? { "--at": reference / longest } : {}) };
  return el("div", { class: `bars${marked ? " marked" : ""}`, css }, rows.map(row => {
    const parts = row.parts.filter(part => part.value > 0);
    return el("div", { class: "bar" },
      el("span", { class: "label" }, row.label),
      el("div", { class: "track" },
        parts.map(part => tip(segment(part, part.value / longest), part.text)),
        el("span", { class: "end num" }, row.end, row.note && el("span", { class: "soft" }, ` · ${row.note}`))),
      row.under && el("div", { class: "under" }, row.under));
  }));
}

function ceiling(value) {
  const power = 10 ** Math.floor(Math.log10(value || 1));
  return [1, 1.5, 2, 3, 4, 5, 6, 8, 10].map(step => step * power).find(step => step >= value * 0.999);
}

const grid = (top, show) => [0, 0.5, 1].map(share => el("div", { class: "tick", css: { bottom: `${share * 100}%` } },
  el("span", { class: "num" }, show(share * top))));

/** One value along the session, with the point under the pointer. */
export function line(values, { show, text, color = "single" }) {
  const top = ceiling(Math.max(...values, 1));
  const step = 1000 / Math.max(values.length - 1, 1);
  const points = values.map((value, index) => `${(index * step).toFixed(1)},${(200 - 200 * value / top).toFixed(1)}`);
  const cursor = svg("line", { class: "cursor", y1: 0, y2: 200, x1: -10, x2: -10 });
  const frame = { class: "line", viewBox: "0 0 1000 200", preserveAspectRatio: "none", "aria-hidden": "true" };
  const drawing = svg("svg", frame,
    svg("polygon", { class: "area", points: `0,200 ${points.join(" ")} 1000,200`, css: { fill: `var(--${color})` } }),
    svg("polyline", { points: points.join(" "), css: { stroke: `var(--${color})` } }), cursor);
  tip(drawing, event => {
    const { left, width } = drawing.getBoundingClientRect();
    const share = Math.max(0, Math.min(1, (event.clientX - left) / width));
    const index = Math.round(share * (values.length - 1));
    for (const side of ["x1", "x2"]) cursor.setAttribute(side, index * step);
    return text(index, values[index]);
  });
  drawing.addEventListener("pointerleave", () => { for (const side of ["x1", "x2"]) cursor.setAttribute(side, -10); });
  return el("div", { class: "plot" }, grid(top, show), drawing);
}
