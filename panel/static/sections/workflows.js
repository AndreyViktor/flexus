// The workflows as diagrams and, from the box of a step, the agent of it: exact version, effort, price and history.
import { el } from "../dom.js";
import * as say from "../format.js";
import { BASE, after, agentsOf, changes, choicesIn, openProject, title } from "../chooser.js";
import { frame } from "../detail.js";
import { card, diagram, empty, notice, number, role, table, wide } from "../parts.js";

const CHOICES = {
  lightweight: ["[TRIVIAL] motivo", "Mudança pequena e localizada, sem contrato, estado ou formato novo."],
  standard: ["nenhuma", "Comportamento novo ou alterado, com teste. Na dúvida, é este."],
  critical: ["[FLUXO:critical] motivo",
    "Só quando um defeito causaria dano difícil de reparar: perda de dados, segurança ou ação irreversível."],
};
const STAGES = { task: "da tarefa", feature: "da feature" };
const WHEN = { failures: ["falha de entrega", "falhas de entrega"], corrections: ["correção", "correções"] };
const ORIGINS = { workflow: "Hoje com agente próprio", project: "Escolha do projeto", default: "Padrão do Flexus" };
// Address of each card.
const CARDS = { leve: "lightweight", padrao: "standard", critico: "critical" };
const addressOf = id => Object.keys(CARDS).find(name => CARDS[name] === id);
const SHARED_TAB = "todos";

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

/** Steps of an escalation, as "Developer: depois de 2 falhas de entrega, frontier". */
const escalated = (escalation, only) => Object.entries(escalation || {}).filter(([name]) => !only || name === only)
  .flatMap(([name, list]) => list.map(step => {
    const trigger = Object.keys(WHEN).find(key => step[key]);
    return el("div", {}, `${say.ROLE_NAMES[name]}: depois de ${say.plural(step[trigger], ...WHEN[trigger])}, `
      + [step.model, step.effort].filter(Boolean).join(" · "));
  }));

/** The diagram of a workflow with the agents that it would use after the choices. */
function drawing(found, flow, page) {
  const next = after(found).flows.find(({ id }) => id === flow.id);
  const [name, step] = page.argument;
  const card = addressOf(flow.id);
  const agentOf = (flows, item) => flows.agents[item.id];
  return diagram({
    ...flow.diagram,
    steps: flow.diagram.steps.map(item => (item.kind === "role" ? { ...item, agent: agentOf(next, item) } : item)),
  }, {
    flow: `workflow-${flow.id}`, label: `Etapas do workflow ${say.WORKFLOWS[flow.id]}`,
    link: item => ({
      key: `step/${flow.id}/${item.id}`, open: name === card && step === item.id,
      address: `#workflows/${card}/${item.id}`, closed: `#workflows/${card}`,
    }),
    note: item => escalated(flow.escalation, item.id),
    changed: item => item.kind === "role" && ["model", "effort"]
      .some(key => agentOf(flow, item)[key] !== agentOf(next, item)[key]),
  });
}

/** The choice of the agent of one box, under the diagram of its workflow. */
function panel(found, page, flow, controls) {
  const [card, name, tab] = page.argument;
  const closed = `#workflows/${card}`;
  const heading = el("h3", {}, say.STEP_NAMES[name] || name);
  if (!flow.roles.includes(name)) {
    return frame(closed, heading, el("p", {}, say.DOES[name]), empty("Esta etapa é do Runner e não tem agente."));
  }
  const scope = tab === SHARED_TAB ? BASE : flow.id;
  const tabs = [[`${closed}/${name}`, "Só neste workflow", flow.id], [`${closed}/${name}/${SHARED_TAB}`, "Em todos",
    BASE]];
  const origin = el("p", { class: "soft" }, `${say.DOES[name]} ${originOf(agentsOf(found, scope)[name], scope)}.`);
  const reached = el("div", {});
  const nav = el("nav", { class: "tabs", "aria-label": "Onde vale o agente" });
  controls.update.push(() => {
    nav.replaceChildren(...tabs.map(([address, label, own]) => el("a", {
      href: address, "aria-current": own === scope && "page",
    }, choicesIn(own) ? `${label} (${choicesIn(own)})` : label)));
    if (scope === BASE) reached.replaceChildren(el("p", { class: "soft" }, "Vale em: ", reach(found, name)));
  });
  const { runtime } = found;
  return frame(closed, heading, nav, origin,
    scope !== BASE && runtime && !runtime.own_agents && notice("warning", `O runtime atual (${runtime.commit}) `
      + "ainda não aceita um agente só de um workflow. Você pode comparar aqui, e o comando aparece depois da próxima "
      + "promoção."),
    controls.field(scope, name), reached, controls.nodes);
}

/** One card for each workflow, as the Runner resolves it for this project. */
function cards(found, page) {
  const { flows: list, runtime } = found;
  const [open, step] = page.argument;
  const controls = changes(found, page, () => controls.update.forEach(update => update()));
  controls.update = [];
  let placed = false;
  const drawn = list.map(flow => {
    const place = el("div", {});
    // A choice redraws the boxes, and the keyboard stays on the one it was on.
    controls.update.push(() => {
      const held = place.contains(document.activeElement) && document.activeElement.dataset.key;
      place.replaceChildren(drawing(found, flow, page));
      if (held) place.querySelector(`[data-key="${held}"]`).focus({ preventScroll: true });
    });
    const here = addressOf(flow.id) === open && flow.diagram.steps.some(item => item.id === step);
    placed = placed || (here && flow.roles.includes(step));
    return card(`Workflow ${say.WORKFLOWS[flow.id]}`, CHOICES[flow.id][1],
      el("p", { class: "soft" }, [`Marca no backlog: ${CHOICES[flow.id][0]}`,
        `teste que falha antes do código: ${flow.red ? "exigido" : "não exige"}`,
        `gates ${flow.gates.map(name => STAGES[name] || name).join(" e ")}`,
        `correções, no máximo: ${flow.corrections}`, `recuperações, no máximo: ${flow.recoveries}`].join(" · ")),
      el("div", { class: "soft" }, flow.escalation ? ["Troca para um agente mais forte:", escalated(flow.escalation)]
        : "Nunca troca para um agente mais forte."),
      place, here && panel(found, page, flow, controls));
  });
  const adjusted = list.filter(flow => flow.adjusted.length).map(({ id }) => say.WORKFLOWS[id]);
  const out = [
    card("Workflows", "Uma pessoa escolhe o workflow de cada tarefa, com uma marca e o motivo na linha do backlog. "
      + "Nenhum agente pode mudar essa escolha. A caixa de uma etapa abre a escolha do agente, que fica em flexus.yaml. "
      + "Um alias muda sozinho quando o runtime é promovido.",
    runtime && !runtime.workflows && notice("warning", `O runtime atual (${runtime.commit}) é anterior a estes `
      + "workflows. Ele roda toda tarefa como Padrão, ou como Leve com [TRIVIAL], e ignora [FLUXO:critical] sem avisar. "
      + "A escolha vale depois da próxima promoção."),
    empty(adjusted.length ? `O projeto ajustou as regras de ${adjusted.join(" e ")} em flexus.yaml. O resto é padrão do `
      + "Flexus." : "As regras são os padrões do Flexus. O projeto pode ajustar cada uma em flexus.yaml, sem passar do "
      + "limite do runtime.")),
    drawn,
    // Choices made before the box was closed stay at hand.
    !placed && el("section", { class: "card" }, controls.nodes),
  ];
  controls.start();
  return out;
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
  opened: parts => parts.length > 1 && `${parts[0]}/${parts[1]}`,
  box(found, address) {
    const [name, step] = address.split("/");
    return `step/${CARDS[name]}/${step}`;
  },
  draw(found, page) {
    openProject(page.project);
    if (found.error) return [card("Configuração ilegível", null, notice("critical", found.error)), history(found)];
    return [...cards(found, page), history(found)];
  },
};
