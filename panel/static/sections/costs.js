// Where the money went, and which part of it can be reduced.
import { el } from "../dom.js";
import { bars, legend } from "../charts.js";
import * as say from "../format.js";
import { asTable, card, empty, number, stats, table, taskLink } from "../parts.js";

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
const cells = roles => say.ROLES.map(name => say.usd(roles[name]));
const heads = say.ROLES.map(name => number(say.ROLE_NAMES[name]));

function against(now, { cost, of }) {
  const change = now / cost - 1;
  const how = Math.abs(change) < 0.01 ? "o mesmo" : `${say.percent(Math.abs(change))} ${change > 0 ? "mais" : "menos"}`;
  return `${how} que nas ${of} anteriores, de ${say.usd(cost)}`;
}

/** The total follows how many tasks ran. The median of a delivery tells whether each one costs more or less. */
function totals(found) {
  const { all, recent, before } = found.typical;
  return card(null, null,
    stats(all.of > 0 && ["Entrega típica", say.usd(all.cost), `mediana de ${all.of} concluídas`],
      before && [`Últimas ${recent.of} entregas`, say.usd(recent.cost), against(recent.cost, before)],
      ["Sessão típica", say.usd(found.median_session), "mediana"],
      ["Total", say.usd(found.total), say.sessionsOf(found.sessions)],
      ["Entrada lida do cache", say.percent(found.cache_share)],
      found.without_cost > 0 && ["Sessões sem custo", String(found.without_cost), "fora das somas"]),
    empty("Valor da tabela da API, informado pelo harness. Na assinatura ele mede uso da cota e não uma cobrança."));
}

function composition({ cost, roles }, whole) {
  if (!cost) return null;
  const kinds = Object.keys(say.TOKENS).map(kind => {
    const own = Object.fromEntries(Object.entries(roles).map(([name, parts]) => [name, parts[kind]]));
    return { kind, label: say.TOKENS[kind], own, value: sum(own) };
  });
  const context = kinds.filter(({ kind }) => kind !== "output").reduce((all, { value }) => all + value, 0);
  const note = `${say.percent(context / cost)} do custo é contexto que o agente recebe, e o resto é o que ele escreve. `
    + "Sessões mais curtas e menos leitura reduzem a parte maior."
    + (cost < 0.99 * whole ? ` Conta feita sobre ${say.usd(cost)}, das sessões que registraram cada resposta.` : "");
  return card("De que é feito o custo", note, legend(say.ROLE_NAMES),
    bars(kinds.map(({ kind, label, own, value }) => ({
      label: el("div", {}, label, el("div", { class: "soft small" }, WHY[kind])),
      parts: byRole(own, label), end: say.usd(value), note: say.percent(value / cost),
    })), "210px"),
    asTable("composicao", ["Parte", ...heads, number("Total")],
      kinds.map(({ label, own, value }) => [label, ...cells(own), say.usd(value)])));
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

function byTask({ tasks, typical }, redraw) {
  const shown = everything ? tasks : tasks.slice(0, SHOWN);
  const lines = tasks.some(item => item.per_thousand_lines != null);
  const cost = item => (item.sessions > item.without_cost ? sum(item.roles) : null);
  const more = el("button", { class: "button", type: "button" },
    everything ? "Mostrar só as recentes" : `Mostrar as ${tasks.length}`);
  more.addEventListener("click", () => {
    everything = !everything;
    redraw();
  });
  const usual = typical.all.cost;
  const note = item => [item.again > 0 && `${say.usd(item.again)} refeito`,
    item.without_cost > 0 && `${say.sessionsOf(item.without_cost)} sem custo`].filter(Boolean).join(" · ");
  return card("Custo por tarefa", "Da mais recente à mais antiga. Refeito é o que veio depois da primeira sessão de "
    + "cada papel, em correção, recuperação ou recomeço.",
  legend(say.ROLE_NAMES, usual != null && `Entrega típica, ${say.usd(usual)}`),
    bars(shown.map(item => ({
      label: taskLink(item.task), parts: byRole(item.roles, item.task), end: say.usd(cost(item)), note: note(item),
    })), "56px", "210px", usual),
    tasks.length > SHOWN && el("div", { class: "more" }, more),
    asTable("tarefas", ["Tarefa", ...heads, number("Total"), number("Refeito"), number("Sessões"),
      ...(lines ? [number("Por mil linhas de produto e teste")] : [])],
    tasks.map(item => [taskLink(item.task), ...cells(item.roles), say.usd(cost(item)), say.usd(item.again),
      String(item.sessions),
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
  draw(all, page) {
    const [key] = VIEWS[page.argument[0]] || VIEWS.entregas;
    const found = all[key];
    if (!found) return [choice(key, all), card(null, null, empty("Nenhuma sessão registrada."))];
    return [choice(key, all), totals(found), byTask(found, page.redraw), composition(found.parts, found.total),
      passes(found), byModel(found)];
  },
};
