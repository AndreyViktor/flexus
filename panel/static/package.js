// The filter of Statistics by the context package, the tasks that no group takes and the card that compares the two.
import { el } from "./dom.js";
import * as say from "./format.js";
import { card, empty, stats } from "./parts.js";

const CHOICES = { all: "Todas", with: "Com pacote", without: "Sem pacote" };
const GROUPS = { with: "Com pacote", without: "Sem pacote" };
const MEASURES = {
  cost: { title: "Custo de cada entrega com e sem o pacote", show: say.usd },
  seconds: { title: "Tempo de cada entrega com e sem o pacote", show: say.duration },
};

// The choice is only kept in the page, so it lasts between tabs and a reload goes back to all.
let chosen = "all";

/** What the path of a tab adds to read only the tasks of the choice. */
export const query = () => (chosen === "all" ? "" : `?package=${chosen}`);

const outside = (tasks, one, many) => tasks.length > 0 && el("p", { class: "soft small" },
  `${say.plural(tasks.length, one, many)}, só em Todas: ${tasks.join(", ")}.`);

/** The three choices, with the one of the answer marked. Reread reads the tab again after a choice. */
export function filter({ condition, unknown, mixed }, reread) {
  const buttons = Object.entries(CHOICES).map(([name, label]) => el("button", {
    type: "button", class: `button${name === condition ? " primary" : ""}`,
    "aria-pressed": String(name === condition), "data-key": `pacote:${name}`,
    on: { click: () => { chosen = name; reread(); } },
  }, label));
  return el("div", {},
    el("div", { class: "row", role: "group", "aria-label": "Pacote de contexto" },
      el("span", { class: "soft" }, "Pacote de contexto"), buttons),
    outside(unknown, "tarefa não informada", "tarefas não informadas"),
    outside(mixed, "tarefa que mudou de condição no meio", "tarefas que mudaram de condição no meio"));
}

function difference(share) {
  return Math.abs(share) < 0.005 ? "nenhuma" : `${say.percent(Math.abs(share))} ${share < 0 ? "a menos" : "a mais"}`;
}

/** The median of the two groups side by side, over the finished deliveries, whatever the choice of the filter. */
export function groups({ compared }, measure) {
  const { title, show } = MEASURES[measure];
  const sides = Object.entries(GROUPS).map(([name, label]) => {
    const { median, of } = compared[name][measure];
    return [label, of ? show(median) : say.NONE, `mediana de ${say.plural(of, "concluída", "concluídas")}`];
  });
  const share = compared.change[measure];
  const small = Object.keys(GROUPS).some(name => compared[name][measure].of < compared.minimum);
  return card(title, "As tarefas dos dois grupos são diferentes, e o modelo e a versão também mudaram no período. "
    + "As execuções do experimento ficam fora.",
  stats(...sides, share != null
    && ["Diferença", difference(share), "com pacote em relação a sem pacote"]),
  small && empty(`Com amostra pequena, menos de ${compared.minimum} concluídas num grupo, não há diferença `
    + "percentual."));
}
