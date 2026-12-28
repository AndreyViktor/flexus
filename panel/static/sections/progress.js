// How much is left in each milestone of the roadmap. The address of an open one is #andamento/{milestone}.
import { el } from "../dom.js";
import { legend } from "../charts.js";
import { frame } from "../detail.js";
import * as say from "../format.js";
import { badge, card, empty, notice, stats, taskLink, toggle } from "../parts.js";

const BASE = "#andamento";
// Label in the legend, color of the bar and badge of a task, for each group of panel/milestones.py.
const GROUPS = {
  done: ["Concluídas", "good", "DONE"], active: ["Em andamento", "single", "IN_PROGRESS"],
  person: ["Esperam uma pessoa", "warning", "person"], blocked: ["Bloqueadas", "critical", "BLOCKED"],
  todo: ["A fazer", "line", "TODO"], deferred: ["Adiadas", null, "DEFERRED"],
};

// What the person chose. It survives a new reading and means nothing in another project.
let project = null;
let everything = false;

const share = percent => (percent == null ? say.NONE : `${percent}%`);
const done = figures => `${figures.groups.done} de ${say.plural(figures.counted, "tarefa concluída",
  "tarefas concluídas")}`;

const bar = figures => el("span", { class: "share", role: "img", "aria-label": done(figures) },
  Object.entries(figures.groups).filter(([, count]) => count > 0).map(([group, count]) =>
    el("i", { css: { "flex-grow": String(count), background: `var(--${GROUPS[group][1]})` } })));

/** What the percentage does not say: who the milestone waits for and what stays out of the count. */
const notes = figures => [
  figures.groups.todo > 0 && `A fazer: ${figures.groups.todo}`,
  figures.active.length > 0 && `Em andamento: ${figures.active.join(", ")}`,
  figures.person.length > 0 && `Espera uma pessoa: ${figures.person.join(", ")}`,
  figures.acceptance.length > 0 && `Aceite pendente: ${figures.acceptance.join(", ")}`,
  figures.deferred.length > 0 && `Adiadas: ${figures.deferred.join(", ")}`,
].filter(Boolean).join(" · ");

function overview(found) {
  const { total, milestones } = found;
  const waiting = ids => [String(ids.length), ids.join(", ")];
  return el("section", { class: "card", "aria-label": "Resumo do projeto" },
    el("div", { class: "percent num" }, share(total.percent)),
    el("p", {}, done(total)),
    stats(milestones.length > 0 && ["Milestones", `${found.concluded} de ${milestones.length}`, "concluídos"],
      ["Aceite pendente", ...waiting(total.acceptance)], ["Esperam uma pessoa", ...waiting(total.person)],
      ["Adiadas", String(total.deferred.length), "fora da porcentagem"]),
    bar(total),
    legend(Object.fromEntries(Object.entries(total.groups).map(([group, count]) =>
      [GROUPS[group][1], `${GROUPS[group][0]} · ${count}`]))),
    el("p", { class: "soft small" }, "A porcentagem conta tarefas, não esforço. As adiadas ficam fora."));
}

const task = item => el("div", {},
  el("p", {}, taskLink(item.id, item.title)),
  item.summary && el("p", { class: "soft small" }, item.summary),
  el("p", { class: "small" }, badge(GROUPS[item.group][2]),
    item.group === "done" && item.acceptance === "ACEITE_PENDENTE" && " · aceite pendente"));

function one(item, open) {
  const address = `${BASE}/${item.key}`;
  return el("section", { class: "card" },
    toggle(address, open, address, BASE, "milestone",
      el("span", {}, el("strong", {}, item.name), el("span", { class: "soft" }, item.goal)),
      el("span", {}, bar(item), el("span", { class: "soft small" }, notes(item))),
      el("span", { class: "figure" }, el("span", { class: "percent num" }, share(item.percent)),
        el("span", { class: "soft small num" }, item.counted ? `${item.groups.done} de ${item.counted}`
          : "sem tarefas a contar"))),
    address === open && frame(BASE, el("h3", {}, "Tarefas"),
      item.list.length ? el("div", { class: "grid" }, item.list.map(task))
        : empty("Nenhuma tarefa deste milestone está no backlog.")));
}

export default {
  id: "andamento",
  title: "Andamento",
  heading: () => "Andamento do projeto",
  path: () => "progress",
  opened: ([key]) => key && `${BASE}/${key}`,
  draw(found, page) {
    if (page.project !== project) {
      project = page.project;
      everything = false;
    }
    if (!found.total.tasks) return [card(null, null, empty("Nenhuma tarefa no formato do Flexus em docs/TASKS.md."))];
    const open = page.opened;
    const all = [...found.milestones, found.outside].filter(Boolean);
    const asked = item => `${BASE}/${item.key}` === open;
    const hidden = all.filter(item => item.hidden).length;
    const more = el("button", { class: "button", type: "button", "data-key": "andamento:concluidos" },
      everything ? "Esconder concluídos" : `Mostrar ${say.plural(hidden, "concluído", "concluídos")}`);
    more.addEventListener("click", () => {
      everything = !everything;
      page.redraw();
    });
    return [
      open && !all.some(asked) && notice("warning", "Este milestone não existe mais no roadmap."),
      overview(found),
      found.milestones.length > 0 && el("div", { class: "row spread filters" },
        el("h2", {}, "Milestones do roadmap"), hidden > 0 && more),
      // The milestone of the address stays in sight, also when it is finished.
      ...all.filter(item => everything || !item.hidden || asked(item)).map(item => one(item, open)),
    ];
  },
};
