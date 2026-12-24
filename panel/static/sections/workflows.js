// The agent of each step in each workflow: exact version, effort, price and what it already did.
import { call, el } from "../dom.js";
import * as say from "../format.js";
import { agent, card, command, empty, fold, notice, number, role, table, wide } from "../parts.js";

// Mark of the backlog that chooses each workflow, and its use as docs/WORKFLOW.md gives it.
const CHOICES = {
  lightweight: ["[TRIVIAL] motivo", "Mudança pequena e localizada, sem contrato, estado ou formato novo."],
  standard: ["nenhuma", "Comportamento novo ou alterado, com teste. Na dúvida, é este."],
  critical: ["[FLUXO:critical] motivo",
    "Só quando um defeito causaria dano difícil de reparar: perda de dados, segurança ou ação irreversível."],
};
const STAGES = { task: "da tarefa", feature: "da feature" };
const WHEN = { failures: ["falha de entrega", "falhas de entrega"], corrections: ["correção", "correções"] };
const DUTIES = {
  technical_planner: "Planeja a entrega e define os critérios.", tester: "Escreve o teste que falha.",
  developer: "Implementa e corrige.", reviewer: "Aprova ou pede correção.",
  second_reviewer: "Revisa de novo, sem ver o primeiro parecer.",
};
const ORIGINS = { workflow: "Hoje com agente próprio", project: "Escolha do projeto", default: "Padrão do Flexus" };
const EFFORTS = ["low", "medium", "high", "xhigh", "max"];
const OTHER = "outra";
// The agent of every workflow that has none of its own in the step.
const BASE = "base";
const SHARED = "todos";
// Address of each view, with the agents that it edits.
const VIEWS = { todos: BASE, leve: "lightweight", padrao: "standard", critico: "critical" };
// Choices not applied yet: view → step → {model, effort}, or null to use the agent of all. They survive a visit to
// another view and to another section.
let chosen = {};
// The last answer of the server for them: the agents that each workflow would use, the cost and the command. The page
// never repeats the rules of Flexus about who inherits what.
let made = null;
// The person asked to see the command.
let prepared = false;
let project = null;
let turn = 0;

const title = scope => (scope === BASE ? "Todos" : say.WORKFLOWS[scope]);
const configured = agent => ({ model: agent.configured, effort: agent.effort || null });
const pending = () => Object.values(chosen).flatMap(roles => Object.keys(roles));

function forget() {
  chosen = {};
  made = null;
  prepared = false;
  turn += 1;
}

function drop(scope, name) {
  delete chosen[scope][name];
  if (!Object.keys(chosen[scope]).length) delete chosen[scope];
}

/** Agents of a view, in use or after the choices: both come from the server in the same form. */
const agentsOf = ({ agents, flows }, scope) => (scope === BASE ? agents : flows.find(({ id }) => id === scope).agents);
const after = found => (made && made.after) || found;

/** What the fields of a step show: the choice, or the agent that it would use. Null is the agent of all. */
function wanted(found, scope, name) {
  const choice = (chosen[scope] || {})[name];
  if (choice !== undefined) return choice;
  const agent = agentsOf(after(found), scope)[name];
  return scope === BASE || agent.origin === "workflow" ? configured(agent) : null;
}

/** What the page knows about one step: the agent in use, the versions of its harness and what each one costs. */
function options(found, scope, name) {
  const agent = agentsOf(found, scope)[name];
  const versions = found.models.filter(item => item.harness === agent.harness);
  return { name, agent, versions, costs: found.repriced[name] || {}, runtime: found.runtime };
}

/** Exact version of a choice. The alias in use has the one of the runtime, which runs the cycle. */
function versionOf({ agent, versions }, model) {
  if (model === agent.configured) return agent.model;
  const item = versions.find(({ id, aliases }) => id === model || aliases.includes(model));
  return item ? item.id : model;
}

/** Efforts that the version applies. One that the panel does not know may accept any. */
function effortsOf(own, model) {
  const item = own.versions.find(({ id }) => id === versionOf(own, model));
  return item ? item.efforts : EFFORTS;
}

const change = ({ costs }, before, after) => (costs[before] && costs[after] ? costs[after] / costs[before] - 1 : null);

/** How a choice compares with the agent in use, and what it already did in this step. */
function facts(own, history, choice) {
  const version = versionOf(own, choice.model);
  const item = own.versions.find(({ id }) => id === version);
  const past = history.find(row => row.role === own.name && row.model === version && row.effort === choice.effort);
  const first = past && past.first_review;
  const lines = [item && item.price
    ? `US$ ${say.rate(item.price.input)} de entrada e ${say.rate(item.price.output)} de saída por milhão de tokens`
    : "Sem preço na tabela"];
  const moved = change(own, own.agent.model, version);
  if (moved != null && version !== own.agent.model) {
    lines.push(`Com os mesmos tokens de hoje, ${say.usd(own.costs[version])} por sessão (${say.change(moved)})`);
  }
  if (past) {
    lines.push(`${say.sessionsOf(past.sessions)} nesta etapa: ${say.usd(past.cost)} e ${say.duration(past.seconds)} em `
      + `mediana${first && first.tasks ? `, primeira revisão aprovada em ${first.approved} de ${first.tasks}` : ""}`);
  } else {
    lines.push("Nenhuma sessão nesta etapa com este esforço");
  }
  if (choice.model !== own.agent.configured && choice.model === version && own.runtime && !own.runtime.versions) {
    lines.push(item && item.aliases.length
      ? `O runtime atual só aceita alias: a mudança usa ${item.aliases.join(" ou ")}, que hoje é esta versão`
      : "O runtime atual só aceita alias: esta versão espera a promoção de T069");
  }
  return lines.map(text => el("div", {}, `${text}.`));
}

function modelField(own, shared) {
  const { name, agent, versions } = own;
  const compared = ({ id }) => {
    const moved = change(own, agent.model, id);
    return moved != null && id !== agent.model ? `${id} · ${say.change(moved)}` : id;
  };
  const aliases = versions.flatMap(({ id, aliases: names }) => names.map(alias => [alias, id]));
  return el("select", { "aria-label": `Modelo de ${say.ROLE_NAMES[name]}` },
    shared,
    el("optgroup", { label: "Versão exata" }, versions.map(item => el("option", { value: item.id }, compared(item)))),
    el("optgroup", { label: "Alias, que muda com o runtime" },
      aliases.map(([alias, id]) => el("option", { value: alias }, `${alias} (hoje ${id})`))),
    el("option", { value: OTHER }, "Outra versão…"));
}

/** Fields of one step. The choice is kept until the person applies it or undoes it. */
function chooser(found, scope, name, changed) {
  const own = options(found, scope, name);
  const shared = scope === BASE ? null : el("option", { value: SHARED });
  const model = modelField(own, shared);
  const typed = el("input", {
    type: "text", placeholder: "claude-…", "aria-label": `Outra versão para ${say.ROLE_NAMES[name]}`,
  });
  const effort = el("select", { "aria-label": `Esforço de ${say.ROLE_NAMES[name]}` });
  const about = el("div", { class: "soft facts" });
  const box = el("div", { class: "chooser" }, el("div", { class: "row" }, model, typed, effort), about);

  const show = () => {
    const choice = wanted(found, scope, name);
    const general = agentsOf(after(found), BASE)[name];
    const values = choice || configured(general);
    if (shared) shared.textContent = `Igual ao de todos (${general.model} · ${say.effortName(general.effort)})`;
    const listed = [...model.options].some(option => option.value === values.model);
    model.value = !choice ? SHARED : listed ? values.model : OTHER;
    typed.hidden = !choice || listed;
    typed.value = typed.hidden ? "" : values.model;
    effort.hidden = !choice;
    // A workflow inherits the effort of all, so only the agent of all can leave it to the harness.
    const free = !shared || !general.effort || !values.effort;
    effort.replaceChildren(...[free && el("option", { value: "" }, say.effortName(null)),
      ...effortsOf(own, values.model).map(item => el("option", { value: item }, item))].filter(Boolean));
    effort.value = values.effort || "";
    about.replaceChildren(...facts(own, found.history, values));
    box.classList.toggle("changed", Boolean(chosen[scope] && name in chosen[scope]));
  };
  const choose = () => {
    const picked = model.value === OTHER ? typed.value.trim() : model.value;
    if (!picked) {
      typed.hidden = false;
      typed.focus();
      return;
    }
    const kept = effort.value || null;
    chosen[scope] = { ...chosen[scope], [name]: picked === SHARED && shared ? null
      : { model: picked, effort: kept && !effortsOf(own, picked).includes(kept) ? "high" : kept } };
    show();
    changed();
  };
  for (const field of [model, typed, effort]) field.addEventListener("change", choose);
  show();
  // An answer that arrives while the person types another version does not take the field away.
  return { box, show: () => document.activeElement !== typed && show() };
}

/** What the choices do to the cost of a delivery of one workflow. */
function effectOn({ workflow, cost, change: moved, unknown }) {
  const name = title(workflow);
  if (!cost) return `${name}: nenhuma entrega concluída para estimar o custo.`;
  const result = Math.abs(moved) < 0.005 ? `continuaria em cerca de ${say.usd(cost)}`
    : `iria de ${say.usd(cost)} para cerca de ${say.usd(cost * (1 + moved))} (${say.change(moved)})`;
  return [moved != null && `${name}: com os mesmos tokens, uma entrega típica ${result}.`,
    unknown.length > 0 && `${name}: não há dados para estimar o custo de `
      + `${unknown.map(role => say.ROLE_NAMES[role]).join(" e ")}.`].filter(Boolean).join(" ");
}

/** The cost of the choices, or why the server refuses them. Nobody knows yet the tokens of another effort. */
function effect() {
  if (!made) return [];
  if (made.error) return [notice("critical", made.error)];
  const other = made.changes.some(({ from, to }) => from.effort !== to.effort);
  return [...made.effects.map(effectOn),
    other && "Outro esforço muda a quantidade de tokens, e isso só aparece depois de rodar."]
    .filter(Boolean).map(text => el("p", {}, text));
}

function proposal({ changes, notes, script, resume, diff }, flows) {
  // Where each agent comes from matters when the workflow starts or stops having its own.
  const side = ({ model, effort, own }, other) => el("div", {}, `${model} · ${say.effortName(effort)}`,
    (own || other.own) && el("div", { class: "soft" }, own ? "próprio do workflow" : "de todos"));
  const where = names => (names.length === flows.length ? "Todos" : names.map(title).join(" e ") || "Nenhum hoje");
  return card("Mudança preparada", "O painel não grava nada. Confira a mudança e rode o comando no terminal.",
    changes.length ? table(["Etapa", "Workflows", "De", "Para", "Versão que vai rodar"],
      changes.map(item => [role(item.role), where(item.where), side(item.from, item.to), side(item.to, item.from),
        item.version]))
      : empty("Nada a mudar no arquivo."),
    changes.some(item => !item.where.length)
      && empty("Nenhum hoje: todo workflow com essa etapa já tem um agente próprio nela."),
    notes.map(note => notice(note.level, note.text)),
    script && [el("p", {}, "Aplica a diferença em flexus.yaml e faz o commit:"), command(script)],
    resume && [el("p", {}, "Depois do commit, faz a execução aberta usar os novos agentes:"), command(resume)],
    diff && fold("diferenca", "Ver a diferença", el("pre", {}, diff)));
}

/** One view for the agents of all and one for each workflow, with how many choices each one has. */
function views(scope) {
  const links = Object.entries(VIEWS).map(([id, own]) => [own, el("a", {
    href: `#workflows/${id}`, "aria-current": own === scope && "page" })]);
  const show = () => links.forEach(([own, link]) => {
    const of = Object.keys(chosen[own] || {}).length;
    link.textContent = title(own) + (of ? ` (${of})` : "");
  });
  return { nav: el("nav", { class: "tabs", "aria-label": "Workflow do agente" }, links.map(([, link]) => link)), show };
}

const PARTS = { model: "o modelo", effort: "o esforço" };

/** Workflows that the agent of all reaches in a step. One with an agent of its own may still inherit a part of it. */
function reach(found, name) {
  const flows = after(found).flows.filter(({ roles }) => roles.includes(name));
  const own = flows.filter(({ agents }) => agents[name].origin === "workflow");
  const rest = flows.filter(flow => !own.includes(flow)).map(({ id }) => title(id));
  return [rest.length === found.flows.length ? "Todos" : rest.join(" e ") || "Nenhum",
    ...own.map(({ id, agents }) => el("div", { class: "soft duty" }, agents[name].inherits.length
      ? `${title(id)}: só ${agents[name].inherits.map(part => PARTS[part]).join(" e ")}.`
      : `${title(id)} tem o próprio.`))];
}

/** Where the agent of a step comes from in the file, before any choice. */
function originOf(agent, scope) {
  if (scope === BASE) return ORIGINS[agent.origin];
  if (agent.origin !== "workflow") return "Hoje igual ao de todos";
  return ["Hoje com agente próprio", ...agent.inherits.map(part => `${PARTS[part]} é o de todos`)].join(", ");
}

function matrix(found, page, scope) {
  const names = scope === BASE ? say.ROLES.filter(name => found.agents[name])
    : found.flows.find(({ id }) => id === scope).roles;
  const answer = el("div", { role: "status" });
  const count = el("span", { class: "soft" });
  const sum = el("div", { "aria-live": "polite" });
  const prepare = el("button", { class: "button primary", type: "button" }, "Preparar mudança");
  const undo = el("button", { class: "button", type: "button" }, "Desfazer escolhas");
  const places = Object.fromEntries(names.map(name => [name, el("div", {})]));
  const tabs = views(scope);

  const show = () => {
    const of = pending().length;
    count.textContent = of ? `${say.plural(of, "escolha existe", "escolhas existem")} só aqui, até você aplicar.` : "";
    sum.replaceChildren(...effect());
    undo.disabled = !of;
    prepare.disabled = !of || Boolean(made && made.error);
    tabs.show();
    for (const name of names) places[name].replaceChildren(...reach(found, name));
    answer.replaceChildren(...(prepared && made && !made.error ? [proposal(made, found.flows)] : []));
  };
  /** Ask what the choices do. Only the answer to the latest ones counts. */
  const ask = async () => {
    turn += 1;
    const mine = turn;
    let reply;
    try {
      reply = await call("/api/propose", { project: page.project, changes: chosen });
    } catch (error) {
      reply = { error: error.message };
    }
    if (mine !== turn) return;
    // What the file already says is no longer a choice, as after the person ran the command.
    for (const [own, name] of reply.idle || []) drop(own, name);
    made = pending().length ? reply : null;
    prepared = prepared && Boolean(made);
    for (const { show: again } of Object.values(fields)) again();
    show();
  };
  const changed = () => {
    prepared = false;
    show();
    ask();
  };
  const fields = Object.fromEntries(names.map(name => [name, chooser(found, scope, name, changed)]));
  prepare.addEventListener("click", async () => {
    prepared = true;
    await ask();
    answer.scrollIntoView({ block: "nearest" });
  });
  undo.addEventListener("click", () => {
    forget();
    for (const { show: again } of Object.values(fields)) again();
    show();
  });
  show();
  // The file may have changed since the last answer.
  if (pending().length) ask();
  const about = name => el("div", {}, role(name), el("div", { class: "soft duty" }, DUTIES[name]),
    el("div", { class: "soft duty" }, `${originOf(agentsOf(found, scope)[name], scope)}.`));
  const { runtime } = found;
  return [card("Escolher os agentes",
    "O agente de cada etapa é escolha do projeto, em flexus.yaml. Em Todos, vale para os workflows sem agente próprio "
      + "na etapa. Um alias muda sozinho quando o runtime é promovido.",
    tabs.nav,
    scope !== BASE && runtime && !runtime.own_agents && notice("warning", `O runtime atual (${runtime.commit}) `
      + "ainda não aceita um agente só de um workflow. Você pode comparar aqui, e o comando aparece depois da próxima "
      + "promoção."),
    scope === BASE
      ? table(["Etapa", wide("Agente"), "Vale em"], names.map(name => [about(name), fields[name].box, places[name]]))
      : table(["Etapa", wide("Agente")], names.map(name => [about(name), fields[name].box])),
    sum, el("div", { class: "row" }, prepare, undo, count)), answer];
}

function history(found) {
  const rows = [...found.history].sort((a, b) =>
    say.ROLES.indexOf(a.role) - say.ROLES.indexOf(b.role) || b.last.localeCompare(a.last));
  return card("O que cada agente já fez",
    "Entregas, com custo e tempo medianos por sessão. As tarefas são diferentes, então a tabela sugere o que testar e "
      + "não prova qual agente é melhor.",
    rows.length ? table(["Etapa", "Modelo", "Esforço", number("Sessões"), number("Tarefas"), number("Custo"),
      number("Tempo"), number("Primeira revisão"), number("Último uso")],
    rows.map(({ role: name, model, effort, sessions, tasks, cost, seconds, first_review: first, last }) => [role(name),
      model || say.NONE, say.effortName(effort), String(sessions), String(tasks), say.usd(cost), say.duration(seconds),
      first && first.tasks ? `${first.approved} de ${first.tasks}` : say.NONE, say.day(last)]))
      : empty("Nenhuma sessão registrada."), rows.length > 0 && calibration(found.calibration));
}

/** Steps of an escalation, as "Developer: depois de 2 falhas de entrega, frontier". */
const steps = escalation => Object.entries(escalation || {}).flatMap(([name, list]) => list.map(step => {
  const trigger = Object.keys(WHEN).find(key => step[key]);
  return el("div", {}, `${say.ROLE_NAMES[name]}: depois de ${say.plural(step[trigger], ...WHEN[trigger])}, `
    + [step.model, step.effort].filter(Boolean).join(" · "));
}));

/** The workflows side by side, as the Runner resolves them for this project. */
function flows({ flows: list, runtime }) {
  const line = (label, value) => [label, ...list.map(value)];
  const adjusted = list.filter(flow => flow.adjusted.length).map(({ id }) => say.WORKFLOWS[id]);
  return card("Workflows", "Uma pessoa escolhe o workflow de cada tarefa, com uma marca e o motivo na linha do "
    + "backlog. Nenhum agente pode mudar essa escolha.",
  runtime && !runtime.workflows && notice("warning", `O runtime atual (${runtime.commit}) é anterior a estes workflows.`
    + " Ele roda toda tarefa como Padrão, ou como Leve com [TRIVIAL], e ignora [FLUXO:critical] sem avisar. A escolha "
    + "vale depois da próxima promoção."),
  table(["", ...list.map(({ id }) => wide(say.WORKFLOWS[id]))], [
    line("Para quê", ({ id }) => CHOICES[id][1]),
    line("Marca no backlog", ({ id }) => CHOICES[id][0]),
    line("Etapas e agentes", ({ roles, agents }) => el("ol", { class: "crew" }, roles.map(name => el("li", {},
      role(name), el("div", { class: "soft" }, agent(agents[name]), agents[name].origin === "workflow"
        && el("div", {}, "próprio deste workflow")))))),
    line("Teste que falha antes do código", ({ red }) => (red ? "exigido" : "não exige")),
    line("Gates exigidos", ({ gates }) => gates.map(name => STAGES[name] || name).join(" e ")),
    line("Correções, no máximo", ({ corrections }) => String(corrections)),
    line("Recuperações, no máximo", ({ recoveries }) => String(recoveries)),
    line("Troca para um agente mais forte", ({ escalation }) => (escalation ? steps(escalation) : "nunca")),
  ]),
  empty(adjusted.length ? `O projeto ajustou as regras de ${adjusted.join(" e ")} em flexus.yaml. O resto é padrão do `
    + "Flexus." : "As regras são os padrões do Flexus. O projeto pode ajustar cada uma em flexus.yaml, sem passar do "
    + "limite do runtime."));
}

/** Changes of agent that the report proposes, or why it proposes none. */
function calibration({ proposed, without_sample: without, of, minimum }) {
  if (!proposed.length) {
    return empty(`O Flexus só propõe trocar um agente com ${minimum} tarefas aceitas em cada opção. Hoje não propõe `
      + `nenhuma troca${without ? `, e ${without} de ${of} etapas ainda não têm essa amostra` : ""}.`);
  }
  const name = ({ alias, effort }) => `${alias || "versão exata"} · ${say.effortName(effort)}`;
  const facts = ({ tasks, cost_per_task_usd: cost }) => `${say.usd(cost)} por tarefa, em ${tasks}`;
  return el("div", {}, el("h3", {}, "Trocas propostas pelo relatório"),
    table(["Workflow", "Etapa", wide("Hoje"), wide("Proposta")], proposed.map(row => [say.WORKFLOWS[row.profile],
      role(row.role), el("div", {}, name(row.current), empty(facts(row.current))),
      el("div", {}, name(row.alternative), empty(facts(row.alternative)))])),
    empty("A aprovação na primeira revisão não cai em nenhuma delas. Uma pessoa decide cada troca."));
}

export default {
  id: "workflows",
  title: "Workflows",
  path: () => "workflows",
  draw(found, page) {
    if (project !== page.project) {
      project = page.project;
      forget();
    }
    if (found.error) return [card("Configuração ilegível", null, notice("critical", found.error)), history(found)];
    return [flows(found), ...matrix(found, page, VIEWS[page.argument[0]] || BASE), history(found)];
  },
};
