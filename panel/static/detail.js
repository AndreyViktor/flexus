// Detail of one session, opened under its step: how much the agent used, what filled its context and what it delivered.
import { el } from "./dom.js";
import { bars, line } from "./charts.js";
import * as say from "./format.js";
import { inline } from "./markdown.js";
import { agent, asTable, empty, fold, mark, notice, number, role, since, stats, summary as overview, table, wide }
  from "./parts.js";
import { gateList } from "./rounds.js";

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

const part = (title, note, ...children) => el("section", {}, title && el("h3", {}, title),
  note && el("p", { class: "soft note" }, note), children);

function summary(found, live) {
  const cached = found.input_tokens ? found.cache_read_tokens / found.input_tokens : null;
  const about = [say.moment(found.started_at), found.result && say.outcome(found),
    found.pass !== "first" && say.PASSES[found.pass]].filter(Boolean).join(" · ");
  const answered = new Date(found.started_at).getTime() + 1000 * (found.duration_seconds || 0);
  const origin = live || found.partial ? "parcial"
    : found.cost_origin === "estimated" && "estimado pela tabela de preços";
  return part(null, null,
    !live && empty(about),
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
  return part("De onde vem o custo", null, bars(Object.entries(say.TOKENS).map(([kind, label]) => ({
    label, end: say.usd(found.parts[kind]), note: `${say.count(found.tokens[kind])} tokens`,
    parts: [{ color: found.role, value: found.parts[kind], text: `${label}\n${say.usd(found.parts[kind])}` }],
  })), LABELS));
}

function context(found) {
  const values = found.context;
  if (!values || values.length < 2) return null;
  return part("Contexto a cada resposta",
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
  return part("O que as ferramentas trouxeram", "Caracteres que cada tipo de ferramenta colocou no contexto.",
    rows.length ? bars(rows, LABELS) : empty("Nenhuma ferramenta usada até agora."));
}

function files(found) {
  if (!found.files) return null;
  const again = say.total(found.files.map(file => file.repeated));
  const unknown = say.total(found.files.map(file => file.unmeasured));
  const note = [
    again > 0 && `${say.plural(again, "leitura repetiu", "leituras repetiram")} linhas já lidas na mesma versão `
      + "do arquivo.",
    unknown > 0 && `Repetição não medida em ${say.plural(unknown, "leitura", "leituras")}, sem as linhas.`,
  ].filter(Boolean).join(" ");
  const shown = file => {
    if (file.repeated == null) return "não medida";
    const known = file.repeated ? String(file.repeated) : say.NONE;
    return file.unmeasured ? `${known} (${file.unmeasured} não medida)` : known;
  };
  const rows = list => table([wide("Arquivo"), number("Leituras"), number("Repetidas")],
    list.map(file => [file.path, String(file.reads), shown(file)]));
  return part("Arquivos lidos", note,
    found.files.length ? rows(found.files.slice(0, SHOWN)) : empty("Nenhum arquivo do projeto lido até agora."),
    found.files.length > SHOWN
      && fold("arquivos", `Mais ${found.files.length - SHOWN}`, rows(found.files.slice(SHOWN))));
}

function refusals(found) {
  if (!found.refusals || !found.refusals.length) return null;
  const doing = ({ action, why, count, sensitive }) => {
    if (count) return `${say.plural(count, "recusa", "recusas")} sem detalhe do harness`;
    return [sensitive && [mark("critical"), " "], el(sensitive ? "strong" : "span", {}, say.ACTIONS[action] || action),
      why && `: ${say.UNREADABLE[why] || why}`];
  };
  return part("Permissões recusadas", "O harness barrou estas ações e a sessão seguiu sem elas. A revisão confere se "
    + "alguma aconteceu por outro meio. Push, credencial, custo, rede e fora do projeto vêm em destaque.",
    table([wide("Ação"), wide("Caminhos"), wide("Ferramenta"), wide("Quem recusou"), wide("Repetição")],
      [...found.refusals].sort((one, other) => other.sensitive - one.sensitive).map(item => [doing(item),
        (item.paths || []).join(", ") || say.NONE, item.tool || say.NONE,
        item.by ? say.REFUSED_BY[item.by] || item.by : "não informado", item.repeated ? "suspeita" : say.NONE])));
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
    return found.purpose === "experiment" && part("O que entregou", null,
      empty("As entregas do experimento ficam no clone de cada execução, fora deste projeto."));
  }
  return part("O que entregou", given.path,
    given.verdict && el("p", {}, `Parecer: ${say.VERDICTS[given.verdict] || given.verdict}`),
    given.parts.map(({ id, items }, index) => {
      const title = `${PARTS[id] || id}${items.length > 1 ? ` (${items.length})` : ""}`;
      return fold(`entrega-${found.role}-${id}`, title, el("ul", {}, items.map(item)), index === 0);
    }));
}

/** Box of an open detail, with its title and the button that closes it. */
export const frame = (closed, title, ...children) => el("div", { class: "detail" },
  el("div", { class: "row spread head" }, title,
    el("a", { class: "button close", href: closed, "data-key": "fechar" }, "Fechar")), children);

/** One pass of a step, in words. */
function passText(step, run) {
  if (step.kind === "role") {
    const ended = run.result ? say.outcome(run) : "sem registro ainda";
    return [ended, run.pass && run.pass !== "first" && say.PASSES[run.pass], say.duration(run.duration_seconds),
      say.usd(run.cost), run.model && agent(run)].filter(Boolean).join(" · ");
  }
  if (step.kind === "red") {
    return `${run.confirmed ? "falhou como previsto" : "não confirmado"} · ${say.duration(run.duration_seconds)}`;
  }
  const failed = run.failed.length > 0 && `falhou: ${run.failed.join(", ")}`;
  return [run.rejected && "integração recusada", run.of > 0 ? `${run.passed} de ${run.of} aprovados`
    : "sem rodada de gates", failed, say.duration(run.duration_seconds)].filter(Boolean).join(" · ");
}

/** Every pass of a step. A session with a number opens its own detail, and current is the one that is open. */
function passes(task, step, current, base, catalog) {
  if (!step.runs.length) return null;
  return part("Passagens", null, el("ol", {}, step.runs.map((run, index) => {
    const key = step.kind === "role" && run.number != null && `${run.cycle}/${task}/${run.number}`;
    return el("li", {}, key ? el("a", {
      href: `${base}/${key}`, "data-key": `pass/${key}`, "aria-current": key === current && "true",
    }, passText(step, run)) : passText(step, run),
    run.gates && run.gates.length > 0 && gateList(`${task}/${step.id}/${index}`, run.gates, catalog));
  })));
}

/** Detail of a step without a session to read: only what the status already has. Now is what the step does. */
export const stepDetail = (task, step, closed, now, base = "#status", catalog) => frame(closed,
  el("h3", {}, say.STEP_NAMES[step.id] || step.id), overview(step), now, passes(task, step, null, base, catalog),
  !step.passes && !now && empty("Esta etapa ainda não tem registro nesta tarefa."));

/**
 * The detail of the session that the address asks for. Closed is the address of the same page without it, and step,
 * the box of the session with all its passes.
 */
export function detail({ detail: found, chosen, gates: catalog }, closed, task, step, base = "#status") {
  if (!found || found.error) {
    return frame(closed, notice("critical", found ? found.error : "Sessão não encontrada."));
  }
  const { phase } = found;
  const live = Boolean(phase && phase.kind === "session" && phase.session === found.number);
  return frame(closed, el("h3", {}, role(found.role), el("span", { class: "plain" }, ` · ${agent(found)}`)),
    step && step.passes > 1 && passes(task, step, chosen, base, catalog), summary(found, live), delivery(found), context(found),
    el("div", { class: "pair" }, cost(found), tools(found)), files(found), refusals(found));
}
