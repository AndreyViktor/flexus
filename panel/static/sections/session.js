// One session: how much the agent used, what filled its context and what it delivered.
import { el } from "../dom.js";
import { bars, line } from "../charts.js";
import * as say from "../format.js";
import { inline } from "../markdown.js";
import {
  agent, asTable, card, empty, fold, mark, number, pace, phaseText, role, sessionAddress, since, stats, table, taskLink,
  wide,
} from "../parts.js";

const PARTS = {
  criteria: "Critérios de aceite", steps: "Plano", decisions: "Decisões", risks: "Riscos", files: "Arquivos previstos",
  red: "Teste que falhou antes do código", tests: "Testes escritos", limitations: "Limitações", summary: "Resumo",
  deviations: "Desvios do plano", components: "Partes alteradas", findings: "Achados da revisão",
};
const MARKS = {
  high: ["critical", "gravidade alta"], medium: ["warning", "gravidade média"], low: ["warning", "gravidade baixa"],
  note: [null, "nota"], proven: ["good", "comprovado"], not_proven: ["critical", "não comprovado"],
};
const SHOWN = 12;
const LABELS = "132px";

/** The other sessions of the task in the same cycle, to walk through the delivery. */
function neighbours(found) {
  const { phase } = found;
  return el("nav", { class: "steps", "aria-label": "Sessões do ciclo" }, found.others.map(other => {
    const here = other.number === found.number;
    const open = phase && phase.kind === "session" && phase.session === other.number;
    const result = open ? "agora" : say.RESULTS[other.result] || "sem resultado";
    const pass = other.pass !== "first" && say.PASSES[other.pass];
    return el("a", {
      class: `step${here ? " now" : ""}`, href: sessionAddress({ ...found, number: other.number }),
      "aria-current": here && "page",
    }, el("strong", {}, role(other.role)), el("span", { class: "soft" }, [result, pass].filter(Boolean).join(" · ")));
  }));
}

function summary(found, live) {
  const cached = found.input_tokens ? found.cache_read_tokens / found.input_tokens : null;
  const about = [say.moment(found.started_at), say.RESULTS[found.result], found.cause && say.cause(found.cause),
    found.pass !== "first" && say.PASSES[found.pass]].filter(Boolean).join(" · ");
  const answered = new Date(found.started_at).getTime() + 1000 * (found.duration_seconds || 0);
  const origin = live || found.partial ? "parcial"
    : found.cost_origin === "estimated" && "estimado pela tabela de preços";
  return card(null, null,
    el("p", { class: "phase" }, role(found.role), ` · ${agent(found)}`),
    live ? [el("p", {}, phaseText(found.phase)), pace(found.phase)] : empty(about),
    stats(["Custo", say.usd(found.cost), origin],
      live ? ["Última resposta há", since(answered, time => time)]
        : ["Duração", say.duration(found.duration_seconds),
          found.usual && `costuma levar ${say.duration(found.usual.median)}`],
      ["Respostas do modelo", say.count(found.calls)],
      ["Tokens de saída", say.count(found.output_tokens)],
      ["Entrada lida do cache", say.percent(cached)],
      found.overage && ["Uso excedente", "sim"]));
}

function cost(found) {
  if (!found.parts) return null;
  return card("De onde vem o custo", null, bars(Object.entries(say.TOKENS).map(([kind, label]) => ({
    label, end: say.usd(found.parts[kind]), note: `${say.count(found.tokens[kind])} tokens`,
    parts: [{ color: found.role, value: found.parts[kind], text: `${label}\n${say.usd(found.parts[kind])}` }],
  })), LABELS));
}

function context(found) {
  const values = found.context;
  if (!values || values.length < 2) return null;
  return card("Contexto a cada resposta",
    `Começou com ${say.count(values[0])} tokens e chegou a ${say.count(Math.max(...values))}. `
      + "Todo esse contexto é lido de novo a cada resposta.",
    line(values, {
      color: found.role, show: say.count,
      text: (index, value) => `Resposta ${index + 1}\n${say.count(value)} tokens`,
    }),
    asTable("contexto", [number("Resposta"), number("Tokens recebidos")],
      values.map((value, index) => [String(index + 1), value.toLocaleString("pt-BR")])));
}

function tools(found) {
  if (!found.tools) return null;
  const rows = found.tools.map(({ tool, calls, chars }) => {
    const label = say.TOOLS[tool] || tool;
    return {
      label, end: say.count(chars), note: calls == null ? null : say.plural(calls, "uso", "usos"),
      parts: [{ color: found.role, value: chars, text: `${label}\n${say.count(chars)} caracteres` }],
    };
  });
  return card("O que as ferramentas trouxeram", "Caracteres que cada tipo de ferramenta colocou no contexto.",
    rows.length ? bars(rows, LABELS) : empty("Nenhuma ferramenta usada até agora."));
}

function files(found) {
  if (!found.files) return null;
  const again = say.total(found.files.map(file => file.repeated));
  const note = again > 0
    && `${say.plural(again, "leitura repetiu", "leituras repetiram")} um arquivo que não tinha mudado.`;
  const rows = list => table([wide("Arquivo"), number("Leituras"), number("Repetidas")],
    list.map(file => [file.path, String(file.reads), file.repeated ? String(file.repeated) : say.NONE]));
  return card("Arquivos lidos", note,
    found.files.length ? rows(found.files.slice(0, SHOWN)) : empty("Nenhum arquivo do projeto lido até agora."),
    found.files.length > SHOWN
      && fold("arquivos", `Mais ${found.files.length - SHOWN}`, rows(found.files.slice(SHOWN))));
}

function item({ label, mark: name, text }) {
  const [level, verdict] = MARKS[name] || [null, name];
  return el("li", {}, level && [mark(level), " "], label && el("strong", {}, label),
    verdict && el("span", { class: "soft" }, `${label ? " " : ""}${verdict}`),
    text && [(label || verdict) && ": ", inline(text)]);
}

function delivery(found) {
  const given = found.delivery;
  if (!given) {
    return found.purpose === "experiment" && card("O que entregou", null,
      empty("As entregas do experimento ficam no clone de cada execução, fora deste projeto."));
  }
  return card("O que entregou", given.path,
    given.verdict && el("p", {}, `Parecer: ${say.VERDICTS[given.verdict] || given.verdict}`),
    given.parts.map(({ id, items }, index) => {
      const title = `${PARTS[id] || id}${items.length > 1 ? ` (${items.length})` : ""}`;
      return fold(`entrega-${found.role}-${id}`, title, el("ul", {}, items.map(item)), index === 0);
    }));
}

export default {
  id: "agente",
  title: "Agente",
  parent: "status",
  path: ([cycle, task, order]) => `sessions/${cycle}/${task}/${order}`,
  heading: found => `${say.ROLE_NAMES[found.role] || found.role} de ${found.task}`,
  draw(found) {
    const { phase } = found;
    const live = Boolean(phase && phase.kind === "session" && phase.session === found.number);
    const about = [say.PURPOSES[found.purpose], `${say.sessionsOf(found.others.length)} neste ciclo`];
    return [
      el("p", {}, taskLink(found.task), el("span", { class: "soft" }, ` · ${about.filter(Boolean).join(" · ")}`)),
      neighbours(found), summary(found, live), delivery(found), context(found),
      el("div", { class: "pair" }, cost(found), tools(found)), files(found),
    ];
  },
};
