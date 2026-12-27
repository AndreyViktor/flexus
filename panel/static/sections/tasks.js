// The backlog by the rules of the Runner, and everything recorded about one task.
import { el } from "../dom.js";
import * as say from "../format.js";
import { detail } from "../detail.js";
import { inline } from "../markdown.js";
import {
  agent, badge, card, command, empty, fold, ignored, number, role, sessionKey, stats, table, taskLink, toggle, wide,
  workflow,
} from "../parts.js";

const EVENTS = {
  files_wait: "Espera por arquivos em comum", integration: "Integração",
  gates: "Gates", gate_wait: "Espera pela vez dos gates", red: "Confirmação do RED", correction: "Correção pedida", recovery: "Recuperação", review: "Revisão",
  wait: "Início da espera", wait_end: "Fim da espera", resume: "Retomada", pause: "Pausa",
  cancel: "Cancelamento", configuration: "Troca de agentes", escalation: "Escalonamento", cycle_end: "Fim do ciclo",
};
const INTEGRATIONS = { entered: "entrou na branch de origem", conflict: "recusada por conflito", gates: "recusada pelos gates" };
// Kinds that only repeat what the end of the cycle already says.
const IMPLIED = ["task_start", "task_end", "interruption"];
const WHY = { delivery: ["falha de entrega", "falhas de entrega"], correction: ["correção", "correções"] };
let wanted = "";
// Workflow that both lists show, or every one of them.
let only = "";

/** Order of the open tasks by what a person can do about them, and the reason in words. */
function situation(task, { next, blocking, queue }) {
  if (task.state === "IN_PROGRESS") return [0, "em andamento"];
  if (task.state === "BLOCKED") return [1, "bloqueada"];
  if (queue.includes(task.id)) return [2, "na fila do ciclo atual"];
  if (task.id === next && !queue.length) {
    return [2, blocking.length ? `a próxima, quando ${blocking.join(", ")} terminar` : "pronta, é a próxima"];
  }
  if (task.state === "DEFERRED") return [6, "adiada"];
  if (task.missing.length) return [5, `espera ${task.missing.join(", ")}`];
  if (task.human_wait) return [3, "espera uma pessoa"];
  return [4, "pronta"];
}

function review(task) {
  if (task.first_review_approved == null) return say.NONE;
  return task.first_review_approved ? "aprovada" : "pediu correção";
}

const matches = task => (!only || task.workflow.name === only)
  && `${task.id} ${task.title} ${task.summary || ""}`.toLowerCase().includes(wanted);
const nothing = kind => empty(wanted || only ? `Nenhuma tarefa ${kind} com esse filtro.` : `Nenhuma tarefa ${kind}.`);

function openTasks(found) {
  const rows = found.tasks.filter(task => task.state !== "DONE" && matches(task))
    .map(task => ({ task, order: situation(task, found) })).sort((a, b) => a.order[0] - b.order[0]);
  return card(`Abertas (${rows.length})`, null, rows.length
    ? table(["Tarefa", wide("Entrega"), "Situação"], rows.map(({ task, order }) => [taskLink(task.id),
      el("div", {}, task.title, " ", workflow(task.workflow.name), el("div", { class: "soft" }, task.summary)),
      order[1]]))
    : nothing("aberta"));
}

function doneTasks(found) {
  const rows = found.done.filter(matches);
  const accepted = task => task.acceptance
    && el("span", { class: "soft" }, task.acceptance === "ACEITO" ? " · aceita" : " · aceite pendente");
  return card(`Concluídas (${rows.length})`, "Custo, tempo e revisão contam só as entregas, sem o experimento.",
    rows.length ? table(["Tarefa", wide("Entrega"), "Última sessão", number("Custo"), number("Tempo de agente"),
      number("Sessões"), "Primeira revisão", number("Correções")],
    rows.map(task => [taskLink(task.id),
      el("span", {}, task.title, accepted(task), " ", workflow(task.workflow.name)), say.moment(task.ended_at),
      say.usd(task.cost), say.duration(task.seconds), task.sessions ? String(task.sessions) : say.NONE, review(task),
      task.corrections == null ? say.NONE : String(task.corrections)]))
      : nothing("concluída"));
}

function all(found) {
  const lists = () => [openTasks(found), doneTasks(found)];
  const results = el("div", {}, lists());
  const field = el("input", {
    type: "search", placeholder: "Filtrar por número ou texto", "aria-label": "Filtrar tarefas", value: wanted,
  });
  // With a single workflow in the project, there is nothing to choose.
  const names = Object.keys(say.WORKFLOWS).filter(name => found.tasks.some(task => task.workflow.name === name));
  if (!names.includes(only)) only = "";
  const choice = el("select", { "aria-label": "Workflow" }, el("option", { value: "" }, "Todos os workflows"),
    names.map(name => el("option", { value: name }, `Workflow ${say.WORKFLOWS[name]}`)));
  choice.value = only;
  const show = () => {
    wanted = field.value.trim().toLowerCase();
    only = choice.value;
    results.replaceChildren(...lists());
  };
  field.addEventListener("input", show);
  choice.addEventListener("change", show);
  return [el("div", { class: "row filters" }, field, names.length > 1 && choice), results];
}

const stepName = ({ kind, role: who }) => (kind === "review" && who === "second_reviewer" ? "Segunda revisão"
  : EVENTS[kind] || kind);

/** What happened in a step, in words. */
function facts(step) {
  switch (step.kind) {
    case "session":
      return [agent(step), say.usd(step.cost), step.partial && "parcial", say.outcome(step)];
    case "gates":
      return [`${step.passed} de ${step.of} passaram`, step.failed.length > 0 && `falhou: ${step.failed.join(", ")}`,
        step.reused > 0 && say.plural(step.reused, "resultado reaproveitado", "resultados reaproveitados"),
        step.of > 1 && `${step.last} terminou por último`];
    case "red":
      return [step.gate, step.confirmed ? "falhou como esperado" : "não confirmou a falha"];
    case "correction":
      return [`rodada ${step.round}`, say.plural(step.findings, "problema", "problemas")];
    case "recovery":
      return [say.cause(step.cause), `${step.used} de ${step.limit} autorizadas`];
    case "escalation":
      return [say.ROLE_NAMES[step.role] || step.role, `de ${agent(step.original)} para ${agent(step.used)}`,
        WHY[step.reason] && `depois de ${say.plural(step.count, ...WHY[step.reason])}`];
    case "review":
      return [`rodada ${step.round}`, say.VERDICTS[step.verdict] || step.verdict];
    case "wait":
      return [say.cause(step.cause), step.resumes_at && `pode continuar ${say.moment(step.resumes_at)}`];
    case "files_wait":
      return [step.holders.join(", "), step.files.join(", ")];
    case "integration":
      return [INTEGRATIONS[step.result] || step.result, step.conflicts.length > 0 && `conflitos: ${step.conflicts.join(", ")}`,
        step.shared.length > 0 && `fora do plano e em uso: ${step.shared.join(", ")}`];
    case "configuration":
      return (step.roles || []).map(name => say.ROLE_NAMES[name] || name);
    default:
      return [say.RESULTS[step.result] || step.result, step.cause && say.cause(step.cause), step.reason];
  }
}

/** One cycle as a list of steps. The step of a session opens its detail right under it. */
function cycle(item, task, index, page) {
  const title = [say.moment(item.at), say.PURPOSES[item.purpose], item.attempt > 1 && `tentativa ${item.attempt}`,
    item.workflow && `workflow ${say.WORKFLOWS[item.workflow] || item.workflow}`];
  const totals = [say.sessionsOf(item.sessions), say.usd(item.cost), item.seconds && say.duration(item.seconds)];
  const joined = parts => parts.filter(Boolean).join(" · ");
  const home = `#tarefas/${task}`;
  const rows = item.steps.filter(step => !IMPLIED.includes(step.kind)).map(step => {
    const own = step.kind === "session";
    const key = own ? sessionKey({ cycle: item.cycle, task, number: step.number }) : null;
    const cells = [el("span", { class: "soft num" }, say.moment(step.at)),
      el("span", {}, own ? role(step.role) : stepName(step)), el("span", {}, joined(facts(step))),
      el("span", { class: "num" }, say.duration(step.duration_seconds))];
    return el("li", {},
      key ? toggle(key, page.chosen, `${home}/${item.cycle}/${step.number}`, home, "entry", cells)
        : el("div", { class: "entry" }, cells),
      key && key === page.chosen && detail(page, home));
  });
  const chosen = page.chosen && page.chosen.startsWith(`${item.cycle}/`);
  return fold(`ciclo-${item.cycle}-${task}`, [joined(title), " · ", badge(item.state, item.cause),
    el("span", { class: "soft num" }, ` · ${joined(totals)}`)],
  rows.length ? el("ol", { class: "timeline" }, rows) : empty("Os registros deste ciclo não têm horário."),
  chosen || (index === 0 && !page.chosen));
}

/** A problem found by a review. The section of quality also shows it, with its task. */
export function problem(item, withTask) {
  const tags = [item.role === "second_reviewer" && "segunda revisão",
    item.severity && `gravidade ${say.SEVERITIES[item.severity]}`, say.CATEGORIES[item.category],
    item.origin && `origem: ${say.ORIGINS[item.origin] || item.origin}`].filter(Boolean).join(" · ");
  const why = item.cause && (typeof item.cause === "string" ? item.cause : item.cause.description);
  const more = [why && el("p", {}, "Causa: ", inline(why)),
    item.correction && el("p", {}, "Correção: ", inline(item.correction)),
    item.file && empty(item.file)].filter(Boolean);
  return el("li", { class: "problem" },
    el("div", { class: "soft" }, withTask && [taskLink(item.task), tags && " · "], tags),
    el("div", {}, inline(item.problem)),
    more.length > 0
      && fold(`problema-${item.task}-${item.number}-${item.problem.slice(0, 60)}`, "Causa e correção", more));
}

const ids = (label, list) => list.length > 0
  && el("p", {}, `${label} `, list.map((id, index) => [index > 0 && ", ", taskLink(id)]));

function one(found, name, page) {
  const { task, done, dependents, history, findings, run } = found;
  const known = history.some(item => item.steps.some(step => step.kind === "session"
    && page.chosen === sessionKey({ cycle: item.cycle, task: name, number: step.number })));
  return [
    el("p", {}, el("a", { href: "#tarefas" }, "Todas as tarefas")),
    // An old address may ask for a session that the records no longer have.
    page.chosen && !known && card(null, null, detail(page, `#tarefas/${name}`)),
    card(null, null,
      task ? el("p", {}, badge(task.state), ` · workflow ${say.WORKFLOWS[task.workflow.name]}`,
        task.workflow.reason && `, porque ${task.workflow.reason}`,
        task.missing.length > 0 && ` · espera ${task.missing.join(", ")}`) : empty("Fora do backlog deste projeto."),
      task && task.workflow.ignored && ignored(),
      task && el("p", {}, task.summary),
      task && task.action && el("p", {}, `Ação de uma pessoa: ${task.action}`),
      done && done.sessions > 0 && stats(["Custo das entregas", say.usd(done.cost)],
        ["Tempo de agente", say.duration(done.seconds)], ["Sessões", String(done.sessions)],
        ["Primeira revisão", review(done)],
        ["Correções", done.corrections == null ? say.NONE : String(done.corrections)]),
      task && ids("Corrige", task.corrects), task && ids("Depende de", task.dependencies), ids("Libera", dependents),
      task && Object.entries(task.links).map(([label, path]) => empty(`${label}: ${path}`)),
      run && [el("p", {}, "Ela pode começar agora:"), command(run)]),
    findings.length > 0 && card(`Problemas apontados pela revisão (${findings.length})`, null,
      el("ul", { class: "problems" }, findings.map(item => problem(item, false)))),
    card("Ciclos", "Do mais novo ao mais antigo. Abra um agente para ver o que ele leu, usou e entregou.",
      history.length ? history.map((item, index) => cycle(item, name, index, page))
        : empty("Nenhum ciclo registrado para esta tarefa.")),
  ];
}

export default {
  id: "tarefas",
  title: "Tarefas",
  path: ([name]) => (name ? `tasks/${name}` : "tasks"),
  chosen: ([name, cycle, order]) => order && `${cycle}/${name}/${order}`,
  heading: (found, [name]) => name && [name, found.task && found.task.title].filter(Boolean).join(" · "),
  draw(found, page) {
    const [name] = page.argument;
    if (name) return one(found, name, page);
    return found.tasks.length ? all(found)
      : [card(null, null, empty("Nenhuma tarefa no formato do Flexus em docs/TASKS.md."))];
  },
};
