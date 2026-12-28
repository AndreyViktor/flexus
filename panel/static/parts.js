// Pieces that more than one section uses.
import { clock, el } from "./dom.js";
import { swatch } from "./charts.js";
import * as say from "./format.js";

// Icon, label and color of each state. The icon and the label carry the meaning without the color.
const STATES = {
  running: ["●", "Rodando", "good"], finished: ["✓", "Concluído", "good"], stopped: ["✕", "Parou", "critical"],
  lost: ["✕", "Runner encerrado", "critical"], unknown: ["?", "Não verificado", "warning"],
  interrupted: ["✕", "Interrompido", "warning"], paused: ["◌", "Pausado", "warning"],
  cancelled: ["✕", "Cancelado", "warning"], planned: ["○", "A fazer", "soft"],
  done: ["✓", "Concluída", "good"], DONE: ["✓", "Concluída", "good"], TODO: ["○", "A fazer", "soft"],
  IN_PROGRESS: ["●", "Em andamento", "single"],
  BLOCKED: ["✕", "Bloqueada", "critical"], DEFERRED: ["◌", "Adiada", "soft"],
  person: ["‖", "Espera uma pessoa", "warning"],
};
const HELD = ["◌", "Parou", "warning"];
const LEVELS = { critical: "✕", warning: "!", good: "✓" };

export const card = (title, note, ...children) => el("section", { class: "card" },
  title && el("h2", {}, title), note && el("p", { class: "soft note" }, note), children);

export const empty = text => el("p", { class: "soft" }, text);

/** Values side by side. Items: [label, value, complement]. */
export const stats = (...items) => el("dl", { class: "stats" }, items.filter(Boolean).map(([label, value, more]) =>
  el("div", {}, el("dt", { class: "soft" }, label), el("dd", { class: "num" }, value),
    more && el("dd", { class: "soft more" }, more))));

export const number = label => ({ label, kind: "n" });
export const wide = label => ({ label, kind: "wide" });
export const run = label => ({ label, kind: "run" });

/** Table with columns given as text, number(label) or wide(label). */
export function table(head, rows) {
  const columns = head.map(item => (typeof item === "string" ? { label: item } : item));
  return el("div", { class: "scroll" }, el("table", {},
    el("thead", {}, el("tr", {}, columns.map(({ label, kind }) => el("th", { class: kind, scope: "col" }, label)))),
    el("tbody", {}, rows.map(row => el("tr", {}, row.map((cell, index) =>
      el("td", { class: columns[index].kind }, cell)))))));
}

const opened = new Map();

/** Content that opens on demand. The key keeps it open when the page draws again. */
export function fold(key, summary, children, open = false) {
  const node = el("details", { open: opened.has(key) ? opened.get(key) : open }, el("summary", {}, summary), children);
  node.addEventListener("toggle", () => opened.set(key, node.open));
  return node;
}

export const asTable = (key, ...content) => fold(`tabela-${key}`, "Ver em tabela", table(...content));

export function badge(state, why) {
  const known = state === "stopped" && say.HARMLESS.includes(why) ? HELD : STATES[state];
  const [icon, label, color] = known || ["◌", state || "Sem registro", "soft"];
  return el("span", { class: "badge" }, el("span", { css: { color: `var(--${color})` }, "aria-hidden": "true" }, icon),
    ` ${label}`, why && el("span", { class: "soft" }, ` · ${say.cause(why)}`));
}

export const mark = level => el("span", { class: "mark", css: { color: `var(--${level})` }, "aria-hidden": "true" },
  LEVELS[level]);

export const notice = (level, ...text) => el("div", { class: "notice" }, mark(level), el("div", {}, text));

export const role = name => el("span", { class: "role" }, swatch(name), say.ROLE_NAMES[name] || name);

export const agent = ({ model, effort }) => `${model || "modelo não informado"} · ${say.effortName(effort)}`;

/** The workflow of a task, said only when it is not the usual one. */
export const workflow = (name, always = false) => (name && (always || name !== "standard")
  ? el("span", { class: "tag" }, `workflow ${say.WORKFLOWS[name] || name}`) : null);

/** A runtime older than the workflows says nothing when it ignores the mark of a task. */
export const ignored = () => notice("warning", "O runtime atual é anterior aos workflows e ignora a marca desta "
  + "tarefa: ela rodaria como Padrão. Promova um runtime novo antes de iniciar.");

export const taskLink = (id, title) => (id
  ? el("a", { href: `#tarefas/${id}` }, id, title && el("span", { class: "plain" }, ` ${title}`)) : say.NONE);

/** What identifies a session in the addresses. The oldest records have no number, and no detail. */
export const sessionKey = ({ cycle, task, number: order }) => (order == null ? null : `${cycle}/${task}/${order}`);

/** Link that opens something under it, and closes it when it is already open. */
export const toggle = (key, chosen, address, closed, kind, ...children) => el("a", {
  class: kind, href: key === chosen ? closed : address, "aria-expanded": String(key === chosen), "data-key": key,
}, ...children);

/** Text to run in the terminal or to paste elsewhere, with a button that copies it. */
export function command(text) {
  const button = el("button", { class: "button", type: "button" }, "Copiar");
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(text);
      button.textContent = "Copiado";
    } catch {
      button.textContent = "Selecione o texto";
    }
    setTimeout(() => { button.textContent = "Copiar"; }, 2000);
  });
  return el("div", { class: "command" }, el("pre", {}, text), button);
}

/** Text with the time since a moment, which goes on counting. */
export const since = (stamp, text) => clock(el("span", { class: "num" }), node => {
  node.textContent = text(say.duration(say.elapsed(stamp)));
});

const agentText = step => step.agent && step.agent.model && `${step.agent.model} · ${say.effortName(step.agent.effort)}`;
const measured = (step, key, show) => (step[key] == null ? say.UNMEASURED : show(step[key]));

/** The second line of a box: the cost of a role or the gates that passed, and how many passes it had. */
function figures(step) {
  if (!step.passes) return null;
  // The box of a task has its sessions as passes, which are not repetitions.
  if (step.kind === "task") return measured(step, "cost", say.usd);
  const last = step.runs[step.runs.length - 1];
  const value = step.kind === "role" ? measured(step, "cost", say.usd) : last.of > 0 && `${last.passed} de ${last.of}`;
  return [value, step.passes > 1 && `${step.passes}×`].filter(Boolean).join(" · ");
}

/** What a step is and what it took or, before it starts, what it usually takes. */
export function summary(step, ...more) {
  const task = step.kind === "task";
  const role = step.kind === "role" || task;
  const { usual } = step;
  const sample = usual && `mediana de ${usual.of}`;
  const agent = step.kind === "role" && step.agent && step.agent.model
    && ["Agente", step.agent.model, say.effortName(step.agent.effort)];
  // A resumption, a stop and a task that did not start have nothing to measure or to expect.
  const bare = ["resumed", "stop"].includes(step.kind) || step.state === "ahead" || (task && !step.passes);
  const partial = key => step.missing[key] > 0 && `${say.sessionsOf(step.missing[key])} sem medida`;
  const items = bare ? [] : step.passes ? [
    ["Duração", step.seconds == null ? say.UNMEASURED : say.duration(step.seconds),
      (task && partial("seconds")) || (!task && step.passes > 1 && `em ${step.passes} passagens`)],
    role && ["Custo", measured(step, "cost", say.usd),
      (task && partial("cost")) || (step.share != null && `${say.percent(step.share)} da tarefa`)],
    agent,
    role && ["Pico de contexto", measured(step, "max_context_tokens", say.count), "tokens"],
    task && ["Sessões", String(step.passes)],
  ] : [
    ["Costuma levar", usual && usual.seconds != null ? say.duration(usual.seconds) : "sem amostra", sample],
    role && ["Costuma custar", usual && usual.cost != null ? say.usd(usual.cost) : "sem amostra", sample],
    agent,
  ];
  return [el("p", {}, el("strong", {}, say.STEP_NAMES[step.id] || step.id),
    el("span", { class: "soft" }, ` · ${say.STEP_STATES[step.state]}`)),
    el("p", { class: "soft" }, task ? step.title : say.DOES[step.id]), items.length > 0 && stats(...items), more];
}

/**
 * The steps of a task or of a workflow as boxes, with the way back to the developer under them and the summary of the
 * box under the pointer or the keyboard. Flow identifies the diagram between readings. Link gives the address of a box,
 * whether it is open and the address that closes it. Note adds lines to the summary of a step.
 */
export function diagram(data, { flow, label, link, note = () => null, changed = () => false }) {
  const about = el("div", { class: "about", "aria-live": "polite" });
  const places = data.steps.map(step => ({ step, ...link(step) }));
  const fixed = places.find(place => place.open) || places.find(({ step }) => step.id === data.at);
  const show = step => about.replaceChildren(...(step ? [summary(step, note(step))].flat(Infinity).filter(Boolean)
    : [el("p", { class: "soft" }, "Passe o mouse sobre uma etapa para ver o resumo. Clique para abrir os detalhes.")]));
  const back = () => show(fixed && fixed.step);
  const boxes = places.map(({ step, key, address, closed, open }) => {
    const now = step.state === "now" && data.since;
    const state = now ? `● há ${say.duration(say.elapsed(data.since))}`
      : step.state === "done" && step.seconds != null ? `✓ ${say.duration(step.seconds)}`
        : say.STEP_STATES[step.state];
    const agent = step.kind === "role" && agentText(step);
    const name = say.STEP_NAMES[step.id] || step.id;
    const spoken = [name, say.STEP_STATES[step.state], step.seconds != null && say.duration(step.seconds),
      step.cost != null && say.usd(step.cost), agent,
      step.passes > 1 && step.kind !== "task" && `${step.passes} passagens`];
    const box = el("a", {
      class: ["box", step.state, step.passes > 1 && step.kind !== "task" && "again", changed(step) && "changed"].filter(Boolean).join(" "),
      href: open ? closed : address, "aria-expanded": String(open), "data-key": key,
      "aria-label": spoken.filter(Boolean).join(", "),
      on: { pointerenter: () => show(step), pointerleave: back, focus: () => show(step), blur: back },
    },
    el("strong", {}, step.kind === "role" ? role(step.id) : name),
    now ? clock(el("span", { class: "state num" }), node => {
      node.textContent = `● há ${say.duration(say.elapsed(data.since))}`;
    }) : el("span", { class: "state num" }, state),
    el("span", { class: "num" }, figures(step)),
    el("span", { class: "soft" }, agent));
    return el("li", {}, box);
  });
  back();
  const steps = { "--steps": String(data.steps.length) };
  const developer = data.steps.findIndex(step => step.id === "developer");
  const review = data.steps.reduce((found, step, index) => (step.id.endsWith("reviewer") ? index : found), -1);
  const { corrections, recoveries } = data;
  const returns = developer >= 0 && review > developer && el("div", {
    class: `loop${corrections.used ? " used" : ""}`, css: steps,
  }, el("span", { css: { "grid-column": `${developer + 1} / ${review + 2}` } },
    `↩ Retorno ao Developer · correções: ${corrections.used} de ${corrections.limit ?? say.NONE}`,
    recoveries.used > 0 && ` · recuperações: ${recoveries.used} de ${recoveries.limit ?? say.NONE}`));
  return el("div", { class: "flow" },
    el("div", { class: "lane", "data-flow": flow }, el("ol", { class: "boxes", "aria-label": label, css: steps }, boxes)),
    returns, about);
}

function waitName({ kind, reason, holders }) {
  if (kind === "gates") return "Esperando a vez dos gates";
  if (kind === "files") return `Esperando ${holders.join(", ")} por arquivos em comum`;
  if (reason === "turn") return "Esperando a vez da integração";
  return `Integração esperando o ${reason === "lock" ? "lock" : "ciclo"} do checkout principal`;
}

/** What the cycle does now, in words. */
export function phaseText({ kind, role: name, since: start, wait }) {
  const who = say.ROLE_NAMES[name] || "";
  if (kind === "waiting") return since(start, time => `${waitName(wait)} há ${time}`);
  if (kind === "session") return since(start, time => `${who} trabalha há ${time}`);
  if (kind === "checks") return since(start, time => `Verificações depois do ${who} há ${time}`);
  return since(start, time => `Abrindo a próxima sessão há ${time}`);
}

/** Time of the current step against the ones already recorded. */
export function pace({ since: start, usual }) {
  if (!usual) return empty("Ainda não há histórico para comparar o tempo desta etapa.");
  const share = value => `${Math.min(100, 100 * value / usual.longest)}%`;
  return el("div", { class: "pace" },
    el("div", { class: "meter", "aria-hidden": "true" },
      clock(el("i", {}), node => {
        node.style.setProperty("width", share(say.elapsed(start)));
        node.classList.toggle("over", say.elapsed(start) > usual.longest);
      }),
      el("b", { css: { left: share(usual.median) } })),
    el("span", { class: "soft" }, `Costuma levar ${say.duration(usual.median)}. A mais longa de ${usual.of} levou `
      + `${say.duration(usual.longest)}.`));
}
