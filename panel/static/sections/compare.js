// Which agent costs, takes and fails less in each step, with one point for each finished task.
import { el, svg } from "../dom.js";
import { ceiling, grid, linked, points, rules, scale } from "../charts.js";
import * as say from "../format.js";
import { agent, asTable, card, empty, number, table, taskLink } from "../parts.js";
import * as deliveries from "./deliveries.js";

const BASE = "#comparar/modelos";
const MEASURES = [
  ["cost", "Custo", say.usd], ["seconds", "Tempo de agente", say.duration],
  ["max_context_tokens", "Pico de contexto", say.count],
];
// Heights of the points of a strip, so that close values do not cover each other.
const LEVELS = [0, -12, 12, -6, 6];
const LABELS = 10;

// What the person chose. It survives a new reading and means nothing in another project.
let project = null;
let chosen;
const forget = () => { chosen = { workflow: "all", measure: "cost", focus: null, pin: null }; };

const keyOf = item => `${item.model}/${item.effort}`;
const named = item => agent(item);
const workflowName = name => say.WORKFLOWS[name] || "sem workflow";
const measured = (value, show) => (value == null ? say.UNMEASURED : show(value));
const review = approved => (approved == null ? "sem revisão" : approved
  ? "aprovada na primeira revisão" : "reprovada na primeira revisão");
const corrections = value => say.plural(value, "correção", "correções");

function described(point) {
  return `${point.task} · ${workflowName(point.workflow)} · ${named(point)}: `
    + `${measured(point.cost, say.usd)}, ${measured(point.seconds, say.duration)}, `
    + `pico de ${measured(point.max_context_tokens, say.count)} tokens, ${review(point.approved)}, `
    + `${corrections(point.corrections)}`;
}

/** The difference of a median, said with the word of each direction. */
function difference(share, less, more) {
  if (share == null) return null;
  return Math.abs(share) < 0.005 ? "o mesmo" : `${say.percent(Math.abs(share))} ${share < 0 ? less : more}`;
}

function headline({ compared }, stage, minimum, workflow) {
  const within = workflow === "all" ? "" : ` do workflow ${say.WORKFLOWS[workflow]}`;
  if (!compared) return `Ainda não há dois agentes com ${minimum} tarefas no ${stage}${within}`;
  const cost = difference(compared.cost, "menos", "mais");
  const time = difference(compared.seconds, "menos tempo", "mais tempo");
  const parts = [cost && `custou ${cost}`, time && `levou ${time}`].filter(Boolean);
  if (!parts.length) return `No ${stage}${within}, não há custo nem tempo para comparar os dois agentes`;
  return `No ${stage}${within}, ${named(compared.agent)} ${parts.join(" e ")} que ${named(compared.against)}`;
}

/** A button of a choice that only the page keeps. */
function option(pressed, key, pick, attributes, ...children) {
  return el("button", {
    type: "button", "aria-pressed": String(pressed), "data-key": `comparar:${key}`, on: { click: pick }, ...attributes,
  }, ...children);
}

/** One line for each agent, with its three strips, which share the scale of each measure. */
function matrix(view, found, tops, focus, link, { redraw, minimum }) {
  const row = line => {
    const own = found.filter(point => keyOf(point) === keyOf(line));
    const strip = ([key, label, show]) => {
      const list = own.filter(point => point[key] != null).map((point, index) => ({
        key: point.task, x: point[key] / tops[key], y: 0.5, dy: LEVELS[index % LEVELS.length],
        strong: keyOf(line) === focus, text: `${label}: ${described(point)}`,
      }));
      const middle = line.medians[key];
      return el("div", { class: "strip" }, rules(),
        middle != null && el("div", { class: "middle", css: { left: `${middle / tops[key] * 100}%` } },
          el("span", { class: "num" }, show(middle))),
        points(list, link, `comparar:${keyOf(line)}:${key}`));
    };
    const pick = () => { chosen.focus = keyOf(line); redraw(); };
    return el("div", { class: "versus" },
      option(keyOf(line) === focus, keyOf(line), pick, { class: "who" },
        el("strong", {}, el("span", { class: `hollow${keyOf(line) === focus ? " strong" : ""}` }), line.model
          || "modelo não informado"),
        el("span", { class: "soft small" }, say.effortName(line.effort)),
        el("span", { class: "soft small" }, say.plural(line.tasks, "tarefa", "tarefas"),
          line.tasks < minimum && ", amostra pequena")),
      MEASURES.map(strip),
      el("div", {},
        el("strong", { class: "num" }, line.reviewed ? `${line.approved} de ${line.reviewed}` : say.NONE),
        el("div", { class: "soft small" }, corrections(line.corrections))));
  };
  return el("div", { class: "scroll", "data-flow": "comparar" }, el("div", { class: "matrix" },
    el("div", { class: "versus" }, el("span", {}, "Modelo e esforço"),
      MEASURES.map(([, label]) => el("span", {}, label)), el("span", {}, "Aprovadas na primeira revisão")),
    view.agents.map(row),
    el("div", { class: "versus" }, el("span", {}),
      MEASURES.map(([key, , show]) => scale(tops[key], show)), el("span", {}))));
}

/** The chosen measure task by task, with the median of the latest ones. */
function evolution(view, found, tops, focus, link, recent, redraw) {
  const [key, label, show] = MEASURES.find(([name]) => name === chosen.measure);
  const byTask = new Map(found.map(point => [point.task, point]));
  const series = view.evolution[key];
  const x = index => (index + 0.5) / series.length;
  const path = series.map(({ median }, index) => median != null && [x(index) * 100, 100 - median / tops[key] * 100])
    .filter(Boolean).map((at, index) => `${index ? "L" : "M"}${at[0].toFixed(2)} ${at[1].toFixed(2)}`).join(" ");
  const list = series.map(({ task }, index) => {
    const point = byTask.get(task);
    return {
      key: task, x: x(index), y: point[key] / tops[key], strong: keyOf(point) === focus,
      text: `${label}: ${described(point)}`,
    };
  });
  const every = Math.ceil(series.length / LABELS);
  return [
    el("div", { class: "row" }, MEASURES.map(([name, title]) => option(name === key, name,
      () => { chosen.measure = name; redraw(); }, { class: `button${name === key ? " primary" : ""}` }, title))),
    series.length ? el("div", { class: "scroll", "data-flow": "evolucao" }, el("div", { class: "plot" }, grid(tops[key], show),
      svg("svg", { class: "trend", viewBox: "0 0 100 100", preserveAspectRatio: "none", "aria-hidden": "true" },
        svg("path", { d: path || "M0 0" })),
      points(list, link, "comparar:evolucao"),
      series.map(({ task }, index) => (series.length - 1 - index) % every === 0
        && el("span", { class: "ran", "aria-hidden": "true", css: { left: `${x(index) * 100}%` } }, task))))
      : empty("Nenhuma tarefa tem esta medida."),
    series.length > 0 && series.length < recent && empty(`A mediana começa com ${recent} tarefas medidas.`),
  ];
}

/** What is not in the lines, so that nobody takes the charts for every task. */
function left(view, unfinished) {
  const without = MEASURES.filter(([key]) => view.missing[key].length)
    .map(([key, label]) => el("li", {}, `${label} não medido, fora do gráfico: ${view.missing[key].join(", ")}.`));
  const items = [
    view.mixed.length > 0 && el("li", {}, "Mais de um agente na mesma etapa, fora das linhas e das medianas:",
      el("ul", {}, view.mixed.map(item => el("li", {}, taskLink(item.task), `: ${item.agents.map(named).join(" e ")}`)))),
    without,
    unfinished.length > 0 && el("li", {}, `Tarefas ainda não concluídas: ${unfinished.join(", ")}.`),
    el("li", {}, "O experimento repete as mesmas tarefas e não entra."),
  ];
  return card("O que ficou de fora", null, el("ul", {}, items));
}

function tabs(label, items) {
  return el("nav", { class: "tabs", "aria-label": label },
    items.map(([href, current, text]) => el("a", { href, "aria-current": current && "page" }, text)));
}

const kinds = current => tabs("O que comparar", [[BASE, current === "modelos", "Modelos"],
  [deliveries.BASE, current === "tarefas", "Tarefas"]]);
const byTasks = argument => argument[0] === "tarefas";

function models(all, page) {
  if (page.project !== project) {
    project = page.project;
    forget();
  }
  const roles = Object.keys(all.roles);
  if (!roles.length) return [kinds("modelos"), card(null, null, empty("Ainda não há etapa concluída para comparar."))];
  const asked = page.argument[1];
  const role = asked || (all.roles.developer ? "developer" : roles[0]);
  const stages = tabs("Etapa", roles.map(name => [`${BASE}/${name}`, name === role, say.ROLE_NAMES[name]]));
  const known = Object.keys(say.WORKFLOWS);
  const filter = el("select", { "data-key": "comparar:workflow" },
    el("option", { value: "all" }, "Todos"),
    known.map(name => el("option", { value: name }, say.WORKFLOWS[name])));
  filter.value = chosen.workflow;
  filter.addEventListener("change", () => { chosen.workflow = filter.value; page.redraw(); });
  const choices = el("div", { class: "row spread" }, stages, el("label", { class: "filters" }, "Workflow ", filter));
  const stage = say.ROLE_NAMES[role] || role;
  const entry = all.roles[role];
  const view = entry && entry.views[chosen.workflow];
  if (!view) {
    const within = chosen.workflow === "all" ? "" : ` do workflow ${say.WORKFLOWS[chosen.workflow]}`;
    return [kinds("modelos"), choices, card(null, null, empty(`Não há tarefa concluída no ${stage}${within}.`))];
  }
  const found = entry.points.filter(point => chosen.workflow === "all" || point.workflow === chosen.workflow);
  const tops = Object.fromEntries(MEASURES.map(([key]) =>
    [key, ceiling(Math.max(0, ...found.map(point => point[key] || 0)))]));
  // The agent in focus is the one chosen or, without it, the one of the latest task.
  const present = view.agents.map(keyOf);
  const focus = present.includes(chosen.focus) ? chosen.focus : found.length ? keyOf(found[found.length - 1]) : null;
  const readouts = [el("div", { class: "readout", "aria-live": "polite" }), el("div", { class: "readout" })];
  const byTask = new Map(found.map(point => [point.task, point]));
  const link = linked({
    pinned: byTask.has(chosen.pin) ? chosen.pin : null,
    pin: key => { chosen.pin = key; },
    say: key => {
      const text = key ? described(byTask.get(key))
        : "Passe o mouse sobre um ponto para achar a mesma tarefa em todos os gráficos. Clique para fixar.";
      // The same text again would be announced again.
      for (const node of readouts) if (node.textContent !== text) node.textContent = text;
    },
  });
  const first = card(headline(view, stage, all.minimum, chosen.workflow),
    "Cada ponto é uma tarefa, e o traço é a mediana. As tarefas são diferentes, então isso não prova que um modelo é "
      + "melhor.",
    found.length ? matrix(view, found, tops, focus, link, { redraw: page.redraw, minimum: all.minimum })
      : empty("Nenhuma tarefa desta etapa usou um só agente."),
    readouts[0]);
  const current = view.agents.find(line => keyOf(line) === focus);
  const second = found.length > 0 && card(`Evolução do ${stage}, tarefa a tarefa`,
    `${named(current)} em destaque, com o ponto cheio, e os outros vazados. A linha é a mediana das ${all.recent} `
      + "últimas tarefas.",
    evolution(view, found, tops, focus, link, all.recent, page.redraw), readouts[1]);
  const rows = found.map(point => [taskLink(point.task), workflowName(point.workflow), named(point),
    measured(point.cost, say.usd), measured(point.seconds, say.duration),
    measured(point.max_context_tokens, say.count), review(point.approved), String(point.corrections)]);
  link.start();
  return [kinds("modelos"), choices, first, second, left(view, all.unfinished),
    found.length > 0 && card(null, null, asTable("comparar", ["Tarefa", "Workflow", "Agente", number("Custo"),
      number("Tempo de agente"), number("Pico de contexto"), "Primeira revisão", number("Correções")], rows))];
}

export default {
  id: "comparar",
  title: "Comparar",
  path: argument => (byTasks(argument) ? deliveries.path(argument) : "comparison"),
  opened: argument => (byTasks(argument) ? deliveries.opened(argument) : null),
  // Another pair is read again without starting the page over.
  same: (before, after) => byTasks(before) && byTasks(after),
  draw: (all, page) => (byTasks(page.argument) ? [kinds("tarefas"), deliveries.draw(all, page)] : models(all, page)),
};
