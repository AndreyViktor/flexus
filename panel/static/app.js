// Navigation, periodic reading and alerts. Each section says which data it reads and draws it.
import { byId, call, el } from "./dom.js";
import { ROLE_NAMES } from "./format.js";
import assistant from "./sections/assistant.js";
import configuration from "./sections/configuration.js";
import costs from "./sections/costs.js";
import experiment from "./sections/experiment.js";
import performance from "./sections/performance.js";
import projects from "./sections/projects.js";
import quality from "./sections/quality.js";
import session from "./sections/session.js";
import status from "./sections/status.js";
import tasks from "./sections/tasks.js";
import workflows from "./sections/workflows.js";

const GROUPS = [["Agora", [status, tasks]], ["Análise", [costs, performance, quality, experiment]],
  ["Agentes", [workflows, configuration]], ["Mais", [projects, assistant]]];
const SECTIONS = [...GROUPS.flatMap(([, own]) => own), session];
const VISIBLE = 10000;
const HIDDEN = 60000;
const PROJECT = "flexus-projeto";
const ALERTS = "flexus-avisos";
const STANDING = ["human", "acceptance"];

const view = byId("view");
const state = {
  overview: null, project: null, status: null, section: status, argument: [], found: null, seen: null, turn: 0,
};

const stored = {
  get(key) {
    try {
      return localStorage.getItem(key);
    } catch {
      return null;
    }
  },
  set(key, value) {
    try {
      localStorage.setItem(key, value);
    } catch {
      // The choice lasts until the page is closed.
    }
  },
};

const urgent = found => found.attention.filter(item => !STANDING.includes(item.kind));
const running = found => found.cycles.find(cycle => cycle.state === "running");

function route() {
  const [id, ...argument] = decodeURIComponent(location.hash.slice(1)).split("/");
  state.section = SECTIONS.find(section => section.id === id) || status;
  state.argument = argument;
}

/** Sections that have something to show in this project. */
function available(item) {
  if (item === experiment) return Boolean(state.status && state.status.experiment);
  return item !== projects || state.overview.projects.length > 1;
}

/** Menu, title and what the tab of the browser says without being opened. */
function frame() {
  const { section, status: known, found, argument } = state;
  const heading = (found && section.heading && section.heading(found, argument)) || section.title;
  const open = known && running(known);
  const pending = known ? urgent(known) : [];
  const alerts = pending.length;
  const critical = pending.some(item => item.level === "critical");
  byId("title").textContent = heading;
  document.title = `${alerts ? "! " : ""}${open ? `● ${open.task} · ` : ""}${heading} · Flexus`;
  byId("nav").replaceChildren(...GROUPS.map(([label, own]) => el("div", { class: "group" },
    el("div", { class: "soft small" }, label),
    own.filter(available).map(item => el("a", {
      href: `#${item.id}`, "aria-current": (item === section || item.id === section.parent) && "page",
    }, item.title, item === status && alerts > 0
      && el("span", { class: `count${critical ? "" : " calm"}`, "aria-label": `${alerts} para ver agora` },
        String(alerts)))))));
}

function draw() {
  const page = { project: state.project, overview: state.overview, argument: state.argument, redraw: draw, choose };
  const held = view.contains(document.activeElement) && document.activeElement.getAttribute("href");
  view.replaceChildren(...state.section.draw(state.found, page).flat().filter(Boolean));
  byId("tip").hidden = true;
  // The keyboard stays on the same link after a new reading.
  const again = held && [...view.querySelectorAll("a")].find(link => link.getAttribute("href") === held);
  if (again) again.focus();
}

function fail(error) {
  byId("error").textContent = `${error.message}${state.found ? " Os valores abaixo são da última leitura." : ""}`;
  byId("error").hidden = false;
  if (!state.found) view.replaceChildren();
}

/** The person is choosing or typing, so a new reading waits. */
function busy() {
  const active = document.activeElement;
  return Boolean(state.section.busy && state.section.busy())
    || (view.contains(active) && active.matches("select, textarea, input"));
}

/** One notification of the browser when something new needs the person, or when the cycle ends. */
function notify(before, now) {
  if (stored.get(ALERTS) !== "sim" || !("Notification" in window) || Notification.permission !== "granted") return;
  const name = item => [item.kind, item.task, item.cycle, item.phase, item.role].filter(Boolean).join("-");
  const known = new Set(urgent(before).map(name));
  const [fresh] = urgent(now).filter(item => !known.has(name(item)));
  const ended = !running(now) && running(before);
  const body = "Veja a seção Status do painel.";
  if (fresh) {
    const who = ROLE_NAMES[fresh.role] ? ` (${ROLE_NAMES[fresh.role]})` : "";
    new Notification(`${fresh.task}${who} precisa de atenção`, { body, tag: name(fresh) });
  } else if (ended) {
    new Notification(`O ciclo de ${ended.task} terminou`, { body, tag: ended.cycle });
  }
}

function address() {
  const path = state.section.path(state.argument);
  return path && !path.startsWith("/") ? `/api/projects/${state.project}/${path}` : path;
}

/** Read the status, which feeds the menu, and the data of the section. Entering a section always draws it. */
async function read(entering) {
  state.turn += 1;
  const { turn } = state;
  const place = `/api/projects/${state.project}/status`;
  try {
    const path = address();
    const known = await call(place);
    const found = path === place ? known : path && await call(path);
    if (turn !== state.turn) return;
    if (state.status) notify(state.status, known);
    state.status = known;
    // The time of the reading alone is not a change. The clocks of the page already count by themselves.
    const seen = JSON.stringify(path === place ? { ...found, at: null } : found);
    const changed = entering || (seen !== state.seen && !busy());
    if (changed) Object.assign(state, { found, seen });
    frame();
    if (changed) draw();
    byId("error").hidden = true;
    byId("read").textContent = `Lido às ${new Date(known.at).toLocaleTimeString("pt-BR")}`;
  } catch (error) {
    if (turn === state.turn) fail(error);
  }
}

function enter() {
  route();
  Object.assign(state, { found: null, seen: null });
  frame();
  view.replaceChildren(el("p", { class: "soft" }, "Lendo os registros…"));
  scrollTo(0, 0);
  return read(true);
}

function choose(id) {
  Object.assign(state, { project: id, status: null });
  byId("project").value = id;
  stored.set(PROJECT, id);
  // A session or a task of another project does not exist in this one.
  const inside = state.section === tasks && state.argument.length > 0;
  if (inside || [projects, session].includes(state.section)) location.hash = "#status";
  else enter();
}

function alerts() {
  const box = byId("alerts");
  if (!("Notification" in window)) return;
  box.parentElement.hidden = false;
  box.checked = stored.get(ALERTS) === "sim" && Notification.permission === "granted";
  box.addEventListener("change", async () => {
    if (box.checked && await Notification.requestPermission() !== "granted") box.checked = false;
    stored.set(ALERTS, box.checked ? "sim" : "não");
  });
}

async function start() {
  try {
    state.overview = await call("/api/overview");
  } catch (error) {
    fail(error);
    setTimeout(start, VISIBLE);
    return;
  }
  const known = state.overview.projects;
  const field = byId("project");
  state.project = (known.find(item => item.id === stored.get(PROJECT)) || known[0]).id;
  field.replaceChildren(...known.map(item => el("option", { value: item.id }, item.name)));
  field.value = state.project;
  field.addEventListener("change", () => choose(field.value));
  byId("projects").hidden = known.length < 2;
  alerts();
  addEventListener("hashchange", enter);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) read(false); });
  await enter();
  const again = () => setTimeout(() => read(false).then(again), document.hidden ? HIDDEN : VISIBLE);
  again();
}

start();
