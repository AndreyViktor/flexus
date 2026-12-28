// The past cycles of the project, each one a line of boxes. The diagram of a task opens under its cycle.
// The address is #ciclos/{cycle}/{box}/{step or session}, and everything after the tab is optional.
import { el } from "../dom.js";
import * as say from "../format.js";
import { detail, frame, stepDetail } from "../detail.js";
import { badge, card, diagram, empty, notice, stats, summary, taskLink } from "../parts.js";
import { gateList } from "../rounds.js";

const BASE = "#ciclos";
const TASK = /^T\d{3}$/;
const SESSION = /^\d+$/;
const SHOWN = 10;
const HALTED = ["stopped", "lost", "paused", "cancelled"];
const FILTERS = {
  all: ["Todos os ciclos", () => true], done: ["Concluídos", cycle => cycle.state === "finished"],
  halted: ["Que pararam", cycle => HALTED.includes(cycle.state)],
};
const NONE_USED = { used: 0, limit: null };

// What the person chose. It survives a new reading and means nothing in another project.
let project = null;
let filter = "all";
let everything = false;

const measured = (value, show) => (value == null ? say.UNMEASURED : show(value));
/** The name that a box has in an address. */
const named = step => ({ resumed: "retomada", check: "conferencia", stop: "parada", task: step.id })[step.kind];
const boxes = cycle => [cycle.resumed, cycle.check, ...cycle.tasks.filter(task => task.state !== "ahead"), cycle.stop,
  ...cycle.tasks.filter(task => task.state === "ahead")].filter(Boolean);
const address = (...parts) => [BASE, ...parts].join("/");

function headline(cycle) {
  if (!cycle.tasks.length) return "Nenhuma tarefa começou";
  // Without the result of one task, a count of the finished ones would take the unknown as not done.
  if (cycle.tasks.some(task => task.state === "unrecorded")) {
    return `${say.plural(cycle.tasks.length, "tarefa", "tarefas")}, resultado não registrado`;
  }
  const done = cycle.tasks.filter(task => task.state === "done").length;
  return `${done} de ${say.plural(cycle.tasks.length, "tarefa concluída", "tarefas concluídas")}`;
}

function ending(cycle) {
  if (!cycle.state) return el("span", { class: "soft" }, "O fim do ciclo não foi registrado.");
  return badge(cycle.state, cycle.cause);
}

function figures(cycle) {
  const without = key => cycle.without[key] > 0 && `${say.sessionsOf(cycle.without[key])} sem medida`;
  return stats(["Duração", measured(cycle.seconds, say.duration),
    without("seconds") || (cycle.waited && `com ${say.duration(cycle.waited)} de espera pela vez dos gates`)],
  ["Custo", measured(cycle.cost, say.usd), without("cost")]);
}

/** What the open box has to say: the diagram of a task or the facts of the other boxes. */
function inside(cycle, step, page, rest) {
  const closed = address(cycle.cycle);
  const here = address(cycle.cycle, named(step));
  const title = el("h3", {}, step.kind === "task" ? taskLink(step.id, step.title) : say.STEP_NAMES[step.id]);
  if (step.kind !== "task") {
    const facts = step.kind === "check" ? [step.failed.length > 0 && `Reprovaram: ${step.failed.join(", ")}.`]
      : step.kind === "resumed" ? [`Parada anterior: ${step.cause ? say.cause(step.cause) : "causa não registrada"}, `
        + `${say.moment(step.stopped_at)}.`]
        : [step.lost ? "O Runner não existe mais e não registrou o fim."
          : `Causa: ${step.cause ? say.cause(step.cause) : "não registrada"}.`,
        step.task ? `Onde: ${step.task}${step.step ? `, na etapa ${say.STEP_NAMES[step.step] || step.step}` : ""}.`
          : "Onde: entre uma tarefa e outra.", `Quando: ${say.moment(step.at)}.`,
        step.waited != null && `O ciclo seguinte começou ${say.duration(step.waited)} depois.`];
    return frame(closed, title, summary(step), facts.filter(Boolean).map(text => el("p", {}, text)),
      step.kind === "check" && step.runs[0].gates && gateList(`ciclos/${cycle.cycle}`, step.runs[0].gates));
  }
  const { open } = page;
  if (step.state === "ahead") return frame(closed, title, summary(step));
  if (!open || open.cycle !== cycle.cycle || open.task !== step.id) return null;
  const data = open.diagram;
  const asked = item => (page.chosen
    ? item.kind === "role" && item.runs.some(run => `${run.cycle}/${step.id}/${run.number}` === page.chosen)
    : rest === item.id);
  const chosen = data.steps.find(asked);
  const { corrections, recoveries } = data;
  const inner = diagram(data, {
    flow: `ciclos-${cycle.cycle}-${step.id}`, label: `Etapas de ${step.id} neste ciclo`,
    link: item => {
      const last = item.kind === "role" && item.runs[item.runs.length - 1];
      const to = last && last.number != null ? String(last.number) : item.id;
      return {
        key: `${here}/${item.id}`, open: asked(item), closed: here, address: `${here}/${to}`,
      };
    },
  });
  const used = (corrections.used > 0 || recoveries.used > 0) && empty(
    `Correções: ${corrections.used} de ${corrections.limit ?? say.NONE} · recuperações: ${recoveries.used} de `
    + `${recoveries.limit ?? say.NONE}. Os limites valem para a entrega inteira, até este ciclo.`);
  const under = page.chosen ? detail(page, here, step.id, chosen, BASE)
    : chosen && stepDetail(step.id, chosen, here, null, BASE);
  return frame(closed, title, used, inner, under);
}

function one(cycle, page) {
  const [asked, box, rest] = page.argument;
  const here = asked === cycle.cycle;
  const list = boxes(cycle);
  const step = here && list.find(item => named(item) === box);
  const data = { steps: list, at: null, since: null, corrections: NONE_USED, recoveries: NONE_USED };
  const line = list.length > 0 && diagram(data, {
    flow: `ciclos-${cycle.cycle}`, label: `Ciclo de ${say.moment(cycle.started_at)}`,
    link: item => ({
      key: address(cycle.cycle, named(item)), open: item === step, closed: address(cycle.cycle),
      address: address(cycle.cycle, named(item)),
    }),
  });
  const linked = (name, text) => name && el("a", { href: address(name), "data-key": `${cycle.cycle}/${text}` }, text);
  return el("section", { class: `card${cycle.state === "running" ? " live" : ""}` },
    el("div", { class: "row spread" },
      el("h2", {}, el("a", { href: address(cycle.cycle), "data-key": address(cycle.cycle) },
        `${say.moment(cycle.started_at)} · ${headline(cycle)}`)),
      el("span", {}, ending(cycle))),
    (cycle.continues || cycle.continued_by) && el("p", { class: "row" },
      linked(cycle.continues, "← Ciclo que este continua"),
      linked(cycle.continued_by, "Ciclo que continuou este →")),
    cycle.state === "running" && el("p", {}, el("a", { href: "#status" }, "Acompanhar em Status")),
    figures(cycle), line,
    cycle.missing.length > 0 && empty(`O registro deste ciclo não informa: `
      + `${cycle.missing.map(code => say.MISSING[code]).join("; ")}.`),
    step && inside(cycle, step, page, rest));
}

/** Whether the address points to something that the records still have. */
function known(cycles, [name, box]) {
  if (!name) return true;
  const cycle = cycles.find(item => item.cycle === name);
  return Boolean(cycle && (!box || boxes(cycle).some(item => named(item) === box)));
}

export default {
  id: "ciclos",
  title: "Ciclos",
  path: ([name, task]) => (name && TASK.test(task) ? `cycles/${name}/${task}` : "cycles"),
  chosen: ([name, task, step]) => TASK.test(task) && SESSION.test(step) && `${name}/${task}/${step}`,
  opened: parts => parts.length > 0 && !(parts.length === 3 && SESSION.test(parts[2])) && `${BASE}/${parts.join("/")}`,
  // Opening another box keeps the list on the page while it is read.
  same: () => true,
  // The data-key of a box is its own address, and a session belongs to the box of its role.
  box: (found, asked) => (asked.startsWith(BASE) ? asked : null),
  draw(found, page) {
    if (page.project !== project) {
      project = page.project;
      filter = "all";
      everything = false;
    }
    const { cycles } = found;
    const [name] = page.argument;
    if (!cycles.length) return [card(null, null, empty("Nenhum ciclo registrado neste projeto."))];
    const field = el("select", { "aria-label": "Mostrar", "data-key": "ciclos:filtro" },
      Object.entries(FILTERS).map(([value, [label]]) =>
        el("option", { value, selected: value === filter }, label)));
    field.addEventListener("change", () => {
      filter = field.value;
      field.blur();
      page.redraw();
    });
    const some = cycles.filter(FILTERS[filter][1]);
    // The cycle of the address stays in sight, also when the filter or the limit would leave it out.
    const shown = cycles.filter(cycle => cycle.cycle === name
      || (some.includes(cycle) && (everything || some.indexOf(cycle) < SHOWN)));
    const more = el("button", { class: "button", type: "button", "data-key": "ciclos:todos" },
      everything ? "Mostrar só os recentes" : `Mostrar os ${some.length}`);
    more.addEventListener("click", () => {
      everything = !everything;
      page.redraw();
    });
    return [
      !known(cycles, page.argument) && notice("warning", "Este endereço não existe mais nos registros."),
      el("div", { class: "row filters" }, field,
        el("span", { class: "soft" }, `${some.length} de ${say.plural(cycles.length, "ciclo", "ciclos")}. `
          + "O experimento não entra.")),
      ...shown.map(cycle => one(cycle, { ...page, open: found.open })),
      some.length > SHOWN && el("div", { class: "more" }, more),
    ];
  },
};
