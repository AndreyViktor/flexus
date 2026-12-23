// Charts without a library. Color is the identity of a role or of a part of the time, never the rank of a bar.
import { el, svg, tip } from "./dom.js";
import { total } from "./format.js";

export const swatch = color => el("span", { class: "swatch", css: { background: `var(--${color})` } });

export const legend = names => el("div", { class: "row legend" },
  Object.entries(names).map(([color, label]) => el("span", {}, swatch(color), label)));

/** Horizontal bars. Rows: {label, parts: [{color, value, text}], end, note}. Width and end reserve space for texts. */
export function bars(rows, width = "56px", end = "190px") {
  const longest = Math.max(...rows.map(row => total(row.parts.map(part => part.value))), 1e-9);
  return el("div", { class: "bars", css: { "--label": width, "--end": end } }, rows.map(row => {
    const parts = row.parts.filter(part => part.value > 0);
    return el("div", { class: "bar" },
      el("span", { class: "label" }, row.label),
      el("div", { class: "track" },
        parts.map(part => tip(el("div", {
          class: "segment",
          css: { "--share": part.value / longest, background: `var(--${part.color})` },
        }), part.text)),
        el("span", { class: "end num" }, row.end, row.note && el("span", { class: "soft" }, ` · ${row.note}`))));
  }));
}

function ceiling(value) {
  const power = 10 ** Math.floor(Math.log10(value || 1));
  return [1, 1.5, 2, 3, 4, 5, 6, 8, 10].map(step => step * power).find(step => step >= value * 0.999);
}

const grid = (top, show) => [0, 0.5, 1].map(share => el("div", { class: "tick", css: { bottom: `${share * 100}%` } },
  el("span", { class: "num" }, show(share * top))));

/** Vertical bars by day. Days: {label, parts: [{color, value, text}]}. */
export function columns(days, show) {
  const top = ceiling(Math.max(...days.map(day => total(day.parts.map(part => part.value))), 1e-9));
  return el("div", { class: "plot" }, grid(top, show),
    el("div", { class: "columns" }, days.map(day => el("div", { class: "column" },
      el("div", { class: "stack" }, day.parts.filter(part => part.value > 0).map(part => tip(el("div", {
        class: "piece", css: { height: `${100 * part.value / top}%`, background: `var(--${part.color})` },
      }), part.text))),
      el("span", { class: "day num" }, day.label)))));
}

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
