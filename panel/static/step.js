// One step of a task in the comparison of tasks: the summary of its cell and the detail that opens under its row.
import { el } from "./dom.js";
import { frame } from "./detail.js";
import * as say from "./format.js";
import { agent, empty, fold, number, role, stats, table, toggle } from "./parts.js";

const REVIEWS = ["reviewer", "second_reviewer"];
const SEVERITIES = Object.keys(say.SEVERITIES);

/** A value of the records, or the words that say it was not measured. It is never shown as zero. */
const measured = (value, show) => (value == null ? say.UNMEASURED : show(value));
const harness = name => say.HARNESSES[name] || name || "harness não informado";
const share = value => (value == null ? "parte não medida" : `${say.percent(value)} da tarefa`);
const without = (count, of) => `${count} de ${say.sessionsOf(of)} sem medida`;

function compared({ usual, cost }) {
  if (!usual) return null;
  if (usual.cost == null) {
    return `Sem comparação: ${say.plural(usual.of, "outra entrega", "outras entregas")} com esta etapa, e é pouco.`;
  }
  const base = `mediana de ${say.usd(usual.cost)} em ${usual.of} entregas do mesmo workflow`;
  if (usual.change == null) return `Usual: ${base}. ${cost == null ? "" : "Esta ainda não se compara."}`.trim();
  const how = Math.abs(usual.change) < 0.01 ? "Igual à"
    : `${say.percent(Math.abs(usual.change))} ${usual.change > 0 ? "acima" : "abaixo"} da`;
  return `${how} ${base}.`;
}

/** Short text of a step, shown over its segment and read by who does not see it. */
export function stepSummary({ task }, step) {
  return [`${task} · ${say.ROLE_NAMES[step.role]}`,
    ...step.agents.map(used => `${agent(used)}\n${measured(used.cost, say.usd)}, ${share(used.share)}`),
    step.missing.cost && `${say.sessionsOf(step.missing.cost)} sem custo`,
    compared(step)].filter(Boolean).join("\n");
}

function figures(step) {
  const value = (label, key, show) => [label, measured(step[key], show),
    step[key] != null && step.missing[key] && without(step.missing[key], step.sessions)];
  return stats(value("Custo", "cost", say.usd), value("Duração", "seconds", say.duration),
    ["Sessões", String(step.sessions)],
    ["Refeito", measured(step.again, say.usd)],
    value("Tokens de entrada", "input_tokens", say.count), value("Tokens de saída", "output_tokens", say.count),
    value("Entrada lida do cache", "cache_share", say.percent), value("Chamadas ao modelo", "calls", say.count),
    value("Pico de contexto", "max_context_tokens", say.count));
}

function again(step) {
  const rows = Object.entries(step.passes);
  return rows.length > 0 && [el("h3", {}, "Refeito por motivo"),
    table(["Motivo", number("Sessões"), number("Custo")], rows.map(([name, item]) =>
      [say.PASSES[name], String(item.sessions), measured(item.cost, say.usd)]))];
}

/** Verdict and findings of a review. One that failed or was refused has neither. */
function review(run) {
  const ended = ["accepted", "changes_requested"].includes(run.result);
  if (!run.findings) return [say.VERDICTS[run.verdict] || say.NONE, ended ? say.UNMEASURED : say.NONE];
  const problems = say.total(SEVERITIES.map(name => run.findings[name]));
  const by = SEVERITIES.filter(name => run.findings[name])
    .map(name => `${run.findings[name]} ${say.SEVERITIES[name]}`).join(", ");
  const notes = run.findings.note ? ` · ${say.plural(run.findings.note, "nota", "notas")}` : "";
  return [say.VERDICTS[run.verdict] || say.NONE,
    `${say.plural(problems, "achado", "achados")}${by && ` (${by})`}${notes}`];
}

function runs(task, step) {
  const reviews = REVIEWS.includes(step.role);
  const where = ({ cycle, number: order }) => (order == null
    ? el("a", { href: `#tarefas/${task}` }, "sem número")
    : el("a", { href: `#tarefas/${task}/${cycle}/${order}` }, `Sessão ${order}`));
  return [el("h3", {}, "Sessões"),
    table(["Sessão", "Agente", "Passagem", "Resultado", ...(reviews ? ["Parecer", "Achados"] : []), number("Custo"),
      number("Duração")],
    step.runs.map(run => [where(run), agent(run), say.PASSES[run.pass], say.outcome(run),
      ...(reviews ? review(run) : []), measured(run.cost, say.usd), measured(run.duration_seconds, say.duration)]))];
}

/** The open step, with the way to the other steps of the task, also the ones without a segment. */
export function stepDetail(task, name, { closed, address }) {
  const step = task.steps.find(found => found.role === name);
  if (!step) return null;
  const others = task.steps.filter(found => found !== step);
  return frame(closed, el("h3", {}, role(step.role), el("span", { class: "plain" }, ` · ${task.task}`)),
    table(["Harness", "Agente", number("Sessões"), number("Custo"), number("Parte da tarefa")],
      step.agents.map(used => [harness(used.harness), agent(used), String(used.sessions),
        measured(used.cost, say.usd), measured(used.share, say.percent)])),
    task.without_cost > 0 && empty("As partes são do custo medido da tarefa, que tem sessão sem custo."),
    step.usual && el("p", {}, compared(step)),
    figures(step), again(step), runs(task.task, step),
    others.length > 0 && fold(`etapas-${task.task}`, "Outras etapas da tarefa", el("ul", {}, others.map(other => {
      const { href, key } = address(other.role);
      return el("li", {}, toggle(key, null, href, closed, null, say.ROLE_NAMES[other.role]),
        ` · ${measured(other.cost, say.usd)}`);
    })), true));
}
