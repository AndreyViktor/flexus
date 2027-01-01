// A round of gates, the one still open and the ones already recorded: the list in groups by situation and, beside it,
// the chosen gate.
import { clock, el } from "./dom.js";
import * as say from "./format.js";
import { empty, since, stats } from "./parts.js";

const GROUPS = [
  ["Reprovados", ["failed", "blocked"]], ["Rodando agora", ["running"]], ["Sem início registrado", ["unknown"]],
  ["Ainda não começaram", ["waiting"]], ["Passaram", ["passed", "reused"]],
];
// Icon and words of each situation, which carry the meaning without the color.
const STATES = {
  failed: ["✕", "reprovado"], blocked: ["✕", "bloqueado"], running: ["●", "rodando"],
  unknown: ["?", "sem início registrado"], waiting: ["○", "esperando"], passed: ["✓", "passou"],
  reused: ["↺", "reaproveitado"],
};
const PASSED = GROUPS[GROUPS.length - 1][1];

// The gate and the groups that the person chose in each round. They survive a new reading.
const picked = new Map();
const folds = new Map();

function left({ usual, started_at: started }) {
  return clock(el("p", { class: "soft" }), node => {
    const missing = usual.median - say.elapsed(started);
    node.textContent = missing > 0 ? `Faltam cerca de ${say.duration(missing)} para o usual.` : "Já passou do usual.";
  });
}

function failures({ tests }) {
  if (!tests) return empty("Os testes que falharam não foram registrados.");
  if (!tests.length) return empty("A saída não identificou nenhum teste que falhou.");
  return [el("p", {}, "Testes que falharam:"), el("ul", {}, tests.map(name => el("li", {}, name)))];
}

/** One line of the list: icon, name and time. */
function row({ name, gate }, pressed, choose) {
  const { state, seconds, started_at: started } = gate;
  const [icon, words] = STATES[state];
  const time = state === "running" ? since(started, lasted => lasted)
    : el("span", { class: "num" }, seconds != null ? say.duration(seconds) : state === "reused" && words);
  return el("button", {
    class: `gate ${state}`, type: "button", "aria-pressed": String(pressed), "data-key": name, on: { click: choose },
  }, el("span", { class: "state", "aria-hidden": "true" }, icon), el("span", { class: "spoken" }, words),
  el("strong", {}, gate.gate), el("span", { class: "soft" }, time));
}

/** What the chosen gate has to say. About is what the catalog has of it, which may be nothing. */
function chosen({ gate }, about) {
  const { state, seconds, started_at: started } = gate;
  const [icon, words] = STATES[state];
  const usual = gate.usual || about.usual;
  const lasted = state === "running" ? since(started, time => `${words} há ${time}`)
    : el("span", {}, words, seconds != null && ` em ${say.duration(seconds)}`,
      gate.reused_from && ` de ${gate.reused_from.slice(0, 12)}`);
  return [
    el("h4", {}, gate.gate), el("p", { class: `said ${state}` }, el("span", { "aria-hidden": "true" }, icon), " ", lasted),
    about.description ? el("p", {}, about.description)
      : about.command && el("p", { class: "soft" }, "Comando: ", el("code", {}, about.command)),
    state === "failed" && failures(gate),
    state === "blocked" && empty("O gate não chegou a um resultado, por isso não há testes."),
    stats(started && ["Começou", say.moment(started)],
      usual && ["Costuma levar", say.duration(usual.median), `mediana de ${usual.of}`],
      about.required != null && ["Situação na tarefa", about.required ? "obrigatório" : "só informa"]),
    state === "running" && usual && left({ usual, started_at: started }),
  ];
}

/**
 * The gates in a list by situation, with the chosen one beside it and, for a narrow window, also under its line. Key
 * identifies the round between readings, and catalog says by name what each gate is.
 */
export function gateList(key, gates, catalog = {}) {
  // Two definitions of a gate share its name, so the place in the round tells them apart.
  const placed = gates.map((gate, index) => ({ gate, name: `${key}/${gate.gate}/${index}` }));
  const groups = GROUPS.map(([title, states]) => ({ title, states, own: placed.filter(({ gate }) => states.includes(gate.state)) }))
    .filter(({ own }) => own.length > 0);
  const node = el("div", { class: "gate-round" });
  const draw = focused => {
    const asked = placed.find(({ name }) => name === picked.get(key));
    // Without a choice, it follows the round: refused, then running, then the first of the list.
    const current = asked || (groups.length > 0 && groups[0].own[0]);
    const about = current && (catalog[current.gate.gate] || {});
    const pick = name => () => {
      picked.set(key, name);
      draw(name);
    };
    const list = el("div", { class: "gates", "data-flow": `gates/${key}` }, groups.map(({ title, states, own }) => {
      // The passed ones stay folded while there is something else to see, unless the person chose one of them.
      const usual = states !== PASSED || groups.length === 1 || Boolean(asked && states.includes(asked.gate.state));
      const open = folds.has(`${key}/${title}`) ? folds.get(`${key}/${title}`) : usual;
      return el("section", {}, el("button", {
        class: "gate-group", type: "button", "aria-expanded": String(open), "data-key": `${key}/${title}`,
        on: { click: () => {
          folds.set(`${key}/${title}`, !open);
          draw(`${key}/${title}`);
        } },
      }, `${title} (${own.length})`), open && own.map(item => [
        row(item, item === current, pick(item.name)),
        item === current && el("div", { class: "gate-inside" }, chosen(item, about)),
      ]));
    }));
    const top = focused && node.firstChild.scrollTop;
    node.replaceChildren(list, ...(current ? [el("div", { class: "gate-side" }, chosen(current, about))] : []));
    if (!focused) return;
    list.scrollTop = top;
    const again = [...list.querySelectorAll("[data-key]")].find(item => item.dataset.key === focused);
    if (again) again.focus({ preventScroll: true });
  };
  draw();
  return node;
}

/** The round still running. What already finished counts only after the project is checked. */
export function openRound(key, { red, stage, opened_at: opened, gates }, catalog) {
  const name = red ? "Confirmação do RED" : stage === "feature" ? "Rodada de gates da feature" : "Rodada de gates";
  const over = ({ state }) => ["passed", "failed", "blocked"].includes(state);
  const missing = gates.some(gate => ["running", "waiting", "unknown"].includes(gate.state));
  return el("div", { class: "round" },
    el("p", {}, since(opened, time => `${name} aberta há ${time}.${missing ? "" : " Falta conferir o projeto."}`)),
    gates.some(over) && empty("Os resultados são provisórios, ainda sem a conferência do projeto."),
    gateList(`${key}/${stage}/${opened}`, gates, catalog));
}
