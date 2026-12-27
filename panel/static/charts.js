// Charts without a library. Color is the identity of a role or of a part of the time, never the rank of a bar.
import { el, svg, tip } from "./dom.js";
import { total } from "./format.js";

export const swatch = color => el("span", { class: "swatch", css: { background: `var(--${color})` } });

/** Names of the colors. */
export const legend = names => el("div", { class: "row legend" },
  Object.entries(names).map(([color, label]) => el("span", {}, swatch(color), label)));

const segment = ({ color }, share) => el("div", {
  class: "segment", css: { "--share": share, background: `var(--${color})` },
});

/** Horizontal bars. Rows: {label, parts: [{color, value, text}], end, note}. Width and end reserve space for texts. */
export function bars(rows, width = "56px", end = "190px") {
  const longest = Math.max(...rows.map(row => total(row.parts.map(part => part.value))), 1e-9);
  return el("div", { class: "bars", css: { "--label": width, "--end": end } }, rows.map(row => {
    const parts = row.parts.filter(part => part.value > 0);
    return el("div", { class: "bar" },
      el("span", { class: "label" }, row.label),
      el("div", { class: "track" },
        parts.map(part => tip(segment(part, part.value / longest), part.text)),
        el("span", { class: "end num" }, row.end, row.note && el("span", { class: "soft" }, ` · ${row.note}`))));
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
 * all of them, and `say` hears which one it is. Pin keeps the choice of a click, which a second click undoes. With
 * `marked`, the keys that stay chosen are the ones given, and pin only hears which one the click asked for.
 */
export function linked({ pinned, pin, say, marked }) {
  const marks = [];
  let over = null;
  let fixed = pinned;
  const paint = () => {
    const lit = over || fixed;
    for (const [key, node] of marks) {
      node.classList.toggle("lit", key === lit);
      node.classList.toggle("faded", Boolean(lit) && key !== lit);
      node.setAttribute("aria-pressed", String(marked ? marked.includes(key) : key === fixed));
    }
    say(lit);
  };
  return {
    add: (key, node) => marks.push([key, node]),
    point: key => { over = key; paint(); },
    pick: key => {
      if (marked) {
        pin(key);
        return;
      }
      fixed = fixed === key ? null : key;
      pin(fixed);
      paint();
    },
    start: paint,
  };
}

const STEPS = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1, Home: -Infinity, End: Infinity };

/**
 * Points of one chart, in the order of the arrows. Point: {key, x, y, dy, strong, shape, named, text}, with x and y
 * from 0 to 1, y from the bottom. Shape says the group of the point, and named writes its key beside it. The chart is one stop of Tab, and the pointer takes the closest point, so that points that touch
 * do not hide each other. Name identifies the chart between readings.
 */
export function points(list, link, name) {
  const marks = list.map(({ key, x, y, dy = 0, strong, shape, named, text }) => el("button", {
    type: "button", class: ["dot", strong && "strong", shape && `shape-${shape}`, named && "picked"].filter(Boolean)
      .join(" "), tabindex: "-1", "data-key": `${name}:${key}`, "aria-label": text,
    css: { left: `${x * 100}%`, bottom: `calc(${y * 100}% + ${dy}px)` },
  }, named && el("span", { class: "named", "aria-hidden": "true" }, key)));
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
    const index = event.detail ? closest(event) : marks.indexOf(event.target.closest(".dot"));
    if (index < 0) return;
    marks[index].focus({ preventScroll: true });
    link.pick(list[index].key);
  });
  return box;
}

/**
 * Two values of each row on one scale, the first one hollow and the second filled. Row: {label, text, about, note,
 * ends: [first, second]}. A null end has no point, so that what does not exist is never drawn at zero.
 */
export function dumbbells(rows, top) {
  const at = value => `${value / (top || 1) * 100}%`;
  return el("div", {}, rows.map(({ label, text, about, note, ends }) => {
    const known = ends.every(value => value != null);
    return el("div", { class: "dumbbell" },
      el("div", { class: "row spread" }, el("strong", {}, label, note && el("span", { class: "tag-note" }, note)),
        el("span", { class: "num" }, text)),
      el("div", { class: "rail", "aria-hidden": "true" },
        known && el("i", { css: { left: at(Math.min(...ends)), width: at(Math.abs(ends[1] - ends[0])) } }),
        ends.map((value, index) => value != null
          && el("span", { class: `hollow${index ? " strong" : ""}`, css: { left: at(value) } }))),
      el("div", { class: "soft small" }, about));
  }));
}

/** Steps of the color of a heat map, with the values where each one starts and ends. */
export function heatLegend(limits, show) {
  if (!limits.length) return null;
  const ranges = [`até ${show(limits[0])}`, ...limits.slice(1).map((cut, index) =>
    `${show(limits[index])} a ${show(cut)}`), `mais de ${show(limits[limits.length - 1])}`];
  return el("div", { class: "row legend small" }, ranges.map((range, index) =>
    el("span", {}, el("span", { class: `key level-${index + 1}` }), range)));
}

/**
 * Heat map as a table, with the value written in each cell. Head has the columns and each row is {cells, picked, under},
 * where under is what stays open below it, as wide as the card. Flow identifies the table between readings.
 */
export function heat(head, rows, flow) {
  return el("div", { class: "scroll heat-scroll", "data-flow": flow }, el("table", { class: "heat" },
    el("thead", {}, el("tr", {}, head.map(({ label, kind }) => el("th", { class: kind, scope: "col" }, label)))),
    el("tbody", {}, rows.map(({ cells, picked, under }) => [
      el("tr", { class: picked && "picked" }, cells.map((cell, index) => el("td", { class: head[index].kind }, cell))),
      under && el("tr", { class: "opened" }, el("td", { colspan: String(head.length) }, el("div", {}, under))),
    ]))));
}

/** One cell of a heat map. Without a level it keeps the ground of the card, and with a link it opens something. */
export function heatCell(text, level, link, label) {
  const kind = `cell${level ? ` level-${level}` : ""}`;
  return link ? el("a", {
    class: kind, href: link.href, "data-key": link.key, "aria-expanded": String(link.open), "aria-label": label,
  }, text) : el("span", { class: `${kind} soft` }, text);
}
