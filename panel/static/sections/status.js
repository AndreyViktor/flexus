// What runs now, whether it goes well, what asks for a person and what comes next.
import { about } from "../about.js";
import { call, el } from "../dom.js";
import * as say from "../format.js";
import { detail, stepDetail } from "../detail.js";
import { openRound } from "../rounds.js";
import {
  badge, card, command, diagram, empty, fold, ignored, notice, pace, phaseText, since, stats, taskLink, workflow,
} from "../parts.js";

const OPEN = ["running", "unknown"];
// A task that waits for a person is not an urgent alert.
const STANDING = ["human", "acceptance"];
const HOME = "#status";
const WAITS = { quota: "a cota renovar", provider: "o provedor voltar" };
// What the Runner answered to the last action. It stays until the person closes it.
let answer = null;

/** The execution that this cycle is the latest one of, while it did not end. */
const own = (found, cycle) => found.executions.find(item => item.id === cycle.execution) || null;

/** The commands of the execution of an alert, which name it when there is more than one. */
const commandsOf = (found, item) => (found.executions.find(({ id }) => id === item.execution) || found).commands;

const runKey = (task, run) => run.number != null && `${run.cycle}/${task}/${run.number}`;

/** The name of a box in an address. A task ahead has its own, because it may also have an earlier delivery. */
const boxName = ({ task, plan }, step) => `${task}/${plan ? "plano-" : ""}${step.id}`;

/** Whether the address asks for this step: by one of its sessions or by the name of the box. */
const asks = (entry, step, { chosen, opened }) => opened === boxName(entry, step)
  || Boolean(chosen) && step.kind === "role" && step.runs.some(run => runKey(entry.task, run) === chosen);

/**
 * The diagram of a task and, under it, the detail of the box that the address asks for. The open round of gates stands
 * under the diagram or, when its box is open, only in the detail of that box.
 */
function path(entry, page, flow) {
  const { task, diagram: data } = entry;
  // The same task may exist in two projects, so the names of another one carry its id.
  const prefix = page.other ? `${page.other}/` : "";
  const round = entry.round && openRound(`${prefix}${entry.cycle}`, entry.round, page.gates);
  if (!data) return round;
  const step = data.steps.find(item => asks(entry, item, page));
  const boxes = diagram(data, {
    flow: `${prefix}${flow}-${task}`, label: `Etapas de ${task}`,
    link: item => {
      // A role opens its latest session. The others, and a session without record yet, open what the status has.
      const last = item.kind === "role" && item.runs[item.runs.length - 1];
      const session = last && runKey(task, last);
      return {
        key: `${prefix}step/${boxName(entry, item)}`, open: asks(entry, item, page), closed: HOME,
        address: `${HOME}/${session || boxName(entry, item)}`,
      };
    },
  });
  // A box of another project opens that project at the step.
  if (page.other) {
    return el("div", { on: { click: event => {
      const link = event.target.closest("a");
      if (!link) return;
      event.preventDefault();
      page.choose(page.other, link.getAttribute("href"));
    } } }, boxes, round);
  }
  if (!step) return [boxes, round];
  if (page.chosen) return [boxes, round, detail(page, HOME, task, step)];
  const current = step.kind !== "role" && step.id === data.at;
  const waits = current && (entry.waiting_since || (entry.wait && entry.wait.kind === "gates"));
  const inside = current && (round || (waits && el("p", {}, "Esperando a vez dos gates. Nenhum gate começou.")));
  return [boxes, !current && round, stepDetail(task, step, HOME, inside, "#status", page.gates)];
}

const holds = (entry, page) => Boolean(entry.diagram && entry.diagram.steps.some(step => asks(entry, step, page)));

function gates(cycle) {
  if (!cycle.gates.length) return null;
  const failed = cycle.gates.filter(item => item.status !== "PASS").map(item => item.gate);
  return ["Gates da última rodada", `${cycle.gates.length - failed.length} de ${cycle.gates.length}`,
    failed.length > 0 && `falhou: ${failed.join(", ")}`];
}

const button = (label, listener) => el("button", { class: "button", type: "button", on: { click: listener } }, label);

/** Pause and cancellation of one execution. One that already stopped can only be cancelled. */
function buttons(execution, task, page, working) {
  // Without a first choice, no reason enters the records by accident: one of them counts as a failure of quality.
  const reason = el("select", { "aria-label": "Motivo do cancelamento" },
    el("option", { value: "" }, "Motivo do cancelamento"),
    page.overview.reasons.map(name => el("option", { value: name }, say.REASONS[name] || name)));
  const act = (action, question) => async () => {
    if (!confirm(question)) return;
    // The answer shows in the open project, also for a card of another one.
    const project = page.other || page.project;
    try {
      const sent = { project, action, task, execution, reason: reason.value };
      answer = { project: page.project, text: (await call("/api/action", sent)).output };
    } catch (error) {
      answer = { project: page.project, text: error.message };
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
  if (page.overview.actions) return buttons(execution.id, cycle.task, page, true);
  const { pause } = execution.commands;
  return pause && fold(`controles-${page.other || ""}-${execution.id}`, "Pausar pelo terminal", [
    empty("O ciclo termina a sessão atual e para antes da próxima. "
      + "Para ter os botões aqui, abra o painel com flexus panel --allow-actions."), command(pause)]);
}

/** The task of a card. One of another project says which, and has no page in this one. */
const named = ({ task, title }, page) => (page.other ? `${page.name} · ${task} ${title || ""}`
  : taskLink(task, title));

/** A title of a card with the icon that says what its task is. */
const titled = (title, entry, page) => el("div", { class: "titled" }, title, about(entry, page.other));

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
    el("div", { class: "row spread" }, titled(el("h2", {}, named(cycle, page)), cycle, page),
      el("span", {}, workflow(cycle.workflow.name, true), badge(cycle.state, cycle.cause),
        el("span", { class: "soft" }, ` · ${say.PURPOSES[cycle.purpose] || ""}`))),
    phase && el("p", { class: "phase" }, phaseText(phase)),
    phase && phase.kind === "session" && el("p", { class: "soft" },
      since(cycle.last_activity, time => `Última resposta do modelo há ${time}.`)),
    phase && ["session", "checks"].includes(phase.kind) && pace(phase),
    !cycle.round && phase && phase.kind === "checks"
      && empty("O Runner grava o resultado dos gates só no fim da rodada."),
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
    path(cycle, page, "status"));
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
  if (item.kind === "irreversible") {
    const effects = item.effects.map(({ refusal, action }) => `${say.ACTIONS[action] || action} (recusa ${refusal})`);
    return `A revisão confirmou um efeito sem volta de uma ação recusada: ${effects.join(", ")}. O ciclo seguiu. `
      + "Confira o que aconteceu e marque como visto.";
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
// A stopped execution has a card with its diagram. A cancelled one has nothing else to cancel.
const CARDED = [...CANCELLABLE, "cancelled"];

/** What to run and what to press for an execution that no process continues. */
function actions(found, item, page) {
  const way = !item.trial && commandsOf(found, item)[WAY_OUT[item.kind]];
  return [way && command(way), item.command && command(item.command), page.overview.actions && !item.trial && CANCELLABLE.includes(item.kind)
    && buttons(item.execution, item.task, page, false)];
}

/** Executions that stopped, each with the delivery of its task. The others stay in the alerts. */
const stops = found => found.attention.filter(item => item.trial === false && CARDED.includes(item.kind))
  .map(item => ({ item, cycle: found.cycles.find(cycle => cycle.cycle === item.cycle && cycle.task === item.task) }))
  .filter(({ cycle }) => cycle);

function stopped({ item, cycle }, found, page) {
  return el("section", { class: `card${item.level === "critical" ? " alert" : ""}` },
    el("div", { class: "row spread" }, titled(el("h2", {}, named(cycle, page)), cycle, page),
      el("span", {}, workflow(cycle.workflow.name, true), badge(cycle.state, cycle.cause))),
    notice(item.level, el("p", {}, alertText(item)), actions(found, item, page)),
    path(cycle, page, "parada"));
}

function alerts(found, page, carded) {
  const urgent = found.attention.filter(item => !STANDING.includes(item.kind) && !carded.includes(item));
  return urgent.length > 0 && card("Atenção agora", null, urgent.map(item => notice(item.level,
    el("p", {}, taskLink(item.task), " · ", alertText(item)), actions(found, item, page))));
}

function waiting(found) {
  const items = found.attention.filter(item => STANDING.includes(item.kind));
  return card("Esperam uma pessoa", null, items.length ? items.map(item => notice("warning",
    el("p", {}, taskLink(item.task), item.kind === "acceptance" ? " · aceite pendente. " : " · ", item.text),
    item.missing.length > 0 && empty(`Antes disso falta ${item.missing.join(", ")}.`),
    item.more && fold(`pessoa-${item.task}`, "Ver o restante", el("p", {}, item.more))))
    : empty("Nenhuma tarefa espera uma ação sua."));
}

/** Tasks one under the other, each with its diagram. Only the first one starts open. */
const listed = (entries, page, flow, heading) => entries.map((entry, index) => fold(`${flow}-${entry.task || entry.id}`,
  heading(entry), path(entry, page, flow), index === 0 || holds(entry, page)));

/** A task that did not start, in the form of the ones that ran. */
const ahead = task => ({ ...task, task: task.id, plan: true });

function checkText({ state, cause, failed }) {
  if (state === "stopped") {
    const [name] = say.CAUSES[cause] || ["causa não registrada"];
    const refused = failed.length ? ` Gates reprovados: ${failed.join(", ")}.` : "";
    return `A conferência inicial parou: ${name}.${refused} Nenhuma tarefa começou.`;
  }
  if (state === "lost") {
    return "O Runner da conferência inicial não existe mais e não registrou o fim. Nenhuma tarefa começou.";
  }
  return state === "unknown" ? "Não foi possível verificar se o Runner ainda está ativo." : null;
}

/** A cycle that checks the project before its first task, or that stopped there. */
function checking(check, page) {
  const { state, waiting_since: waiting, since: start, usual, task } = check;
  const running = state === "running";
  const text = checkText(check);
  return el("section", { class: `card${running ? " live" : state === "stopped" || state === "lost" ? " alert" : ""}` },
    el("div", { class: "row spread" },
      el("h2", {}, page.other ? `${page.name} · Conferência do projeto` : "Conferência do projeto"),
      el("span", {}, badge(state, check.cause))),
    text && notice(state === "unknown" ? "warning" : "critical", el("p", {}, text)),
    running && el("p", { class: "phase" }, waiting
      ? since(waiting, time => `Esperando a vez dos gates há ${time}`)
      : since(start, time => `Conferindo o projeto antes da primeira tarefa há ${time}`)),
    running && !waiting && pace({ since: start, usual }),
    !running && el("p", {}, `A conferência durou ${say.duration(check.seconds)}.`),
    !check.round && check.gates.length > 0
      && empty(`Gates terminados: ${check.gates.map(item => `${item.gate} ${item.status}`).join(", ")}.`),
    task ? titled(el("p", {}, "Próxima tarefa: ", named(check, page)), check, page)
      : empty("Nenhuma tarefa está elegível."),
    path(expected(check), page, "conferencia"));
}

/** The diagram of the task that a check expects to start. */
const expected = check => ({ ...check, plan: true });

function following(found, page) {
  const { next: task, blocking } = found;
  // The queue is of the cycle of the principal checkout.
  const active = found.cycles.find(cycle => OPEN.includes(cycle.state) && cycle.execution === "principal");
  const queue = active ? found.queued.map(ahead) : [];
  if (queue.length) {
    return card("Na fila deste ciclo", `O Runner abre cada tarefa sozinho quando a anterior termina.`,
      listed(queue, page, "fila", ({ id, title }) => `${id} ${title || ""}`));
  }
  // The card of the check already shows it.
  if (found.checks.some(check => check.state === "running" && check.task === (task && task.id))) return null;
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
  return card("Próxima tarefa", null,
    titled(el("p", {}, taskLink(task.id, task.title), " ", workflow(name)), task, page),
    empty(task.summary), lost && ignored(),
    typical.cost && typical.seconds && el("p", {}, `Uma entrega típica custa ${say.usd(typical.cost)} e leva `
      + `${say.duration(typical.seconds)}, sem contar esperas.`),
    before ? empty(`Ela pode começar quando ${before} terminar.`)
      : !found.checks.some(check => check.state === "running") && found.commands.run && command(found.commands.run),
    task.diagram_error ? notice("warning", `Sem diagrama: ${task.diagram_error}`)
      : path(ahead(task), page, "proxima"));
}

function previous(found, page) {
  const heading = entry => {
    const lasted = entry.ended_at && (new Date(entry.ended_at) - new Date(entry.counted_from)) / 1000;
    return el("span", {}, `${entry.task} ${entry.title || ""} · `, badge(entry.state, entry.cause),
      el("span", { class: "soft num" }, ` · ${say.moment(entry.started_at)} · ${say.duration(lasted)} · `
        + say.usd(entry.cost)));
  };
  return card("Tarefas anteriores", null, found.previous.length ? listed(found.previous, page, "anterior", heading)
    : empty("Nenhuma outra tarefa registrada neste projeto."));
}

function progress({ states }) {
  const of = say.total(Object.values(states));
  return el("p", { class: "soft" },
    of > 0 && `${states.DONE || 0} de ${say.plural(of, "tarefa concluída", "tarefas concluídas")}`);
}

/** Every diagram that the page may show. */
const entries = found => [...found.checks.filter(check => check.task).map(expected),
  ...found.cycles.filter(cycle => OPEN.includes(cycle.state)),
  ...stops(found).map(({ cycle }) => cycle), ...found.previous, ...found.queued.map(ahead),
  ...(found.next ? [ahead(found.next)] : [])];

/** Who holds and who waits for the turn of the gates and the integration of each repository. */
function summary({ total, gates, integration }) {
  const names = items => items.map(({ name, task }) => `${task || "conferência inicial"} (${name})`).join(", ");
  const waits = items => items.map(item => el("span", {},
    since(item.since, time => `${names([item])} espera há ${time}. `)));
  const turn = ({ using, waiting }, unseen) => [
    using.length ? names(using) : waiting.length ? unseen : "livre",
    waiting.length > 0 && waits(waiting)];
  return card("Agora nesta máquina", null, stats(
    ["Execuções abertas", String(total)],
    ["Vez dos gates", ...turn(gates, "em uso por uma execução que o painel não mostra")],
    ...(integration.length ? integration.map(item => [`Integração de ${item.name}`,
      ...turn(item, "em uso por uma execução que o painel não mostra")])
      : [["Integração", "livre"]])));
}

/** The cards of one project: those that need a person and those that go on by themselves. */
function cards(found, page) {
  const halted = stops(found);
  const stalled = check => check.state !== "running";
  const open = found.cycles.filter(cycle => OPEN.includes(cycle.state));
  return {
    needs: [...halted.filter(({ item }) => !item.alone).map(stop => stopped(stop, found, page)),
      ...found.checks.filter(stalled).map(check => checking(check, page)),
      ...open.filter(cycle => cycle.state === "unknown").map(cycle => shown(found, cycle, page))],
    alone: [...found.checks.filter(check => !stalled(check)).map(check => checking(check, page)),
      ...open.filter(cycle => cycle.state === "running").map(cycle => shown(found, cycle, page)),
      ...halted.filter(({ item }) => item.alone).map(stop => stopped(stop, found, page))],
  };
}

/** With more than one open execution, of this and the other projects, the cards come in two groups. */
function together(found, page) {
  const groups = [cards(found, page), ...found.machine.others.map(({ project, name, status }) => cards(status,
    { ...page, other: project, name, gates: status.gates, chosen: null, opened: null }))];
  const group = (title, key) => {
    const listed = groups.flatMap(item => item[key]);
    return listed.length > 0 && [el("h2", {}, title), listed];
  };
  return [summary(found.machine), group("Precisam de você", "needs"), group("Continuam sozinhas", "alone")]
    .flat(Infinity);
}

export default {
  id: "status",
  title: "Status",
  path: () => "status",
  chosen: parts => parts.length === 3 && parts.join("/"),
  opened: parts => parts.length === 2 && parts.join("/"),
  /** The box that an address belongs to, so that the focus goes back to it. */
  box(found, address) {
    const parts = address.split("/");
    if (parts.length === 2) return `step/${address}`;
    for (const entry of entries(found)) {
      const step = entry.task === parts[1] && entry.diagram
        && entry.diagram.steps.find(item => asks(entry, item, { chosen: address }));
      if (step) return `step/${boxName(entry, step)}`;
    }
    return null;
  },
  draw(found, shared) {
    const page = { ...shared, gates: found.gates };
    const open = found.cycles.filter(cycle => OPEN.includes(cycle.state));
    const halted = stops(found);
    const many = found.machine.total > 1;
    const busy = found.checks.some(check => check.state === "running");
    // A session of an earlier delivery, which no diagram shows, still opens by its address.
    const orphan = page.chosen && !entries(found).some(entry => holds(entry, page));
    return [
      progress(found),
      answered(page),
      alerts(found, page, halted.map(({ item }) => item)),
      ...(many ? together(found, page) : [
        halted.map(stop => stopped(stop, found, page)),
        found.checks.map(check => checking(check, page)),
        !open.length && !busy && card(null, null, empty("Nenhum ciclo em execução.")),
        open.map(cycle => shown(found, cycle, page)),
      ]),
      orphan && card(null, null, detail(page, HOME)),
      following(found, page), waiting(found),
      previous(found, page),
    ];
  },
};
