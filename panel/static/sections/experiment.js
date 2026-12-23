// Progress of the context experiment. The conditions are never compared here: the evaluation follows the protocol.
import { el } from "../dom.js";
import * as say from "../format.js";
import { badge, card, empty, number, run, stats, table, taskLink } from "../parts.js";

function execution(item) {
  if (!item) return say.NONE;
  if (!item.started_at) return badge(item.state);
  const lasted = (new Date(item.ended_at) - new Date(item.started_at)) / 1000;
  const lines = [
    item.review && `Resultado ${item.review.approved ? "aprovado" : "reprovado"} na revisão final`,
    item.first_review && `Primeira revisão: ${say.VERDICTS[item.first_review] || item.first_review}`,
    item.corrections > 0 && say.plural(item.corrections, "correção", "correções"),
    `${say.usd(item.cost)} · ${say.duration(lasted)}`,
  ].filter(Boolean);
  return el("div", {}, badge(item.state, item.cause), lines.map(text => el("div", { class: "soft num" }, text)));
}

export default {
  id: "experimento",
  title: "Experimento",
  path: () => "experiment",
  draw(found) {
    if (!found.of) return [card(null, null, empty("Este projeto não tem um experimento."))];
    const lost = found.tasks.flatMap(({ task, interrupted }) => interrupted.map(item => ({ ...item, task })));
    return [
      card(null, null, stats(["Execuções válidas", `${found.done} de ${found.of}`],
        ["Custo", say.usd(found.cost), `com ${say.usd(found.reviews_cost)} das revisões finais`],
        lost.length > 0 && ["Interrompidas", String(lost.length), "o protocolo repete cada uma"])),
      card("Execuções por tarefa",
        "Na ordem do protocolo: A é o contexto atual e B é o pacote de contexto. O painel não compara as duas, porque "
          + "a decisão segue o protocolo e fica na evidência da avaliação.",
        table(["Tarefa", ...found.order.map((condition, index) => run(`${index + 1}ª, condição ${condition}`))],
          found.tasks.map(({ task, runs }) =>
            [taskLink(task), ...found.order.map((_, index) => execution(runs[index]))]))),
      lost.length > 0 && card("Execuções interrompidas", null,
        table(["Tarefa", "Condição", "Início", "Motivo", number("Custo")], lost.map(item => [taskLink(item.task),
          item.condition, say.moment(item.started_at), say.cause(item.cause), say.usd(item.cost)]))),
    ];
  },
};
