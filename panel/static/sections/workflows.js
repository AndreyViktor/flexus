// The agent of each step in each workflow: exact version, effort, price and what it already did.
import { call, el } from "../dom.js";
import * as say from "../format.js";
import { card, command, empty, fold, notice, number, role, table, wide } from "../parts.js";

// Mark of the backlog that chooses each workflow, and its use as docs/WORKFLOW.md gives it.
const CHOICES = {
  lightweight: ["[TRIVIAL] motivo", "Mudança pequena e localizada, sem contrato, estado ou formato novo."],
  standard: ["nenhuma", "Comportamento novo ou alterado, com teste. Na dúvida, é este."],
  critical: ["[FLUXO:critical] motivo", "Dados gravados ou contratos, em que um defeito pode escapar de uma revisão."],
};
const STAGES = { task: "da tarefa", feature: "da feature" };
const WHEN = { failures: ["falha de entrega", "falhas de entrega"], corrections: ["correção", "correções"] };
const DUTIES = {
  technical_planner: "Planeja a entrega e define os critérios.", tester: "Escreve o teste que falha.",
  developer: "Implementa e corrige.", reviewer: "Aprova ou pede correção.",
  second_reviewer: "Revisa de novo, sem ver o primeiro parecer.",
};
const ORIGINS = { project: "Escolha do projeto", default: "Padrão do Flexus" };
const EFFORTS = ["low", "medium", "high", "xhigh", "max"];
const OTHER = "outra";
// Choices not applied yet: role → {model, effort}. They survive a visit to another section.
let chosen = {};
let project = null;

const configured = agent => ({ model: agent.configured, effort: agent.effort || null });
const same = (a, b) => a.model === b.model && a.effort === b.effort;

/** What the page knows about one role: the agent in use, the versions of its harness and what each one costs. */
function options(found, name) {
  const agent = found.agents[name];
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

/** How a choice compares with the agent in use, and what it already did in this step. */
function facts(own, history, choice) {
  const version = versionOf(own, choice.model);
  const item = own.versions.find(({ id }) => id === version);
  const again = own.costs[version];
  const past = history.find(row => row.role === own.name && row.model === version && row.effort === choice.effort);
  const first = past && past.first_review;
  const lines = [item && item.price
    ? `US$ ${say.rate(item.price.input)} de entrada e ${say.rate(item.price.output)} de saída por milhão de tokens`
    : "Sem preço na tabela"];
  if (again && version !== own.agent.model) {
    lines.push(`Com os mesmos tokens de hoje, ${say.usd(again.cost)} por sessão (${say.change(again.change)})`);
  }
  if (past) {
    lines.push(`${say.sessionsOf(past.sessions)} nesta etapa: ${say.usd(past.cost)} e ${say.duration(past.seconds)} em `
      + `mediana${first && first.tasks ? `, primeira revisão aprovada em ${first.approved} de ${first.tasks}` : ""}`);
  } else {
    lines.push("Nenhuma sessão nesta etapa com este esforço");
  }
  if (!same(choice, configured(own.agent)) && choice.model === version && own.runtime && !own.runtime.versions) {
    lines.push(item && item.aliases.length
      ? `O runtime atual só aceita alias: a mudança usa ${item.aliases.join(" ou ")}, que hoje é esta versão`
      : "O runtime atual só aceita alias: esta versão espera a promoção de T069");
  }
  return lines.map(text => el("div", {}, `${text}.`));
}

function modelField(own) {
  const { name, agent, versions, costs } = own;
  const compared = ({ id }) => (costs[id] && id !== agent.model ? `${id} · ${say.change(costs[id].change)}` : id);
  const aliases = versions.flatMap(({ id, aliases: names }) => names.map(alias => [alias, id]));
  return el("select", { "aria-label": `Modelo de ${say.ROLE_NAMES[name]}` },
    el("optgroup", { label: "Versão exata" }, versions.map(item => el("option", { value: item.id }, compared(item)))),
    el("optgroup", { label: "Alias, que muda com o runtime" },
      aliases.map(([alias, id]) => el("option", { value: alias }, `${alias} (hoje ${id})`))),
    el("option", { value: OTHER }, "Outra versão…"));
}

/** Fields of one step. The choice is kept until the person prepares the change or undoes it. */
function chooser(found, name, changed) {
  const own = options(found, name);
  const current = configured(own.agent);
  const model = modelField(own);
  const typed = el("input", {
    type: "text", placeholder: "claude-…", "aria-label": `Outra versão para ${say.ROLE_NAMES[name]}`,
  });
  const effort = el("select", { "aria-label": `Esforço de ${say.ROLE_NAMES[name]}` });
  const about = el("div", { class: "soft facts" });
  const box = el("div", { class: "chooser" }, el("div", { class: "row" }, model, typed, effort), about);

  const show = choice => {
    const listed = [...model.options].some(option => option.value === choice.model);
    model.value = listed ? choice.model : OTHER;
    typed.hidden = listed;
    typed.value = listed ? "" : choice.model;
    effort.replaceChildren(el("option", { value: "" }, say.effortName(null)),
      ...effortsOf(own, choice.model).map(item => el("option", { value: item }, item)));
    effort.value = choice.effort || "";
    about.replaceChildren(...facts(own, found.history, choice));
    box.classList.toggle("changed", !same(choice, current));
  };
  const choose = () => {
    const wanted = model.value === OTHER ? typed.value.trim() : model.value;
    typed.hidden = model.value !== OTHER;
    if (!wanted) {
      typed.focus();
      return;
    }
    const kept = effort.value || null;
    const choice = { model: wanted, effort: kept && !effortsOf(own, wanted).includes(kept) ? "high" : kept };
    if (same(choice, current)) delete chosen[name];
    else chosen[name] = choice;
    show(choice);
    changed();
  };
  for (const field of [model, typed, effort]) field.addEventListener("change", choose);
  show(chosen[name] || current);
  return box;
}

/** What the choices together do to the cost of a whole delivery. Nobody knows yet the tokens of another effort. */
function effect(found) {
  const { cost, shares } = found.delivery;
  const entries = Object.entries(chosen).map(([name, choice]) => ({ name, choice, own: options(found, name) }));
  const priced = entries.filter(({ choice, own }) => versionOf(own, choice.model) !== own.agent.model)
    .map(({ name, choice, own }) => ({ name, share: shares[name], again: own.costs[versionOf(own, choice.model)] }));
  const known = priced.filter(({ share, again }) => share && again && again.change != null);
  const unknown = priced.filter(item => !known.includes(item)).map(({ name }) => say.ROLE_NAMES[name]);
  const all = known.reduce((sum, { share, again }) => sum + share * again.change, 0);
  return [
    cost && known.length > 0 && `Com os mesmos tokens, uma entrega típica iria de ${say.usd(cost)} para cerca de `
      + `${say.usd(cost * (1 + all))} (${say.change(all)}).`,
    unknown.length > 0 && `Não há dados para estimar o custo de ${unknown.join(" e ")}.`,
    entries.some(({ choice, own }) => choice.effort !== configured(own.agent).effort)
      && "Outro esforço muda a quantidade de tokens, e isso só aparece depois de rodar.",
  ].filter(Boolean).join(" ");
}

function proposal({ changes, notes, script, resume, diff }) {
  const name = ({ model, effort }) => `${model} · ${say.effortName(effort)}`;
  return card("Mudança preparada", "O painel não grava nada. Confira a mudança e rode o comando no terminal.",
    changes.length ? table(["Etapa", "De", "Para", "Versão que vai rodar"],
      changes.map(item => [role(item.role), name(item.from), name(item.to), item.version]))
      : empty("Nada a mudar no arquivo."),
    notes.map(note => notice(note.level, note.text)),
    script && [el("p", {}, "Aplica a diferença em flexus.yaml e faz o commit:"), command(script)],
    resume && [el("p", {}, "Depois do commit, faz a execução aberta usar os novos agentes:"), command(resume)],
    diff && fold("diferenca", "Ver a diferença", el("pre", {}, diff)));
}

function matrix(found, page) {
  const names = say.ROLES.filter(name => found.agents[name]);
  const answer = el("div", { role: "status" });
  const count = el("span", { class: "soft" });
  const sum = el("p", { "aria-live": "polite" });
  const prepare = el("button", { class: "button primary", type: "button" }, "Preparar mudança");
  const undo = el("button", { class: "button", type: "button" }, "Desfazer escolhas");
  const fields = Object.fromEntries(names.map(name => [name, el("div", {})]));

  const refresh = () => {
    const of = Object.keys(chosen).length;
    count.textContent = of ? `${say.plural(of, "etapa mudou", "etapas mudaram")} só aqui, até você aplicar.` : "";
    sum.textContent = of ? effect(found) : "";
    prepare.disabled = undo.disabled = !of;
    answer.replaceChildren();
  };
  const draw = () => {
    for (const name of names) fields[name].replaceChildren(chooser(found, name, refresh));
    refresh();
  };
  prepare.addEventListener("click", async () => {
    prepare.disabled = true;
    try {
      answer.replaceChildren(proposal(await call("/api/propose", { project: page.project, changes: chosen })));
    } catch (error) {
      answer.replaceChildren(card(null, null, notice("critical", error.message)));
    }
    answer.scrollIntoView({ block: "nearest" });
    prepare.disabled = false;
  });
  undo.addEventListener("click", () => {
    chosen = {};
    draw();
  });
  const where = name => {
    const own = found.flows.filter(({ roles }) => roles.includes(name)).map(({ id }) => say.WORKFLOWS[id]);
    return own.length === found.flows.length ? "Todos" : own.join(" e ") || "Nenhum";
  };
  draw();
  return [card("Agente de cada etapa",
    "As etapas são do Flexus, e o agente de cada uma é escolha do projeto, em flexus.yaml. Um alias muda sozinho "
      + "quando o runtime é promovido.",
    table(["Etapa", wide("Agente"), "Workflows"], names.map(name => [
      el("div", {}, role(name), el("div", { class: "soft duty" }, DUTIES[name]),
        el("div", { class: "soft duty" }, `${ORIGINS[found.agents[name].origin]}.`)), fields[name], where(name)])),
    empty("Uma etapa usa o mesmo agente em todos os workflows. Um agente por workflow muda o Runner e está em T070."),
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
    line("Etapas", ({ roles }) => el("div", {}, roles.map((name, index) =>
      [index > 0 && el("span", { class: "soft" }, " → "), role(name)]))),
    line("Teste que falha antes do código", ({ red }) => (red ? "exigido" : "não exige")),
    line("Gates exigidos", ({ gates }) => gates.map(name => STAGES[name] || name).join(" e ")),
    line("Correções, no máximo", ({ corrections }) => String(corrections)),
    line("Recuperações, no máximo", ({ recoveries }) => String(recoveries)),
    line("Troca para um agente mais forte", ({ escalation }) => (escalation ? steps(escalation) : "nunca")),
  ]),
  empty(adjusted.length ? `O projeto ajustou ${adjusted.join(" e ")} em flexus.yaml. O resto é padrão do Flexus.`
    : "São os padrões do Flexus. O projeto pode ajustar cada um em flexus.yaml, sem passar do limite do runtime."));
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
  // The periodic reading never discards what the person is choosing.
  busy: () => Object.keys(chosen).length > 0,
  draw(found, page) {
    if (project !== page.project) {
      project = page.project;
      chosen = {};
    }
    if (found.error) return [card("Configuração ilegível", null, notice("critical", found.error)), history(found)];
    return [flows(found), ...matrix(found, page), history(found)];
  },
};
