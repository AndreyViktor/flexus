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

/** The round number where a scale ends. */
export function ceiling(value) {
  const power = 10 ** Math.floor(Math.log10(value || 1));
  return [1, 1.5, 2, 3, 4, 5, 6, 8, 10].map(step => step * power).find(step => step >= value * 0.999);
}

/** Horizontal lines of a scale from zero to its end, with their values. */
export const grid = (top, show) => [0, 0.5, 1].map(share => el("div", { class: "tick", css: { bottom: `${share * 100}%` } },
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

const SHARES = [0, 0.5, 1];

/** Vertical lines of a scale, behind the points of a strip, and their values under the last strip. */
export const rules = () => SHARES.map(share => el("div", { class: "rule", css: { left: `${share * 100}%` } }));
export const scale = (top, show) => el("div", { class: "scale num", "aria-hidden": "true" },
  SHARES.map(share => el("span", { css: { left: `${share * 100}%` } }, show(share * top))));

/**
 * What several charts of points share. The task under the pointer or the keyboard, or else the pinned one, stands out in
 * all of them, and `say` hears which one it is. Pin keeps the choice of a click, which a second click undoes.
 */
export function linked({ pinned, pin, say }) {
  const marks = [];
  let over = null;
  let fixed = pinned;
  const paint = () => {
    const lit = over || fixed;
    for (const [key, node] of marks) {
      node.classList.toggle("lit", key === lit);
      node.classList.toggle("faded", Boolean(lit) && key !== lit);
      node.setAttribute("aria-pressed", String(key === fixed));
    }
    say(lit);
  };
  return {
    add: (key, node) => marks.push([key, node]),
    point: key => { over = key; paint(); },
    pick: key => {
      fixed = fixed === key ? null : key;
      pin(fixed);
      paint();
    },
    start: paint,
  };
}

const STEPS = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1, Home: -Infinity, End: Infinity };

/**
 * Points of one chart, in the order of the arrows. Point: {key, x, y, dy, strong, text}, with x and y from 0 to 1, y
 * from the bottom. The chart is one stop of Tab, and the pointer takes the closest point, so that points that touch
 * do not hide each other. Name identifies the chart between readings.
 */
export function points(list, link, name) {
  const marks = list.map(({ key, x, y, dy = 0, strong, text }) => el("button", {
    type: "button", class: `dot${strong ? " strong" : ""}`, tabindex: "-1", "data-key": `${name}:${key}`,
    "aria-label": text, css: { left: `${x * 100}%`, bottom: `calc(${y * 100}% + ${dy}px)` },
  }));
  const box = el("div", { class: "dots" }, marks);
  const stop = index => marks.forEach((mark, place) => mark.setAttribute("tabindex", place === index ? "0" : "-1"));
  const closest = event => {
    const distances = marks.map(mark => {
      const { left, top, width, height } = mark.getBoundingClientRect();
      return Math.hypot(event.clientX - left - width / 2, event.clientY - top - height / 2);
    });
    return distances.indexOf(Math.min(...distances));
  };
  marks.forEach((mark, index) => {
    const { key } = list[index];
    link.add(key, mark);
    mark.addEventListener("focus", () => { stop(index); link.point(key); });
    mark.addEventListener("blur", () => link.point(null));
    mark.addEventListener("keydown", event => {
      if (!(event.key in STEPS)) return;
      event.preventDefault();
      marks[Math.max(0, Math.min(marks.length - 1, index + STEPS[event.key]))].focus();
    });
  });
  if (!marks.length) return box;
  stop(0);
  box.addEventListener("pointermove", event => link.point(list[closest(event)].key));
  box.addEventListener("pointerleave", () => link.point(null));
  // The point that the pointer hits may cover the chosen one. Its focus would win over the pin, and the new summary could
  // move the chart before the button is released, which loses the click. So only the click moves the focus.
  box.addEventListener("mousedown", event => event.preventDefault());
  box.addEventListener("click", event => {
    // A click of the keyboard has no place, and it comes from the point that has the focus.
    const index = event.detail ? closest(event) : marks.indexOf(event.target);
    if (index < 0) return;
    marks[index].focus({ preventScroll: true });
    link.pick(list[index].key);
  });
  return box;
}
