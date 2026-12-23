// Conversation with a session of Claude Code that only reads the project, with the skill that fits each request.
// The conversation scrolls by itself, above a box that never moves.
import { call, el } from "../dom.js";
import * as say from "../format.js";
import { markdown } from "../markdown.js";
import { card, command, empty, fold, notice, table, wide } from "../parts.js";

const READING = { Read: "lendo arquivos", Grep: "buscando no projeto", Glob: "procurando arquivos" };
const EXAMPLE = "Exemplos: por que a T046 custou mais que as outras? Especifique uma tarefa para exportar o relatório.";
const EVERY = 700;
// Distance to the end of the conversation, in pixels, that still counts as reading its end.
const NEAR = 48;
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

/** The messages in a pane of its own, which follows the answer only while the person is at its end. */
function conversation(skills) {
  const list = el("div", { class: "messages", "aria-live": "polite" });
  const help = catalog(skills);
  const pane = el("div", { class: "talk", tabindex: "0", role: "region", "aria-label": "Conversa" }, list, help);
  const jump = el("button", { class: "button jump", type: "button", hidden: true }, "Ir para o fim");
  // Text of each message on the page. Only the ones that changed are drawn again, so a selection survives the answer.
  let drawn = [];
  let following = true;
  const follows = () => {
    // Before the first message, the pane has the list of skills, which is read from its start.
    if (following && talk.messages.length) pane.scrollTop = pane.scrollHeight;
    jump.hidden = following || !talk.messages.length;
  };
  const end = () => {
    following = true;
    follows();
  };
  const show = () => {
    const { messages } = talk;
    if (messages.length < drawn.length) {
      drawn = [];
      list.replaceChildren();
    }
    messages.forEach((item, index) => {
      const text = JSON.stringify(item);
      if (drawn[index] === text) return;
      const node = message(item, skills);
      if (index < list.children.length) list.children[index].replaceWith(node);
      else list.append(node);
      drawn[index] = text;
    });
    help.hidden = messages.length > 0;
    follows();
  };
  pane.addEventListener("scroll", () => {
    following = pane.scrollHeight - pane.scrollTop - pane.clientHeight < NEAR;
    jump.hidden = following || !talk.messages.length;
  });
  jump.addEventListener("click", end);
  // The pane gets shorter when the box grows with the text.
  new ResizeObserver(follows).observe(pane);
  return { node: el("div", { class: "conversation" }, pane, jump), show, end };
}

const select = (label, items) => el("select", { "aria-label": label },
  items.map(([value, text]) => el("option", { value }, text)));
const button = (label, listener) => el("button", { class: "button", type: "button", on: { click: listener } }, label);

function composer(page, sent) {
  const { skills, models, maximum, budget } = page.overview.chat;
  const area = el("textarea", { maxlength: maximum, rows: 2, "aria-label": "Mensagem", placeholder: EXAMPLE });
  const skill = select("Skill", [["", "Escolher pelo texto"], ...skills.map(item => [item.id, item.title])]);
  const model = select("Modelo", models.map(({ id, price }) => [id, `${id} · US$ ${say.rate(price.output)} de saída`]));
  const effort = select("Esforço", []);
  const data = el("input", { type: "checkbox", checked: fixed.data !== false });
  const why = el("p", { class: "soft small why" });
  const problem = el("div", { role: "alert" });
  const send = el("button", { class: "button primary", type: "submit", title: "⌘ Enter ou Ctrl Enter" }, "Enviar");
  const fail = error => problem.replaceChildren(notice("critical", error.message));
  const stop = button("Parar", () => call("/api/chat/stop", { project: page.project }).catch(fail));
  const restart = button("Nova conversa", () => {
    talk = fresh();
    keep();
    area.focus();
  });
  /** The box follows the text up to the limit of the style sheet, and then scrolls inside. */
  const grow = () => {
    area.style.setProperty("height", "auto");
    area.style.setProperty("height", `${area.scrollHeight + 2}px`);
  };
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
    why.textContent = `${item.title}${words || ""}. ${item.hint}.${usual || ""} Cada mensagem abre uma sessão que só `
      + `lê o projeto e usa a sua cota, até US$ ${say.rate(budget)}.`;
    send.disabled = !area.value.trim();
    send.hidden = Boolean(talk.pending);
    stop.hidden = !talk.pending;
    restart.disabled = !talk.messages.length || Boolean(talk.pending);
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
      grow();
      follow(own);
      keep();
      sent();
      area.focus();
    } catch (error) {
      fail(error);
      show();
    }
  };

  area.value = draft;
  area.addEventListener("input", () => {
    draft = area.value;
    grow();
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
  const form = el("form", { class: "card composer" }, problem, area,
    el("div", { class: "row" }, el("label", {}, "Skill ", skill), el("label", {}, "Modelo ", model),
      el("label", {}, "Esforço ", effort), el("label", {}, data, " Enviar dados do painel")),
    el("div", { class: "row last" }, why, el("div", { class: "row" }, restart, stop, send)));
  form.addEventListener("submit", event => {
    event.preventDefault();
    submit();
  });
  suggest().catch(fail);
  return { form, show, grow };
}

const catalog = skills => card("O que cada skill faz", null, table(["Skill", wide("Para quê"), "Agente recomendado"],
  skills.map(item => [item.title, item.hint, `${item.model} · ${item.effort}`])));

export default {
  id: "assistente",
  title: "Assistente",
  fill: true,
  path: () => null,
  draw(_, page) {
    const { enabled, skills } = page.overview.chat;
    if (project !== page.project) {
      project = page.project;
      talk = restore();
      if (talk.pending) follow(talk);
    }
    if (!enabled) {
      return [el("div", { class: "talk" }, card("O assistente está desligado",
        "Cada mensagem usa a sua cota do Claude Code, então ele só funciona quando você pede. Inicie o painel com:",
        command("python -m panel --project-dir . --enable-chat")), catalog(skills))];
    }
    const { node, show, end } = conversation(skills);
    const { form, show: settle, grow } = composer(page, end);
    refresh = () => {
      show();
      settle();
    };
    refresh();
    // Sizes only exist after the section enters the page.
    requestAnimationFrame(() => {
      grow();
      end();
    });
    return [node, form];
  },
};
