// Why one task cost more than another: where each one stands, the difference of a pair and the heat map by step.
// The address is #estatisticas/tarefas/{first}/{second}/{measure}/{task}/{role}, and everything after the tab is optional.
import { el, tip } from "../dom.js";
import { ceiling, dumbbells, grid, heat, heatCell, heatLegend, linked, points, scale } from "../charts.js";
import * as say from "../format.js";
import { agent, asTable, card, empty, notice, number, taskLink } from "../parts.js";
import { stepDetail, stepSummary } from "../step.js";

const BASE = "#estatisticas/tarefas";
const MEASURES = {
  custo: { key: "cost", label: "Custo", show: say.usd },
  tempo: { key: "seconds", label: "Tempo de agente", show: say.duration },
  contexto: { key: "max_context_tokens", label: "Pico de contexto", show: say.count },
};
const TASK = /^T\d{3}$/;
const SHOWN = 12;

// Whether every task is in the heat map. It survives a new reading and means nothing in another project.
let project = null;
let everything = false;

const path = ([, first, second]) => `comparison/tasks${TASK.test(first) && TASK.test(second)
  ? `/${first}/${second}` : ""}`;

/** The name of the cell that opens a step. It does not change with the pair or the measure. */
const stepKey = (task, role) => `comparar:etapa:${task}:${role}`;
const opened = ([, , , , task, role]) => (task && role ? stepKey(task, role) : null);

const address = (pair, measure, task, role) => [BASE, ...(pair || ["-", "-"]), measure,
  ...(task && role ? [task, role] : [])].join("/");
/** The oldest of the pair leaves, and the chosen task comes in as the second one. */
const including = (pair, task) => (!pair || pair.includes(task) ? pair : [pair[1], task]);

const workflowName = name => say.WORKFLOWS[name] || "sem workflow";
const measured = (value, show) => (value == null ? say.UNMEASURED : show(value));
const corrections = value => (value == null ? "correções não medidas"
  : say.plural(value, "correção", "correções"));
const described = item => `${item.id} · ${workflowName(item.workflow)}: ${measured(item.values.cost, say.usd)}, `
  + `${measured(item.values.seconds, say.duration)}, ${corrections(item.corrections)}`;
const shape = name => (say.WORKFLOWS[name] ? name : "unknown");

function measures(view) {
  return el("nav", { class: "tabs", "aria-label": "Medida" }, Object.entries(MEASURES).map(([name, { label }]) =>
    el("a", {
      href: address(view.pair, name, view.task, view.role), "data-key": `comparar:medida:${name}`,
      "aria-current": name === view.measure && "page",
    }, label)));
}

function scatter({ tasks }, view) {
  const known = tasks.filter(item => item.values.cost != null && item.values.seconds != null)
    .sort((first, second) => first.values.seconds - second.values.seconds);
  const out = tasks.filter(item => !known.includes(item));
  const cost = ceiling(Math.max(0, ...known.map(item => item.values.cost)));
  const seconds = ceiling(Math.max(0, ...known.map(item => item.values.seconds)));
  const readout = el("div", { class: "readout", "aria-live": "polite" });
  const byTask = new Map(known.map(item => [item.id, item]));
  const choose = task => {
    if (view.pair) location.hash = address(including(view.pair, task), view.measure, view.task, view.role);
  };
  const link = linked({
    pinned: null, pin: choose, marked: view.pair || [],
    say: key => {
      const text = key ? described(byTask.get(key)) : "Passe o mouse sobre um ponto para ver a tarefa.";
      if (readout.textContent !== text) readout.textContent = text;
    },
  });
  const present = [...new Set(known.map(item => shape(item.workflow)))];
  const list = known.map(item => ({
    key: item.id, x: item.values.seconds / seconds, y: item.values.cost / cost, shape: shape(item.workflow),
    named: Boolean(view.pair && view.pair.includes(item.id)), text: described(item),
  }));
  const chart = known.length ? el("div", { class: "scroll", "data-flow": "dispersao" },
    el("div", { class: "plot scatter" }, grid(cost, say.usd), points(list, link, "comparar:dispersao"),
      scale(seconds, say.duration), el("span", { class: "axis soft small", "aria-hidden": "true" }, "Tempo de agente")))
    : empty("Nenhuma tarefa tem custo e tempo medidos.");
  link.start();
  return card("Custo e tempo de cada tarefa",
    "Cada ponto é uma tarefa concluída. As tarefas são diferentes, então isso não prova que um workflow ou um modelo "
      + "é melhor. Escolha um ponto para levá-lo ao par: o mais antigo dos dois sai.",
    el("div", { class: "row legend" }, ["lightweight", "standard", "critical", "unknown"]
      .filter(name => present.includes(name)).map(name =>
        el("span", {}, el("span", { class: `shape shape-${name}` }), workflowName(name)))),
    chart, readout,
    out.length > 0 && empty(`${say.plural(out.length, "tarefa", "tarefas")} fora do gráfico, sem custo ou tempo `
      + `medido em todas as sessões: ${out.map(item => item.id).join(", ")}.`));
}

function headline([first, second], { key, label, show }, found) {
  if (!found) {
    const without = [first, second].filter(item => item.values[key] == null).map(item => item.id);
    return [`Sem diferença de ${label.toLowerCase()} entre ${first.id} e ${second.id}`,
      `Não medido em todas as sessões de ${without.join(" e ")}.`];
  }
  const { change, step } = found;
  const size = show(Math.abs(change));
  const said = !change ? `${first.id} e ${second.id} ${{
    cost: "custaram o mesmo", seconds: "levaram o mesmo tempo", max_context_tokens: "tiveram o mesmo pico",
  }[key]}` : {
    cost: `${second.id} custou ${size} a ${change > 0 ? "mais" : "menos"} que ${first.id}`,
    seconds: `${second.id} levou ${size} a ${change > 0 ? "mais" : "menos"} que ${first.id}`,
    max_context_tokens: `${second.id} teve um pico ${size} ${change > 0 ? "maior" : "menor"} que o de ${first.id}`,
  }[key];
  const peak = key === "max_context_tokens";
  if (!step) return [said, peak ? "Sem diferença de pico, nenhuma etapa é apontada." : "Nenhuma etapa mudou."];
  const without = [first, second].find(item => !item.cells[step]);
  const lead = peak ? `O pico de ${(change > 0 ? second : first).id}, o maior, é da etapa`
    : change ? "A etapa que mais pesou foi" : "A etapa que mais mudou foi";
  return [said, `${lead} ${say.ROLE_NAMES[step]}.` + (without ? ` ${without.id} não tem essa etapa.` : "")];
}

/** The agents of a step of a task, or the words that say that the task does not have it. */
function agentsOf(item, role) {
  const step = item.steps.find(found => found.role === role);
  return step ? step.agents.map(agent).join(" e ") : "sem esta etapa";
}

/** A value of a step: absent and not measured are words, and never zero. */
function valueOf(item, role, key) {
  if (!item.cells[role]) return { value: null, text: "não tem", level: null };
  const cell = item.cells[role][key];
  return cell ? { value: cell.value, level: cell.level } : { value: null, text: say.UNMEASURED, level: null };
}

function difference({ tasks, pair }, view) {
  if (!pair) return card("Faltam duas tarefas concluídas para comparar", null);
  const measure = MEASURES[view.measure];
  const { key, show } = measure;
  const both = view.pair.map(name => tasks.find(item => item.id === name));
  const found = pair.difference[key];
  const [title, note] = headline(both, measure, found);
  const roles = say.ROLES.filter(role => both.some(item => item.cells[role]));
  const rows = roles.map(role => {
    const values = both.map(item => valueOf(item, role, key));
    const agents = both.map(item => agentsOf(item, role));
    return {
      label: say.ROLE_NAMES[role], ends: values.map(item => item.value),
      text: values.map(item => (item.value == null ? item.text : show(item.value))).join(" → "),
      about: agents[0] === agents[1] ? agents[0] : agents.join(" → "),
      note: found && found.step === role && "mais pesou",
    };
  });
  return card(title, `${note} ${measure.label} por etapa.`,
    el("div", { class: "choices" }, both.map((item, index) => el("div", {},
      el("div", {}, el("span", { class: `hollow${index ? " strong" : ""}` }), taskLink(item.id)),
      el("strong", { class: "num" }, measured(item.values[key], show)),
      el("div", { class: "soft small" }, `${workflowName(item.workflow)} · ${corrections(item.corrections)}`)))),
    dumbbells(rows, Math.max(0, ...rows.flatMap(row => row.ends.map(value => value || 0)))));
}

function map({ tasks, limits }, view, redraw) {
  const { key, label, show } = MEASURES[view.measure];
  const roles = say.ROLES.filter(role => tasks.some(item => item.cells[role]));
  // The tasks of the pair and the open one stay in sight, also when they are not among the latest.
  const shown = tasks.filter((item, index) => everything || index < SHOWN || item.id === view.task
    || (view.pair && view.pair.includes(item.id)));
  const name = item => (view.pair ? el("a", {
    href: address(including(view.pair, item.id), view.measure, view.task, view.role),
    "data-key": `comparar:nome:${item.id}`, "aria-label": `Comparar ${item.id}`,
  }, item.id) : item.id);
  const stepLink = (item, role) => {
    const open = view.task === item.id && view.role === role;
    return {
      href: open ? address(view.pair, view.measure) : address(view.pair, view.measure, item.id, role),
      key: stepKey(item.id, role), open,
    };
  };
  const cell = (item, role) => {
    const { value, text, level } = valueOf(item, role, key);
    const step = item.steps.find(found => found.role === role);
    if (!step) return heatCell(text);
    const written = value == null ? text : show(value);
    const about = stepSummary(item, step);
    return tip(heatCell(written, level, stepLink(item, role), `${label}: ${written}\n${about}`),
      `${label}: ${written}\n${about}`);
  };
  const under = item => view.task === item.id && stepDetail(item, view.role,
    { closed: address(view.pair, view.measure), address: role => stepLink(item, role) });
  const more = el("button", { class: "button", type: "button", "data-key": "comparar:todas" },
    everything ? "Mostrar só as recentes" : `Mostrar as ${tasks.length}`);
  more.addEventListener("click", () => {
    everything = !everything;
    redraw();
  });
  const missing = view.task && !tasks.some(item => item.id === view.task && item.cells[view.role]);
  const head = [{ label: "Tarefa" }, { label: "Workflow" }, ...roles.map(role => ({ label: say.ROLE_NAMES[role] })),
    number("Total"), number("Correções")];
  return card("Onde cada tarefa pesou",
    `${label} por etapa, da tarefa que rodou por último à mais antiga. A cor mais forte é o valor maior. O nome leva a `
      + "tarefa ao par, e uma etapa abre os detalhes dela.",
    heatLegend(limits[key], show),
    missing && empty("A etapa deste endereço não está nos registros contados aqui."),
    heat(head, shown.map(item => ({
      picked: Boolean(view.pair && view.pair.includes(item.id)), under: under(item),
      cells: [name(item), workflowName(item.workflow), ...roles.map(role => cell(item, role)),
        measured(item.values[key], show), item.corrections == null ? say.NONE : String(item.corrections)],
    })), "mapa"),
    tasks.length > SHOWN && el("div", { class: "more" }, more));
}

function everyTask({ tasks }) {
  const lines = tasks.some(item => item.per_thousand_lines != null);
  return card(null, null, asTable("comparar-tarefas", ["Tarefa", "Workflow", number("Custo"),
    number("Tempo de agente"), number("Pico de contexto"), number("Refeito"), number("Sessões"),
    ...(lines ? [number("Por mil linhas de produto e teste")] : []), number("Correções")],
  tasks.map(item => [taskLink(item.id), workflowName(item.workflow), measured(item.values.cost, say.usd),
    measured(item.values.seconds, say.duration), measured(item.values.max_context_tokens, say.count),
    measured(item.again, say.usd), String(item.sessions), ...(lines ? [say.usd(item.per_thousand_lines)] : []),
    item.corrections == null ? say.NONE : String(item.corrections)])));
}

/** What is not in the charts, so that nobody takes them for every task. */
function left({ unfinished }) {
  return card("O que ficou de fora", null, el("ul", {},
    unfinished.length > 0 && el("li", {}, "Tarefas ainda não concluídas, com etapas que ainda crescem: ",
      unfinished.map((name, index) => [index > 0 && ", ", taskLink(name)]), "."),
    el("li", {}, "O experimento repete as mesmas tarefas e não entra.")));
}

function draw(all, page) {
  if (page.project !== project) {
    project = page.project;
    everything = false;
  }
  const [, , , asked, task, role] = page.argument;
  // The pair is the one of the answer, which may still be the one before the address while it is read.
  const view = { pair: all.pair && all.pair.tasks, measure: MEASURES[asked] ? asked : "custo", task, role };
  const warning = all.unknown.length > 0 && notice("warning", `${all.unknown.join(", ")}: não serve para o par, porque `
    + "não é uma tarefa concluída deste projeto ou está repetida."
    + (view.pair ? " O par mostrado é o das duas que rodaram por último." : ""));
  if (!all.tasks.length) {
    return [warning, card(null, null, empty("Ainda não há tarefa concluída para comparar.")), left(all)];
  }
  return [warning, measures(view), el("div", { class: "pair" }, scatter(all, view), difference(all, view)),
    map(all, view, page.redraw), everyTask(all), left(all)];
}

export default {
  id: "tarefas",
  title: "Tarefas",
  path,
  opened,
  // Another pair is read again without starting the page over.
  same: true,
  draw,
};
