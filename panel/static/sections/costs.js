// Where the money went, and which part of it can be reduced.
import { el } from "../dom.js";
import { bars, legend } from "../charts.js";
import * as say from "../format.js";
import { groups } from "../package.js";
import { asTable, card, empty, number, stats, table } from "../parts.js";

const VIEWS = { entregas: ["delivery", "Entregas"], experimento: ["experiment", "Experimento"], tudo: ["all", "Tudo"] };
const WHY = {
  write: "contexto novo, na primeira leitura", read: "contexto que volta a cada resposta",
  output: "o que o modelo escreve", input: "o que ficou fora do cache",
};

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

/** Task by task, only the deliveries are compared, in their own tab. */
function toTasks(key) {
  return key !== "experiment"
    && card(null, null, el("p", {}, el("a", { href: "#estatisticas/tarefas" },
      "Comparar o custo e o tempo de cada tarefa")));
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
      el("a", { href: `#estatisticas/custos/${id}`, "aria-current": key === current && "page" }, label)));
}

export default {
  id: "custos",
  title: "Custos",
  path: () => "costs",
  draw(all, page) {
    // With a filter only the deliveries are counted, so another view asked in the address gives way to them.
    const [key] = (all.package.condition === "all" && VIEWS[page.argument[1]]) || VIEWS.entregas;
    const found = all[key];
    const compared = key === "delivery" && groups(all.package, "cost");
    if (!found) return [choice(key, all), compared, card(null, null, empty("Nenhuma sessão registrada."))];
    return [choice(key, all), compared, totals(found), byWorkflow(found), toTasks(key),
      composition(found.parts, found.total),
      passes(found), byModel(found)];
  },
};
