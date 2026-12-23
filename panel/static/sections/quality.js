// What the reviews find, so that the plan and the tests can avoid it earlier.
import { el } from "../dom.js";
import { bars } from "../charts.js";
import * as say from "../format.js";
import { card, empty, fold, stats } from "../parts.js";
import { problem } from "./tasks.js";

const SHOWN = 10;
const UNKNOWN = "null";
let category = "";

const ratio = ({ approved, tasks }) => (tasks ? `${approved} de ${tasks}` : say.NONE);

function tally(values, names) {
  const known = Object.entries(values).filter(([name, value]) => value && name !== UNKNOWN)
    .sort((a, b) => b[1] - a[1]).map(([name, value]) => [names[name] || name, value]);
  return known.length ? bars(known.map(([label, value]) => ({
    label, end: String(value), parts: [{ color: "single", value, text: `${label}: ${value}` }],
  })), "170px", "40px") : empty("Nenhum problema classificado.");
}

function list(findings) {
  const of = name => findings.filter(item => String(item.category) === name).length;
  const items = part => el("ul", { class: "problems" }, part.map(item => problem(item, true)));
  const results = el("div", {});
  const field = el("select", {}, el("option", { value: "" }, `Todas (${findings.length})`),
    [...Object.keys(say.CATEGORIES), UNKNOWN].filter(of).map(name =>
      el("option", { value: name }, `${say.CATEGORIES[name] || "Sem categoria"} (${of(name)})`)));
  const show = () => {
    const chosen = findings.filter(item => !category || String(item.category) === category);
    const rest = chosen.slice(SHOWN);
    results.replaceChildren(items(chosen.slice(0, SHOWN)),
      ...(rest.length ? [fold(`problemas-${category}`, `Mais ${rest.length}`, items(rest))] : []));
  };
  field.value = category;
  field.addEventListener("change", () => {
    category = field.value;
    show();
  });
  show();
  return card("O que foi apontado", "Do mais recente ao mais antigo.",
    el("label", { class: "row" }, "Categoria", field), results);
}

function trend({ first_review: first, recent, before, corrections, problems, notes }) {
  return card(null, null, stats(
    ["Aprovadas na primeira revisão", ratio(first), "tarefas com o resultado registrado"],
    recent.tasks > 0 && [`Últimas ${recent.tasks}`, ratio(recent), before.tasks > 0 && `antes, ${ratio(before)}`],
    ["Correções pedidas", String(corrections)],
    ["Problemas apontados", String(problems),
      notes > 0 && `e ${say.plural(notes, "nota", "notas")} que não exigem correção`],
  ));
}

export default {
  id: "qualidade",
  title: "Qualidade",
  path: () => "quality",
  draw(found) {
    if (!found.findings.length && !found.first_review.tasks) {
      return [card(null, null, empty("Nenhuma revisão registrada."))];
    }
    const old = found.category[UNKNOWN];
    return [
      trend(found),
      el("div", { class: "pair" },
        card("O que a revisão encontra", old > 0 && `Mais ${old} antigos, registrados sem categoria.`,
          tally(found.category, say.CATEGORIES)),
        card("Onde o problema nasceu", "Etapa indicada pelo revisor.", tally(found.origin, say.ORIGINS))),
      found.findings.length > 0 && list(found.findings),
    ];
  },
};
