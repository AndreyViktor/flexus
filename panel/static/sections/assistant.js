// Conversation with a session of Claude Code that only reads the project, with the skill that fits each request.
import { call, el } from "../dom.js";
import * as say from "../format.js";
import { markdown } from "../markdown.js";
import { card, command, empty, fold, notice, table, wide } from "../parts.js";

const READING = { Read: "lendo arquivos", Grep: "buscando no projeto", Glob: "procurando arquivos" };
const EXAMPLE = "Exemplos: por que a T046 custou mais que as outras? Especifique uma tarefa para exportar o relatório.";
const EVERY = 700;
const FALLBACK = { skill: "explain", words: [] };
let project = null;
let talk = null;
let draft = "";
// What the person fixed. Without it, the skill follows the text, and the model and the effort follow the skill.
let fixed = {};
let refresh = () => {};

const place = () => `flexus-conversa-${project}`;
const fresh = () => ({ messages: [], session: null, pending: null });

function restore() {
  try {
    return JSON.parse(sessionStorage.getItem(place())) || fresh();
  } catch {
    return fresh();
  }
}

function keep() {
  try {
    sessionStorage.setItem(place(), JSON.stringify(talk));
  } catch {
    // Without storage, the conversation lasts until the page is closed.
  }
  refresh();
}

/** Follow the open answer until it ends, also after a visit to another section. */
async function follow(own) {
  const answer = own.messages[own.messages.length - 1];
  while (own.pending) {
    try {
      const { text, state, cost, session, error, tool } = await call(`/api/chat/${own.pending}`);
      Object.assign(answer, { text, state, cost, error, tool });
      if (state !== "running") {
        own.pending = null;
        own.session = session || own.session;
      }
    } catch (error) {
      Object.assign(answer, { state: "failed", error: error.message });
      own.pending = null;
    }
    if (own === talk) keep();
    if (own.pending) await new Promise(resolve => { setTimeout(resolve, EVERY); });
  }
}

const pretty = data => JSON.stringify(JSON.parse(data), null, 2);

function message(item, skills) {
  if (item.mine) {
    return el("div", { class: "message mine" }, el("div", { class: "text" }, item.text),
      item.data && fold(`dados-${item.at}`, "Dados do painel enviados junto", el("pre", {}, pretty(item.data))));
  }
  const skill = skills.find(other => other.id === item.skill);
  const about = [skill && skill.title, item.model, item.effort, item.cost != null && say.usd(item.cost)];
  const doing = READING[item.tool] || (item.text ? "escrevendo" : "pensando");
  return el("div", { class: "message" },
    el("div", { class: "soft" }, about.filter(Boolean).join(" · ")),
    markdown(item.text || ""),
    item.state === "running" && empty(`${doing}…`),
    item.state === "stopped" && empty("Interrompida por você."),
    item.error && notice("critical", item.error));
}

const select = (label, items) => el("select", { "aria-label": label },
  items.map(([value, text]) => el("option", { value }, text)));
const button = (label, listener) => el("button", { class: "button", type: "button", on: { click: listener } }, label);

function composer(page) {
  const { skills, models, maximum, budget } = page.overview.chat;
  const area = el("textarea", { maxlength: maximum, "aria-label": "Mensagem", placeholder: EXAMPLE });
  const skill = select("Skill", [["", "Escolher pelo texto"], ...skills.map(item => [item.id, item.title])]);
  const model = select("Modelo", models.map(({ id, price }) => [id, `${id} · US$ ${say.rate(price.output)} de saída`]));
  const effort = select("Esforço", []);
  const data = el("input", { type: "checkbox", checked: fixed.data !== false });
  const why = el("p", { class: "soft" });
  const problem = el("div", { role: "alert" });
  const send = el("button", { class: "button primary", type: "submit" }, "Enviar");
  const fail = error => problem.replaceChildren(notice("critical", error.message));
  const stop = button("Parar", () => call("/api/chat/stop", { project: page.project }).catch(fail));
  const restart = button("Nova conversa", () => {
    talk = fresh();
    keep();
  });
  let suggested = FALLBACK;
  let typing = null;

  const current = () => skills.find(item => item.id === (fixed.skill || suggested.skill));
  const show = () => {
    const item = current();
    skill.value = fixed.skill || "";
    model.value = fixed.model || item.model;
    const { efforts } = models.find(({ id }) => id === model.value);
    const wanted = fixed.effort || item.effort;
    effort.replaceChildren(...efforts.map(name => el("option", { value: name }, name)));
    effort.value = efforts.includes(wanted) ? wanted : "high";
    const words = !fixed.skill && suggested.words.length > 0 && `, por causa de ${suggested.words.join(", ")}`;
    const usual = (fixed.model || fixed.effort) && ` O recomendado é ${item.model} com esforço ${item.effort}.`;
    why.textContent = `${item.title}${words || ""}. ${item.hint}.${usual || ""}`;
    send.disabled = Boolean(talk.pending) || !area.value.trim();
    stop.hidden = !talk.pending;
    restart.hidden = !talk.messages.length || Boolean(talk.pending);
  };
  const suggest = async () => {
    const text = area.value;
    const found = text.trim() ? await call("/api/skill", { text }) : FALLBACK;
    if (text === area.value) suggested = found;
    show();
  };
  const submit = async () => {
    const text = area.value.trim();
    if (!text || talk.pending || send.disabled) return;
    send.disabled = true;
    clearTimeout(typing);
    problem.replaceChildren();
    const own = talk;
    try {
      await suggest();
      send.disabled = true;
      const request = {
        project: page.project, text, session: own.session, skill: current().id, model: model.value,
        effort: effort.value,
      };
      const extra = data.checked ? (await call("/api/context", request)).data || null : null;
      const { id } = await call("/api/chat", { ...request, data: extra });
      own.messages.push({ mine: true, text, data: extra, at: id }, { ...request, text: "", state: "running" });
      own.pending = id;
      area.value = "";
      draft = "";
      follow(own);
      keep();
    } catch (error) {
      fail(error);
      show();
    }
  };

  area.value = draft;
  area.addEventListener("input", () => {
    draft = area.value;
    show();
    clearTimeout(typing);
    typing = setTimeout(() => suggest().catch(fail), 250);
  });
  area.addEventListener("keydown", event => {
    if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) submit();
  });
  // Another skill brings its own agent again.
  skill.addEventListener("change", () => {
    fixed = { data: fixed.data, skill: skill.value || null };
    show();
  });
  for (const [name, field] of Object.entries({ model, effort })) {
    field.addEventListener("change", () => {
      fixed[name] = field.value;
      show();
    });
  }
  data.addEventListener("change", () => { fixed.data = data.checked; });
  const form = el("form", { class: "composer" }, area, why,
    el("div", { class: "row" }, el("label", {}, "Skill ", skill), el("label", {}, "Modelo ", model),
      el("label", {}, "Esforço ", effort), el("label", {}, data, " Enviar dados do painel")),
    el("div", { class: "row" }, send, stop, restart, el("span", { class: "soft" },
      `Cada mensagem abre uma sessão que só lê o projeto e usa a sua cota, até US$ ${say.rate(budget)}.`)), problem);
  form.addEventListener("submit", event => {
    event.preventDefault();
    submit();
  });
  suggest().catch(fail);
  return { form, show };
}

const catalog = skills => card("O que cada skill faz", null, table(["Skill", wide("Para quê"), "Agente recomendado"],
  skills.map(item => [item.title, item.hint, `${item.model} · ${item.effort}`])));

export default {
  id: "assistente",
  title: "Assistente",
  path: () => null,
  draw(_, page) {
    const { enabled, skills } = page.overview.chat;
    if (project !== page.project) {
      project = page.project;
      talk = restore();
      if (talk.pending) follow(talk);
    }
    if (!enabled) {
      return [card("O assistente está desligado",
        "Cada mensagem usa a sua cota do Claude Code, então ele só funciona quando você pede. Inicie o painel com:",
        command("python -m panel --project-dir . --enable-chat")), catalog(skills)];
    }
    const messages = el("div", { class: "talk", "aria-live": "polite" });
    const help = catalog(skills);
    const { form, show } = composer(page);
    refresh = () => {
      messages.replaceChildren(...talk.messages.map(item => message(item, skills)));
      help.hidden = talk.messages.length > 0;
      show();
    };
    refresh();
    return [messages, el("section", { class: "card" }, form), help];
  },
};
