// Where the money went, and which part of it can be reduced.
import { el } from "../dom.js";
import { bars, legend } from "../charts.js";
import * as say from "../format.js";
import { asTable, card, empty, number, stats, table, taskLink } from "../parts.js";
import { stepDetail, stepSummary } from "../step.js";

const VIEWS = { entregas: ["delivery", "Entregas"], experimento: ["experiment", "Experimento"], tudo: ["all", "Tudo"] };
const WHY = {
  write: "contexto novo, na primeira leitura", read: "contexto que volta a cada resposta",
  output: "o que o modelo escreve", input: "o que ficou fora do cache",
};
const SHOWN = 12;
let everything = false;

const byRole = (roles, label) => say.ROLES.filter(name => roles[name]).map(name => ({
  color: name, value: roles[name], text: `${label} · ${say.ROLE_NAMES[name]}\n${say.usd(roles[name])}`,
}));
const sum = roles => say.total(Object.values(roles));
/** The second review only exists in the workflow that asks for it, so a step without cost has no column. */
const present = list => say.ROLES.filter(name => list.some(roles => roles[name]));
const cells = (names, roles) => names.map(name => say.usd(roles[name]));
const heads = names => names.map(name => number(say.ROLE_NAMES[name]));
const colors = names => Object.fromEntries(names.map(name => [name, say.ROLE_NAMES[name]]));

function against(now, { cost, of }) {
  const change = now / cost - 1;
  const how = Math.abs(change) < 0.01 ? "o mesmo" : `${say.percent(Math.abs(change))} ${change > 0 ? "mais" : "menos"}`;
  return `${how} que nas ${of} anteriores, de ${say.usd(cost)}`;
}

/** The total follows how many tasks ran. The median of a delivery tells whether each one costs more or less. */
function totals(found) {
  const { all, recent, before, workflow } = found.typical;
  const several = Object.keys(found.workflows).length > 1 && ` do workflow ${say.WORKFLOWS[workflow]}`;
  return card(null, null,
    stats(all.of > 0 && ["Entrega típica", say.usd(all.cost), `mediana de ${all.of} concluídas${several || ""}`],
      before && [`Últimas ${recent.of} entregas`, say.usd(recent.cost), against(recent.cost, before)],
      ["Sessão típica", say.usd(found.median_session), "mediana"],
      ["Total", say.usd(found.total), say.sessionsOf(found.sessions)],
      ["Entrada lida do cache", say.percent(found.cache_share)],
      found.without_cost > 0 && ["Sessões sem custo", String(found.without_cost), "fora das somas"]),
    empty("Valor da tabela da API, informado pelo harness. Na assinatura ele mede uso da cota e não uma cobrança."));
}

/** What the choice of a workflow costs, once more than one has a finished delivery. */
function byWorkflow({ workflows }) {
  const rows = Object.entries(workflows);
  return rows.length > 1 && card("Entrega típica de cada workflow",
    "Medianas das concluídas. As tarefas são diferentes, então a tabela mostra o que cada workflow custou, e não qual "
      + "é melhor.",
    table(["Workflow", number("Entregas"), number("Custo"), number("Tempo de agente"),
      number("Primeira revisão aprovada"), number("Correções")],
    rows.map(([name, item]) => [say.WORKFLOWS[name], String(item.of), say.usd(item.cost), say.duration(item.seconds),
      item.reviewed ? `${item.approved} de ${item.reviewed}` : say.NONE, String(item.corrections)])));
}

function composition({ cost, roles }, whole) {
  if (!cost) return null;
  const names = present([Object.fromEntries(Object.entries(roles).map(([name, parts]) => [name, sum(parts)]))]);
  const kinds = Object.keys(say.TOKENS).map(kind => {
    const own = Object.fromEntries(Object.entries(roles).map(([name, parts]) => [name, parts[kind]]));
    return { kind, label: say.TOKENS[kind], own, value: sum(own) };
  });
  const context = kinds.filter(({ kind }) => kind !== "output").reduce((all, { value }) => all + value, 0);
  const note = `${say.percent(context / cost)} do custo é contexto que o agente recebe, e o resto é o que ele escreve. `
    + "Sessões mais curtas e menos leitura reduzem a parte maior."
    + (cost < 0.99 * whole ? ` Conta feita sobre ${say.usd(cost)}, das sessões que registraram cada resposta.` : "");
  return card("De que é feito o custo", note, legend(colors(names)),
    bars(kinds.map(({ kind, label, own, value }) => ({
      label: el("div", {}, label, el("div", { class: "soft small" }, WHY[kind])),
      parts: byRole(own, label), end: say.usd(value), note: say.percent(value / cost),
    })), "210px"),
    asTable("composicao", ["Parte", ...heads(names), number("Total")],
      kinds.map(({ label, own, value }) => [label, ...cells(names, own), say.usd(value)])));
}

function passes({ passes: found, total }) {
  const rows = Object.entries(say.PASSES).filter(([name]) => found[name])
    .map(([name, label]) => ({ name, label: label[0].toUpperCase() + label.slice(1), ...found[name] }));
  const again = say.total(rows.filter(({ name }) => name !== "first").map(({ cost }) => cost));
  const note = total > 0
    && `${say.usd(again)}, ou ${say.percent(again / total)} do total, foram sessões depois da primeira de cada papel.`;
  return card("Quanto custou refazer", note, bars(rows.map(({ label, cost, sessions }) => ({
    label, end: say.usd(cost), note: say.sessionsOf(sessions),
    parts: [{ color: "single", value: cost, text: `${label}\n${say.usd(cost)} em ${say.sessionsOf(sessions)}` }],
  })), "132px"));
}

/** The step that the address asks to see open: #custos/{view}/{task}/{role}. */
function opening([view, task, name]) {
  const id = VIEWS[view] ? view : "entregas";
  return { view: id, task, role: name, key: task && name ? `custos/${id}/${task}/${name}` : null };
}

function byTask({ tasks, typical }, { argument, redraw }) {
  const at = opening(argument);
  const closed = `#custos/${at.view}`;
  const address = (task, name) => `${closed}/${task}/${name}`;
  const open = (task, name) => at.task === task && at.role === name;
  const link = (task, name) => ({
    href: open(task, name) ? closed : address(task, name), key: address(task, name).slice(1), open: open(task, name),
  });
  const shown = everything ? [...tasks] : tasks.slice(0, SHOWN);
  const chosen = tasks.find(item => item.task === at.task);
  // The open task stays in sight, also when it is not one of the latest.
  if (chosen && !shown.includes(chosen)) shown.push(chosen);
  const lines = tasks.some(item => item.per_thousand_lines != null);
  const measured = value => (value == null ? say.UNMEASURED : say.usd(value));
  const more = el("button", { class: "button", type: "button" },
    everything ? "Mostrar só as recentes" : `Mostrar as ${tasks.length}`);
  more.addEventListener("click", () => {
    everything = !everything;
    redraw();
  });
  const usual = typical.all.cost;
  const names = say.ROLES.filter(name => tasks.some(item => item.steps.some(step => step.role === name)));
  const note = item => [item.again == null && `refeito ${say.UNMEASURED}`,
    item.again > 0 && `${say.usd(item.again)} refeito`,
    item.without_cost > 0 && `${say.sessionsOf(item.without_cost)} sem custo`].filter(Boolean).join(" · ");
  const under = item => at.task === item.task && stepDetail(item, at.role, { closed, address: name => link(item.task, name) });
  const cell = (item, name) => {
    const step = item.steps.find(found => found.role === name);
    if (!step) return say.NONE;
    const { href, key } = link(item.task, name);
    // A step without a segment in the chart gets the focus back here when its detail closes.
    return el("a", { href, "data-key": step.cost > 0 ? null : key, "aria-expanded": String(open(item.task, name)) },
      measured(step.cost));
  };
  const missing = at.task && !(chosen && chosen.steps.some(step => step.role === at.role));
  return card("Custo por tarefa", "Da mais recente à mais antiga. Refeito é o que veio depois da primeira sessão de "
    + "cada papel, em correção, recuperação, continuação ou recomeço. Uma etapa abre os detalhes dela.",
  legend(colors(names), usual != null && `Entrega típica, ${say.usd(usual)}`),
    missing && empty("A etapa deste endereço não está nos registros contados aqui."),
    bars(shown.map(item => ({
      label: taskLink(item.task), end: measured(item.cost), note: note(item), under: under(item),
      parts: item.steps.map(step => ({
        color: step.role, value: step.cost, text: stepSummary(item, step), link: link(item.task, step.role),
      })),
    })), "56px", "210px", usual),
    tasks.length > SHOWN && el("div", { class: "more" }, more),
    asTable("tarefas", ["Tarefa", ...heads(names), number("Total"), number("Refeito"), number("Sessões"),
      ...(lines ? [number("Por mil linhas de produto e teste")] : [])],
    tasks.map(item => [taskLink(item.task), ...names.map(name => cell(item, name)), measured(item.cost),
      measured(item.again), String(item.sessions),
      ...(lines ? [say.usd(item.per_thousand_lines)] : [])])));
}

function byModel({ models, total }) {
  const rows = [...models].sort((a, b) => (b.cost || 0) - (a.cost || 0));
  return card("Custo por modelo", null, table(
    ["Harness", "Modelo", number("Sessões"), number("Sessão típica"), number("Total"), number("Parte do total")],
    rows.map(({ harness, model, sessions, cost, median }) => [say.HARNESSES[harness] || harness || say.NONE,
      model || say.NONE, String(sessions), say.usd(median), say.usd(cost),
      say.percent(cost == null || !total ? null : cost / total)]),
  ));
}

function choice(current, all) {
  const known = Object.entries(VIEWS).filter(([, [key]]) => all[key]);
  return known.length > 1 && el("nav", { class: "tabs", "aria-label": "Sessões contadas" },
    known.map(([id, [key, label]]) =>
      el("a", { href: `#custos/${id}`, "aria-current": key === current && "page" }, label)));
}

export default {
  id: "custos",
  title: "Custos",
  path: () => "costs",
  opened: argument => opening(argument).key,
  draw(all, page) {
    const [key] = VIEWS[page.argument[0]] || VIEWS.entregas;
    const found = all[key];
    if (!found) return [choice(key, all), card(null, null, empty("Nenhuma sessão registrada."))];
    return [choice(key, all), totals(found), byWorkflow(found), byTask(found, page),
      composition(found.parts, found.total),
      passes(found), byModel(found)];
  },
};
