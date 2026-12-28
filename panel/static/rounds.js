// A round of gates, gate by gate, in groups by its situation: the one still open and the ones already recorded.
import { clock, el } from "./dom.js";
import * as say from "./format.js";
import { empty, fold, since, stats } from "./parts.js";

const GROUPS = [
  ["Reprovados", ["failed", "blocked"]], ["Rodando agora", ["running"]], ["Sem início registrado", ["unknown"]],
  ["Ainda não começaram", ["waiting"]], ["Prontos", ["passed", "reused"]],
];
// Icon and words of each situation, which carry the meaning without the color.
const STATES = {
  failed: ["✕", "reprovado"], blocked: ["✕", "bloqueado"], running: ["●", "rodando"],
  unknown: ["?", "sem início registrado"], waiting: ["○", "esperando"], passed: ["✓", "passou"],
  reused: ["↺", "reaproveitado"],
};
const REFUSED = GROUPS[0][1];

/** Time against the usual one of the same gate. Without an earlier measure there is nothing to compare with. */
function meter({ usual, state, started_at: started, seconds }) {
  const running = state === "running";
  if (!usual || !usual.median || (!running && seconds == null)) return null;
  const bar = el("i", {});
  const fill = node => {
    const lasted = running ? say.elapsed(started) : seconds;
    node.style.setProperty("width", `${Math.min(100, 100 * lasted / usual.median)}%`);
    node.classList.toggle("over", lasted > usual.median);
  };
  if (running) clock(bar, fill);
  else fill(bar);
  return el("span", { class: "meter", "aria-hidden": "true" }, bar);
}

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

function item(key, gate) {
  const { state, seconds, usual, started_at: started } = gate;
  const [icon, words] = STATES[state];
  const lasted = state === "running" ? since(started, time => `${words} há ${time}`)
    : el("span", {}, words, seconds != null && ` em ${say.duration(seconds)}`);
  const summary = el("span", { class: `gate ${state}` }, el("span", { "aria-hidden": "true" }, icon), " ",
    el("strong", {}, gate.gate), " · ", el("span", { class: "state num" }, lasted), meter(gate));
  return fold(key, summary, [
    stats(started && ["Começou", say.moment(started)],
      usual && ["Costuma levar", say.duration(usual.median), `mediana de ${usual.of}`]),
    state === "running" && usual && left(gate),
    state === "failed" && failures(gate),
    state === "blocked" && empty("O gate não chegou a um resultado, por isso não há testes."),
  ], REFUSED.includes(state));
}

/** The gates in groups by situation. Key identifies the round between readings. */
export function gateList(key, gates) {
  // Two definitions of a gate share its name, so the place in the round tells them apart.
  const placed = gates.map((gate, index) => [gate, `${key}/${gate.gate}/${index}`]);
  return el("div", { class: "gates" }, GROUPS.map(([title, states]) => {
    const own = placed.filter(([gate]) => states.includes(gate.state));
    return own.length > 0 && el("section", {}, el("h4", {}, `${title} (${own.length})`),
      own.map(([gate, name]) => item(name, gate)));
  }));
}

/** The round still running. What already finished counts only after the project is checked. */
export function openRound(key, { red, stage, opened_at: opened, gates }) {
  const name = red ? "Confirmação do RED" : stage === "feature" ? "Rodada de gates da feature" : "Rodada de gates";
  const over = ({ state }) => ["passed", "failed", "blocked"].includes(state);
  const missing = gates.some(gate => ["running", "waiting", "unknown"].includes(gate.state));
  return el("div", { class: "round" },
    el("p", {}, since(opened, time => `${name} aberta há ${time}.${missing ? "" : " Falta conferir o projeto."}`)),
    gates.some(over) && empty("Os resultados são provisórios, ainda sem a conferência do projeto."),
    gateList(`${key}/${stage}`, gates));
}
