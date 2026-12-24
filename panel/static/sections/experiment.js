// Progress of the context experiment, and the decision that its own report took by the criterion of the protocol.
import { el } from "../dom.js";
import * as say from "../format.js";
import { badge, card, empty, notice, number, run, stats, table, taskLink } from "../parts.js";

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

const QUALITY = {
  first_review_approved: "Aprovadas na primeira revisão", corrections: "Correções pedidas",
  quality_cancellations: "Cancelamentos e recomeços por qualidade",
  additional_review_approved: "Aprovadas na revisão final", additional_findings: "Problemas da revisão final",
};
const DECISIONS = {
  aprovada: ["good", "O pacote de contexto foi aprovado."],
  reprovada: ["warning", "O pacote de contexto foi reprovado."],
  insuficiente: ["warning", "A amostra não basta para decidir."],
  recusada: ["critical", "O experimento não vale: o protocolo mudou depois de começar."],
};
// Without an accepted execution, a task has no cost per delivery, and the report writes an infinite one.
const cost = value => (typeof value === "number" ? say.usd(value) : "nenhuma aceita");

function decision(found) {
  if (!found) return null;
  const { decision: name, reduction, variation, minimum_reduction: minimum, reasons, quality, tasks } = found;
  const [level, text] = DECISIONS[name] || ["warning", name];
  const share = value => (typeof value === "number" ? say.percent(value) : say.NONE);
  return card("Decisão", "Calculada pelo relatório do experimento, com o critério fixado antes da primeira execução.",
    notice(level, text, reasons.map(reason => el("div", {}, reason))),
    stats(["Redução do custo por entrega aceita", share(reduction), `o mínimo é ${share(minimum)}`],
      ["Diferença entre execuções iguais", share(variation), "a redução precisa ser maior"]),
    el("h3", {}, "Qualidade de cada condição"),
    table(["", number("A, contexto atual"), number("B, pacote de contexto")], Object.entries(QUALITY)
      .map(([key, label]) => [label, String(quality.A[key]), String(quality.B[key])])),
    el("h3", {}, "Custo por entrega aceita"),
    table(["Tarefa", number("A"), number("B"), number("Mudança")],
      tasks.map(item => [taskLink(item.task), cost(item.cost_per_accepted_a), cost(item.cost_per_accepted_b),
        typeof item.reduction === "number" ? say.change(-item.reduction) : say.NONE])));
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
      decision(found.decision),
      card("Execuções por tarefa",
        `Na ordem do protocolo: A é o contexto atual e B é o pacote de contexto.${found.decision ? ""
          : " A comparação só sai no fim, para não escolher um lado pela metade dos dados."}`,
        table(["Tarefa", ...found.order.map((condition, index) => run(`${index + 1}ª, condição ${condition}`))],
          found.tasks.map(({ task, runs }) =>
            [taskLink(task), ...found.order.map((_, index) => execution(runs[index]))]))),
      lost.length > 0 && card("Execuções interrompidas", null,
        table(["Tarefa", "Condição", "Início", "Motivo", number("Custo")], lost.map(item => [taskLink(item.task),
          item.condition, say.moment(item.started_at), say.cause(item.cause), say.usd(item.cost)]))),
    ];
  },
};
