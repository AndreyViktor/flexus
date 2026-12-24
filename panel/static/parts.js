// Pieces that more than one section uses.
import { clock, el } from "./dom.js";
import { swatch } from "./charts.js";
import * as say from "./format.js";

// Icon, label and color of each state. The icon and the label carry the meaning without the color.
const STATES = {
  running: ["●", "Rodando", "good"], finished: ["✓", "Concluído", "good"], stopped: ["✕", "Parou", "critical"],
  lost: ["✕", "Runner encerrado", "critical"], unknown: ["?", "Não verificado", "warning"],
  interrupted: ["✕", "Interrompido", "warning"], paused: ["◌", "Pausado", "warning"],
  cancelled: ["✕", "Cancelado", "warning"], planned: ["○", "A fazer", "soft"],
  done: ["✓", "Concluída", "good"], DONE: ["✓", "Concluída", "good"], TODO: ["○", "A fazer", "soft"],
  IN_PROGRESS: ["●", "Em andamento", "single"],
  BLOCKED: ["✕", "Bloqueada", "critical"], DEFERRED: ["◌", "Adiada", "soft"],
};
const HELD = ["◌", "Parou", "warning"];
const LEVELS = { critical: "✕", warning: "!", good: "✓" };

export const card = (title, note, ...children) => el("section", { class: "card" },
  title && el("h2", {}, title), note && el("p", { class: "soft note" }, note), children);

export const empty = text => el("p", { class: "soft" }, text);

/** Values side by side. Items: [label, value, complement]. */
export const stats = (...items) => el("dl", { class: "stats" }, items.filter(Boolean).map(([label, value, more]) =>
  el("div", {}, el("dt", { class: "soft" }, label), el("dd", { class: "num" }, value),
    more && el("dd", { class: "soft more" }, more))));

export const number = label => ({ label, kind: "n" });
export const wide = label => ({ label, kind: "wide" });
export const run = label => ({ label, kind: "run" });

/** Table with columns given as text, number(label) or wide(label). */
export function table(head, rows) {
  const columns = head.map(item => (typeof item === "string" ? { label: item } : item));
  return el("div", { class: "scroll" }, el("table", {},
    el("thead", {}, el("tr", {}, columns.map(({ label, kind }) => el("th", { class: kind, scope: "col" }, label)))),
    el("tbody", {}, rows.map(row => el("tr", {}, row.map((cell, index) =>
      el("td", { class: columns[index].kind }, cell)))))));
}

const opened = new Map();

/** Content that opens on demand. The key keeps it open when the page draws again. */
export function fold(key, summary, children, open = false) {
  const node = el("details", { open: opened.has(key) ? opened.get(key) : open }, el("summary", {}, summary), children);
  node.addEventListener("toggle", () => opened.set(key, node.open));
  return node;
}

export const asTable = (key, ...content) => fold(`tabela-${key}`, "Ver em tabela", table(...content));

export function badge(state, why) {
  const known = state === "stopped" && say.HARMLESS.includes(why) ? HELD : STATES[state];
  const [icon, label, color] = known || ["◌", state || "Sem registro", "soft"];
  return el("span", { class: "badge" }, el("span", { css: { color: `var(--${color})` }, "aria-hidden": "true" }, icon),
    ` ${label}`, why && el("span", { class: "soft" }, ` · ${say.cause(why)}`));
}

export const mark = level => el("span", { class: "mark", css: { color: `var(--${level})` }, "aria-hidden": "true" },
  LEVELS[level]);

export const notice = (level, ...text) => el("div", { class: "notice" }, mark(level), el("div", {}, text));

export const role = name => el("span", { class: "role" }, swatch(name), say.ROLE_NAMES[name] || name);

export const agent = ({ model, effort }) => `${model || "modelo não informado"} · ${say.effortName(effort)}`;

/** The workflow of a task, said only when it is not the usual one. */
export const workflow = (name, always = false) => (name && (always || name !== "standard")
  ? el("span", { class: "tag" }, `workflow ${say.WORKFLOWS[name] || name}`) : null);

/** A runtime older than the workflows says nothing when it ignores the mark of a task. */
export const ignored = () => notice("warning", "O runtime atual é anterior aos workflows e ignora a marca desta "
  + "tarefa: ela rodaria como Padrão. Promova um runtime novo antes de iniciar.");

export const taskLink = (id, title) => (id
  ? el("a", { href: `#tarefas/${id}` }, id, title && el("span", { class: "plain" }, ` ${title}`)) : say.NONE);

/** What identifies a session in the addresses. The oldest records have no number, and no detail. */
export const sessionKey = ({ cycle, task, number: order }) => (order == null ? null : `${cycle}/${task}/${order}`);

/** Link that opens something under it, and closes it when it is already open. */
export const toggle = (key, chosen, address, closed, kind, ...children) => el("a", {
  class: kind, href: key === chosen ? closed : address, "aria-expanded": String(key === chosen), "data-key": key,
}, ...children);

/** Text to run in the terminal or to paste elsewhere, with a button that copies it. */
export function command(text) {
  const button = el("button", { class: "button", type: "button" }, "Copiar");
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(text);
      button.textContent = "Copiado";
    } catch {
      button.textContent = "Selecione o texto";
    }
    setTimeout(() => { button.textContent = "Copiar"; }, 2000);
  });
  return el("div", { class: "command" }, el("pre", {}, text), button);
}

/** Text with the time since a moment, which goes on counting. */
export const since = (stamp, text) => clock(el("span", { class: "num" }), node => {
  node.textContent = text(say.duration(say.elapsed(stamp)));
});

/** What the cycle does now, in words. */
export function phaseText({ kind, role: name, since: start }) {
  const who = say.ROLE_NAMES[name] || "";
  if (kind === "session") return since(start, time => `${who} trabalha há ${time}`);
  if (kind === "checks") return since(start, time => `Verificações depois do ${who} há ${time}`);
  return since(start, time => `Abrindo a próxima sessão há ${time}`);
}

/** Time of the current step against the ones already recorded. */
export function pace({ since: start, usual }) {
  if (!usual) return empty("Ainda não há histórico para comparar o tempo desta etapa.");
  const share = value => `${Math.min(100, 100 * value / usual.longest)}%`;
  return el("div", { class: "pace" },
    el("div", { class: "meter", "aria-hidden": "true" },
      clock(el("i", {}), node => {
        node.style.setProperty("width", share(say.elapsed(start)));
        node.classList.toggle("over", say.elapsed(start) > usual.longest);
      }),
      el("b", { css: { left: share(usual.median) } })),
    el("span", { class: "soft" }, `Costuma levar ${say.duration(usual.median)}. A mais longa de ${usual.of} levou `
      + `${say.duration(usual.longest)}.`));
}
