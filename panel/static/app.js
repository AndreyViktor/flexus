// Navigation, periodic reading and alerts. Each section says which data it reads and draws it.
import { byId, call, el, redraw } from "./dom.js";
import { ROLE_NAMES } from "./format.js";
import assistant from "./sections/assistant.js";
import configuration from "./sections/configuration.js";
import cycles from "./sections/cycles.js";
import progress from "./sections/progress.js";
import projects from "./sections/projects.js";
import runtime from "./sections/runtime.js";
import statistics, { resolve } from "./sections/statistics.js";
import status from "./sections/status.js";
import tasks from "./sections/tasks.js";
import workflows from "./sections/workflows.js";

// What belongs to the project that is open, and what Flexus decides for all of them.
const MENUS = {
  "of-project": [[status, cycles, tasks, assistant], [statistics], [progress, workflows, configuration]],
  "of-flexus": [[runtime, projects]],
};
const SECTIONS = Object.values(MENUS).flat(2);
const SHARED = MENUS["of-flexus"].flat();
const VISIBLE = 10000;
const HIDDEN = 60000;
const PROJECT = "flexus-projeto";
const ALERTS = "flexus-avisos";
const TAB = "flexus-aba";
const STANDING = ["human", "acceptance"];

const view = byId("view");
const state = {
  overview: null, project: null, status: null, section: status, argument: [], path: null, found: null, seen: null,
  chosen: null, opened: null, detail: null, menu: null, turn: 0,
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
const running = found => found.cycles.filter(cycle => cycle.state === "running");

/** The address says the section, what it shows and the detail that is open in it. */
function route() {
  const hash = decodeURIComponent(location.hash);
  const address = resolve(hash, stored.get(TAB));
  // An old address takes the current form in the bar, without one more step in the history of the browser.
  if (address !== hash) history.replaceState(null, "", address);
  const [id, ...argument] = address.slice(1).split("/");
  const section = SECTIONS.find(item => item.id === id) || status;
  if (section === statistics) stored.set(TAB, argument[0]);
  const path = section.path(argument);
  Object.assign(state, {
    section, argument, chosen: (section.chosen && section.chosen(argument)) || null,
    // A detail that the data of the section already has needs no other reading.
    opened: (section.opened && section.opened(argument)) || null,
    path: path && !path.startsWith("/") ? `/api/projects/${state.project}/${path}` : path,
  });
}

/** Sections that have something to show in this project. */
function available(item) {
  return item !== projects || state.overview.projects.length > 1;
}

/** In a narrow window a menu scrolls sideways, and what is open in it stays in sight. */
function reveal(menu) {
  const here = menu.querySelector("[aria-current]");
  if (here) menu.scrollLeft = here.offsetLeft - menu.offsetLeft - (menu.clientWidth - here.offsetWidth) / 2;
}

/** The menu inside a section. Its links stay the same nodes, so that the keyboard does not lose its place. */
function submenu() {
  const { section, argument } = state;
  const menu = byId("tabs");
  menu.hidden = !section.tabs;
  if (!section.tabs) {
    delete menu.dataset.open;
    return;
  }
  if (!menu.querySelector("a")) {
    menu.replaceChildren(...section.tabs.map(({ id, title }) => el("a", { href: `#${section.id}/${id}` }, title)));
  }
  const open = `#${section.id}/${argument[0]}`;
  if (menu.dataset.open === open) return;
  menu.dataset.open = open;
  for (const link of menu.querySelectorAll("a")) {
    if (link.getAttribute("href") === open) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  reveal(menu);
}

/** Menu, title and what the tab of the browser says without being opened. */
function frame() {
  const { section, status: known, found, argument } = state;
  const heading = (found && section.heading && section.heading(found, argument)) || section.title;
  const open = known ? running(known).map(cycle => cycle.task) : [];
  const pending = known ? urgent(known) : [];
  const alerts = pending.length;
  const critical = pending.some(item => item.level === "critical");
  const project = state.overview.projects.find(item => item.id === state.project);
  byId("owner").textContent = SHARED.includes(section) ? "Flexus · vale para todos os projetos"
    : `Projeto ${project.name}`;
  byId("title").textContent = heading;
  document.title = `${alerts ? "! " : ""}${open.length ? `● ${open.join(", ")} · ` : ""}${heading} · Flexus`;
  document.body.classList.toggle("fill", Boolean(section.fill));
  submenu();
  // The menu is only rebuilt when it changes, so that the keyboard does not lose its place at each reading.
  const menu = JSON.stringify([section.id, SECTIONS.filter(available).map(item => item.id), alerts, critical]);
  if (menu === state.menu) return;
  state.menu = menu;
  for (const [id, groups] of Object.entries(MENUS)) {
    const menuOf = byId(id);
    menuOf.replaceChildren(...groups.map(own => el("div", { class: "group" }, own.filter(available).map(item =>
      el("a", { href: `#${item.id}`, "aria-current": item === section && "page" }, item.title,
        item === status && alerts > 0
          && el("span", { class: `count${critical ? "" : " calm"}`, "aria-label": `${alerts} para ver agora` },
            String(alerts)))))));
    reveal(menuOf);
  }
}

const nameOf = link => link.dataset.key || link.getAttribute("href");
// A link or a control with a name of its own, which takes the focus back after the page is drawn again.
const linkOf = name => name && [...view.querySelectorAll("a, [data-key]")].find(link => nameOf(link) === name);

function draw() {
  const { project, overview, argument, chosen, opened, detail } = state;
  const page = { project, overview, argument, chosen, opened, detail, redraw: draw, reread: enter, choose };
  const held = view.contains(document.activeElement) && nameOf(document.activeElement);
  // A diagram wider than the window and a long list of gates stay where the person left them.
  redraw(view, state.section.draw(state.found, page).flat().filter(Boolean));
  byId("tip").hidden = true;
  // The keyboard stays on the same link or control after a new reading, and the page stays where the person is reading.
  const again = linkOf(held);
  if (again) again.focus({ preventScroll: true });
}

/** After a detail opens or closes, its step and the start of what it opened stay in sight. */
function settle(address) {
  // The section says which box an address belongs to. Without one, the link with that name takes the focus.
  const { section, found } = state;
  const step = linkOf((found && section.box && section.box(found, address)) || address);
  if (!step) return;
  step.focus({ preventScroll: true });
  for (const node of [step, view.querySelector(".detail .head")]) if (node) node.scrollIntoView({ block: "nearest" });
}

function fail(error) {
  byId("error").textContent = `${error.message}${state.found ? " Os valores abaixo são da última leitura." : ""}`;
  byId("error").hidden = false;
  if (!state.found) view.replaceChildren();
}

/** The person is choosing or typing, so a new reading waits. */
function busy() {
  const active = document.activeElement;
  return view.contains(active) && active.matches("select, textarea, input");
}

/** One notification of the browser when something new needs the person, or when the cycle ends. */
function notify(before, now) {
  if (stored.get(ALERTS) !== "sim" || !("Notification" in window) || Notification.permission !== "granted") return;
  const name = item => [item.kind, item.task, item.cycle, item.phase, item.role].filter(Boolean).join("-");
  const known = new Set(urgent(before).map(name));
  const [fresh] = urgent(now).filter(item => !known.has(name(item)));
  const still = new Set(running(now).map(cycle => cycle.cycle));
  const ended = running(before).filter(cycle => !still.has(cycle.cycle));
  const body = "Veja a seção Status do painel.";
  if (fresh) {
    const who = ROLE_NAMES[fresh.role] ? ` (${ROLE_NAMES[fresh.role]})` : "";
    new Notification(`${fresh.task}${who} precisa de atenção`, { body, tag: name(fresh) });
  } else {
    for (const cycle of ended) new Notification(`O ciclo de ${cycle.task} terminou`, { body, tag: cycle.cycle });
  }
}

/** Put the list of projects in the menu and tell whether another project has to be opened. */
function list(overview) {
  const known = overview.projects;
  const field = byId("project");
  const open = state.project;
  state.overview = overview;
  if (!known.some(item => item.id === open)) {
    const next = known.find(item => item.id === stored.get(PROJECT)) || known[0];
    state.project = next ? next.id : null;
  }
  // The options are only rebuilt when they change, so that an open field stays open.
  const options = JSON.stringify(known.map(item => [item.id, item.name]));
  if (options !== field.dataset.options) {
    field.dataset.options = options;
    field.replaceChildren(...known.map(item => el("option", { value: item.id }, item.name)));
  }
  field.value = state.project || "";
  field.hidden = known.length < 2;
  byId("alone").textContent = known.length ? known[0].name : "Nenhum";
  byId("alone").hidden = known.length > 1;
  return open !== state.project;
}

/** There is nothing to read until the machine has a project. */
function nothing() {
  Object.assign(state, { status: null, found: null, detail: null, seen: null, menu: null });
  for (const id of Object.keys(MENUS)) byId(id).replaceChildren();
  byId("tabs").hidden = true;
  byId("owner").textContent = "";
  byId("title").textContent = "Nenhum projeto";
  document.title = "Flexus";
  byId("error").hidden = true;
  view.replaceChildren(el("p", { class: "soft" },
    "Rode flexus run ou flexus panel dentro de um projeto, e ele aparece aqui."));
}

/** Read the status, which feeds the menu, and the data of the section. Entering a section always draws it. */
async function read(entering) {
  state.turn += 1;
  const { turn } = state;
  let overview;
  try {
    overview = await call("/api/overview");
  } catch (error) {
    if (turn === state.turn) fail(error);
    return;
  }
  if (turn !== state.turn) return;
  // A panel of another version took this address. The page and its token come from it.
  if (overview.version !== state.overview.version) return location.reload();
  if (list(overview)) return move();
  if (!state.project) return nothing();
  const { path, chosen, project } = state;
  const place = `/api/projects/${project}/status`;
  // A detail that cannot be read says why in its own place, and the page goes on.
  const inside = chosen
    && call(`/api/projects/${project}/sessions/${chosen}`).catch(({ message }) => ({ error: message }));
  try {
    const reading = call(place);
    const [known, found, detail] = await Promise.all([reading, path === place ? reading : path && call(path), inside]);
    if (turn !== state.turn) return;
    if (state.status) notify(state.status, known);
    state.status = known;
    // The time of the reading alone is not a change. The clocks of the page already count by themselves.
    const seen = JSON.stringify([path === place ? { ...found, at: null } : found, detail]);
    const changed = entering || (seen !== state.seen && !busy());
    if (changed) Object.assign(state, { found, detail, seen });
    frame();
    if (changed) draw();
    byId("error").hidden = true;
    byId("read").textContent = `Lido às ${new Date(known.at).toLocaleTimeString("pt-BR")}`;
  } catch (error) {
    if (turn === state.turn) fail(error);
  }
}

async function enter() {
  if (!state.project) return nothing();
  const { path, chosen, opened, section, argument } = state;
  route();
  if (state.found && state.path === path && state.chosen === chosen) {
    // Another view of the same data does not wait for the reading.
    frame();
    draw();
    if (state.opened !== opened) settle(state.opened || opened);
    await read(false);
    return;
  }
  if (state.found && state.path === path) {
    // The same page with another detail does not start again.
    await read(true);
    settle(state.chosen || state.opened || chosen || opened);
    return;
  }
  // The section says when another address is the same view with other data. The page stays while it is read.
  if (state.found && state.section === section && section.same && section.same(argument, state.argument)) {
    await read(true);
    if (state.opened !== opened) settle(state.opened || opened);
    return;
  }
  Object.assign(state, { found: null, detail: null, seen: null });
  frame();
  view.replaceChildren(el("p", { class: "soft" }, "Lendo os registros…"));
  scrollTo(0, 0);
  await read(true);
  // An address that already asks for a detail shows it.
  if (state.chosen || state.opened) settle(state.chosen || state.opened);
}

/** Open the project of the state in the place where the person is. */
function move() {
  Object.assign(state, { status: null, found: null });
  // A session, a task, a cycle or a milestone of another project does not exist in this one.
  const inside = [status, cycles, tasks, progress].includes(state.section) && state.argument.length > 0;
  if (inside || state.section === projects) location.hash = "#status";
  else enter();
}

function choose(id, address) {
  state.project = id;
  byId("project").value = id;
  stored.set(PROJECT, id);
  if (!address) return move();
  Object.assign(state, { status: null, found: null });
  if (location.hash === address) enter();
  else location.hash = address;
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
  list(state.overview);
  const field = byId("project");
  field.addEventListener("change", () => choose(field.value));
  alerts();
  addEventListener("hashchange", enter);
  addEventListener("keydown", event => {
    const close = event.key === "Escape" && !event.target.matches("input, select, textarea")
      && view.querySelector("a.close");
    if (close) close.click();
  });
  document.addEventListener("visibilitychange", () => { if (!document.hidden) read(false); });
  await enter();
  const again = () => setTimeout(() => read(false).then(again), document.hidden ? HIDDEN : VISIBLE);
  again();
}

start();
