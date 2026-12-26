// What runs now, whether it goes well, what asks for a person and what comes next.
import { call, el } from "../dom.js";
import * as say from "../format.js";
import { detail } from "../detail.js";
import {
  agent, badge, card, command, empty, fold, ignored, notice, number, pace, phaseText, role, sessionKey, since, stats,
  table, taskLink, toggle, wide, workflow,
} from "../parts.js";

const OPEN = ["running", "unknown"];
// A task that waits for a person is not an urgent alert.
const STANDING = ["human", "acceptance"];
const HOME = "#status";
const WAITS = { quota: "a cota renovar", provider: "o provedor voltar" };
// What the Runner answered to the last action. It stays until the person closes it.
let answer = null;

/** One session of the cycle, as a step that opens the detail of the agent under the steps. */
function step(row, now, chosen) {
  const [sign, result] = now ? ["●", "agora"] : [say.outcomeMark(row), say.outcome(row)];
  const pass = row.pass === "first" ? null : say.PASSES[row.pass];
  const line = [result, pass].filter(Boolean).join(" · ");
  const key = sessionKey(row);
  return toggle(key, chosen, `${HOME}/${key}`, HOME, `step${now ? " now" : ""}`,
    el("strong", {}, role(row.role)),
    el("span", { class: "soft" }, `${sign} ${line}`),
    el("span", {}, agent(row)),
    el("span", { class: "num" }, `${say.duration(row.duration_seconds)} · ${say.usd(row.cost)}`,
      now && el("span", { class: "soft" }, " até agora")));
}

/** The recorded execution, when it is the one of this cycle. */
const own = (found, cycle) => (found.execution && found.execution.task === cycle.task
  && cycle.purpose !== "experiment" ? found.execution : null);

/** Steps already done and the ones that the workflow still has after the current role. */
function pipeline(cycle, execution, chosen) {
  const { phase, sessions } = cycle;
  const { roles } = cycle.workflow;
  const last = sessions[sessions.length - 1];
  const working = phase && phase.kind === "session";
  const current = (phase && phase.role) || (last && last.role);
  const open = row => working && row.cycle === cycle.cycle && row.number === phase.session;
  // The role whose session failed runs again before the next ones.
  const again = phase && !phase.role && last && last.result === "failed";
  return el("div", { class: "steps" },
    sessions.map(row => step(row, open(row), chosen)),
    working && !sessions.some(open) && el("div", { class: "step now" }, el("strong", {}, role(current)),
      el("span", { class: "soft" }, "● agora"), el("span", { class: "soft" }, "sem consumo registrado ainda")),
    phase && roles.slice(roles.indexOf(current) + (again ? 0 : 1)).map(name => el("div", { class: "step ahead" },
      el("strong", {}, role(name)), el("span", { class: "soft" }, "a seguir"),
      execution && execution.agents[name] && el("span", {}, agent(execution.agents[name])))));
}

function gates(cycle) {
  if (!cycle.gates.length) return null;
  const failed = cycle.gates.filter(item => item.status !== "PASS").map(item => item.gate);
  return ["Gates da última rodada", `${cycle.gates.length - failed.length} de ${cycle.gates.length}`,
    failed.length > 0 && `falhou: ${failed.join(", ")}`];
}

/** The round of gates still running. What already finished counts only after the project is checked. */
function running({ red, opened_at: opened, pending, provisional }) {
  const name = red ? "Confirmação do RED" : "Rodada de gates";
  const missing = pending.length ? `Faltam: ${pending.join(", ")}.` : "Falta conferir o projeto.";
  const results = provisional.map(item => `${item.gate} ${item.status}`).join(", ");
  return [el("p", {}, since(opened, time => `${name} aberta há ${time}. ${missing}`)),
    results && empty(`Resultados provisórios, ainda sem a conferência do projeto: ${results}.`)];
}

const button = (label, listener) => el("button", { class: "button", type: "button", on: { click: listener } }, label);

/** Pause and cancellation of one task. An execution that already stopped can only be cancelled. */
function buttons(task, page, working) {
  // Without a first choice, no reason enters the records by accident: one of them counts as a failure of quality.
  const reason = el("select", { "aria-label": "Motivo do cancelamento" },
    el("option", { value: "" }, "Motivo do cancelamento"),
    page.overview.reasons.map(name => el("option", { value: name }, say.REASONS[name] || name)));
  const act = (action, question) => async () => {
    if (!confirm(question)) return;
    const { project } = page;
    try {
      answer = { project, text: (await call("/api/action", { project, action, task, reason: reason.value })).output };
    } catch (error) {
      answer = { project, text: error.message };
    }
    page.redraw();
  };
  const ending = working ? "A sessão atual para agora e a tarefa volta a depender de você."
    : "Os commits e as alterações ficam para você revisar.";
  const cancel = button("Cancelar", act("cancel", `Cancelar a execução de ${task}? ${ending}`));
  cancel.disabled = true;
  reason.addEventListener("change", () => { cancel.disabled = !reason.value; });
  return el("div", { class: "row controls" },
    working && button("Pausar antes da próxima sessão", act("pause", `Pausar ${task} antes da próxima sessão?`)),
    cancel, reason);
}

const answered = page => answer && answer.project === page.project && card("Resposta do Runner", null,
  el("pre", { role: "status" }, answer.text), button("Fechar", () => {
    answer = null;
    page.redraw();
  }));

function controls(found, cycle, page) {
  if (cycle.purpose === "experiment") {
    return empty("Esta é uma execução do experimento, em um clone próprio. Pause no terminal em que ela roda.");
  }
  const execution = own(found, cycle);
  if (!execution) return null;
  if (execution.request) {
    return notice("warning", execution.request === "pause" ? "Pausa pedida. O ciclo para antes da próxima sessão."
      : "Cancelamento pedido. O ciclo encerra assim que puder.");
  }
  if (page.overview.actions) return buttons(cycle.task, page, true);
  return found.commands.pause && fold("controles", "Pausar pelo terminal", [
    empty("O ciclo termina a sessão atual e para antes da próxima. "
      + "Para ter os botões aqui, abra o painel com flexus panel --allow-actions."), command(found.commands.pause)]);
}

/** Whether the detail that the address asks for is of the delivery of this cycle. */
const holds = ({ cycles, task }, { chosen }) => Boolean(chosen
  && cycles.some(name => chosen.startsWith(`${name}/${task}/`)));

/** One cycle, from what happens now to the steps of its delivery. The detail of a step opens under them. */
function shown(found, cycle, page) {
  const { phase, sessions } = cycle;
  const costs = sessions.map(row => row.cost).filter(value => value != null);
  const execution = own(found, cycle);
  const resumes = execution && execution.auto_resume;
  const lasted = cycle.ended_at && (new Date(cycle.ended_at) - new Date(cycle.counted_from)) / 1000;
  const usual = found.typical[cycle.workflow.name] || {};
  const typical = usual.seconds && `uma entrega típica leva ${say.duration(usual.seconds)}`;
  return el("section", { class: `card${OPEN.includes(cycle.state) ? " live" : ""}` },
    el("div", { class: "row spread" }, el("h2", {}, taskLink(cycle.task, cycle.title)),
      el("span", {}, workflow(cycle.workflow.name, true), badge(cycle.state, cycle.cause),
        el("span", { class: "soft" }, ` · ${say.PURPOSES[cycle.purpose] || ""}`))),
    phase && el("p", { class: "phase" }, phaseText(phase)),
    phase && phase.kind === "session" && el("p", { class: "soft" },
      since(cycle.last_activity, time => `Última resposta do modelo há ${time}.`)),
    phase && ["session", "checks"].includes(phase.kind) && pace(phase),
    cycle.round ? running(cycle.round)
      : phase && phase.kind === "checks" && empty("O Runner grava o resultado dos gates só no fim da rodada."),
    stats(lasted == null ? ["Tempo até agora", since(cycle.counted_from, time => time), typical]
      : ["Duração", say.duration(lasted), typical],
      [cycle.state === "finished" ? "Custo" : "Custo até agora", say.usd(costs.length ? say.total(costs) : null),
        usual.cost && `uma entrega típica custa ${say.usd(usual.cost)}`],
      gates(cycle),
      cycle.corrections > 0 && ["Correções pedidas", String(cycle.corrections)],
      cycle.recoveries > 0 && ["Recuperações", String(cycle.recoveries)],
      resumes && ["Retomadas automáticas", `${resumes.used} de ${resumes.limit}`, "usadas quando a cota acaba"]),
    cycle.cycles.length > 1 && empty(`Esta entrega passou por ${cycle.cycles.length} ciclos. O tempo, o custo e as `
      + `etapas somam todos, sem contar ${say.duration(cycle.waited)} de espera entre eles.`),
    !cycle.ended_at && controls(found, cycle, page),
    pipeline(cycle, execution, page.chosen), holds(cycle, page) && detail(page, HOME));
}

function waitText({ cause, until, auto_resume: resumes }) {
  const time = until ? `A retomada só é aceita depois de ${say.moment(until)}.` : "O provedor não informou quando.";
  const alone = resumes && ` A retomada automática está autorizada e já usou ${resumes.used} de ${resumes.limit}.`;
  return `O ciclo espera ${WAITS[cause]}. ${time}${alone || ""}`;
}

function alertText(item) {
  const who = say.ROLE_NAMES[item.role];
  const lasted = say.duration(item.seconds);
  if (item.kind === "idle") {
    return `${who} está sem resposta do modelo há ${lasted}. Pode ser uma resposta longa ou uma falha do provedor.`;
  }
  if (item.kind === "slow") {
    const longest = say.duration(item.longest);
    return item.phase === "session"
      ? `${who} trabalha há ${lasted}. A sessão mais longa com este agente levou ${longest}.`
      : `As verificações duram ${lasted}. As mais longas depois do ${who} levaram ${longest}.`;
  }
  if (item.kind === "lost") {
    return "O Runner deste ciclo não existe mais e não registrou o fim. Consulte o estado antes de retomar.";
  }
  if (item.kind === "blocked") return `O Runner não abre outra tarefa enquanto ${item.tasks.join(", ")} não terminar.`;
  if (item.kind === "waiting") return waitText(item);
  if (item.kind === "ready") {
    return `A espera terminou ${say.moment(item.until)} e o ciclo ainda não continuou.`;
  }
  if (item.kind === "paused") {
    return `O ciclo está pausado.${item.until ? ` A retomada só é aceita depois de ${say.moment(item.until)}.` : ""}`;
  }
  if (item.kind === "cancelled") {
    return "A execução foi cancelada. Revise os commits e as alterações, e deixe a tarefa em TODO para recomeçar.";
  }
  const [name, advice] = say.CAUSES[item.cause] || ["causa não registrada", "Veja as etapas da tarefa."];
  return item.trial ? `A execução do experimento parou: ${name}. Continue pelo comando do experimento.`
    : `O ciclo parou: ${name}. ${advice}`;
}

const WAY_OUT = { lost: "status", stopped: "resume", ready: "resume", paused: "resume" };
const CANCELLABLE = ["lost", "stopped", "waiting", "ready", "paused"];

function alerts(found, page) {
  const urgent = found.attention.filter(item => !STANDING.includes(item.kind));
  return urgent.length > 0 && card("Atenção agora", null, urgent.map(item => {
    const way = !item.trial && found.commands[WAY_OUT[item.kind]];
    return notice(item.level, el("p", {}, taskLink(item.task), " · ", alertText(item)), way && command(way),
      page.overview.actions && !item.trial && CANCELLABLE.includes(item.kind) && buttons(item.task, page, false));
  }));
}

function waiting(found) {
  const items = found.attention.filter(item => STANDING.includes(item.kind));
  return card("Esperam uma pessoa", null, items.length ? items.map(item => notice("warning",
    el("p", {}, taskLink(item.task), item.kind === "acceptance" ? " · aceite pendente. " : " · ", item.text),
    item.missing.length > 0 && empty(`Antes disso falta ${item.missing.join(", ")}.`),
    item.more && fold(`pessoa-${item.task}`, "Ver o restante", el("p", {}, item.more))))
    : empty("Nenhuma tarefa espera uma ação sua."));
}

function following(found) {
  const { next: task, blocking } = found;
  const active = found.cycles.find(cycle => OPEN.includes(cycle.state) && own(found, cycle));
  const queue = active ? found.execution.queue : [];
  if (queue.length) {
    return card("Na fila deste ciclo", `O Runner abre cada tarefa sozinho quando a anterior termina.`,
      queue.map(({ id, title }) => el("p", {}, taskLink(id, title))));
  }
  if (!task) {
    const open = Object.keys(found.states).some(name => name !== "DONE");
    return card("Próxima tarefa", null, empty(open
      ? "Nenhuma tarefa pode começar. As abertas dependem de outra ou de uma pessoa."
      : "Nenhuma tarefa aberta em docs/TASKS.md."));
  }
  const before = active ? active.task : blocking.join(", ");
  const { name, ignored: lost } = task.workflow;
  // Until the runtime reads the mark, the task would run as an ordinary one, and cost like one.
  const typical = found.typical[lost ? "standard" : name] || {};
  return card("Próxima tarefa", null, el("p", {}, taskLink(task.id, task.title), " ", workflow(name)),
    empty(task.summary), lost && ignored(),
    typical.cost && typical.seconds && el("p", {}, `Uma entrega típica custa ${say.usd(typical.cost)} e leva `
      + `${say.duration(typical.seconds)}, sem contar esperas.`),
    before ? empty(`Ela pode começar quando ${before} terminar.`) : found.commands.run && command(found.commands.run));
}

function recent(cycles) {
  const tasks = ({ whole, task, title }) => (whole.tasks.length > 1
    ? whole.tasks.map((name, index) => [index > 0 && ", ", taskLink(name)]) : taskLink(task, title));
  const lasted = cycle => cycle.ended_at && (new Date(cycle.ended_at) - new Date(cycle.started_at)) / 1000;
  return card("Ciclos anteriores", null, cycles.length ? table(
    ["Início", wide("Tarefa"), "Resultado", number("Duração"), number("Sessões"), number("Custo")],
    cycles.map(cycle => [say.moment(cycle.started_at),
      el("div", {}, tasks(cycle), cycle.purpose !== "implementation" && say.PURPOSES[cycle.purpose]
        && el("span", { class: "soft" }, ` · ${say.PURPOSES[cycle.purpose]}`)),
      badge(cycle.state, cycle.cause), say.duration(lasted(cycle)), String(cycle.whole.sessions),
      say.usd(cycle.whole.cost)]),
  ) : empty("Nenhum ciclo registrado neste projeto."));
}

function progress({ states, experiment }) {
  const of = say.total(Object.values(states));
  return el("p", { class: "soft" },
    of > 0 && `${states.DONE || 0} de ${say.plural(of, "tarefa concluída", "tarefas concluídas")}`,
    experiment && [of > 0 && " · ", el("a", { href: "#experimento" },
      `experimento em ${experiment.done} de ${say.plural(experiment.of, "execução", "execuções")}`)]);
}

export default {
  id: "status",
  title: "Status",
  path: () => "status",
  chosen: parts => parts.length === 3 && parts.join("/"),
  draw(found, page) {
    const open = found.cycles.filter(cycle => OPEN.includes(cycle.state));
    // A cycle that ends with a detail open stays on the page until the person closes it.
    const kept = !open.some(cycle => holds(cycle, page)) && found.cycles.find(cycle => holds(cycle, page));
    const cards = kept ? [...open, kept] : open;
    return [
      progress(found),
      answered(page),
      alerts(found, page),
      !open.length && card(null, null, empty("Nenhum ciclo em execução.")),
      cards.map(cycle => shown(found, cycle, page)),
      page.chosen && !cards.some(cycle => holds(cycle, page)) && card(null, null, detail(page, HOME)),
      el("div", { class: "pair" }, following(found), waiting(found)),
      recent(found.cycles.filter(cycle => !cards.includes(cycle))),
    ];
  },
};
