// Where the time goes, and which gate or role is worth making faster.
import { bars, legend } from "../charts.js";
import * as say from "../format.js";
import { groups } from "../package.js";
import { asTable, card, empty, fold, number, role, stats, table, taskLink, wide } from "../parts.js";

const PARTS = { sessions: "Agentes", gates_elapsed: "Gates", red: "Confirmação do RED", runner: "Runner" };
const OWNERS = { project: "projeto", flexus: "Flexus" };
const SHOWN = 12;

function middle(values) {
  const sorted = [...values].sort((a, b) => a - b);
  const half = sorted.length >> 1;
  return sorted.length % 2 ? sorted[half] : (sorted[half - 1] + sorted[half]) / 2;
}

function attempts(all) {
  // An attempt stopped before its first session has no time to show.
  const list = all.filter(item => item.total > 0);
  const done = list.filter(item => !item.in_progress);
  if (!list.length) return card("Tempo de cada entrega", null, empty("Nenhuma tentativa com horários registrados."));
  const spent = name => say.total(done.map(item => Math.max(0, item[name])));
  const row = item => ({
    label: taskLink(item.task), end: say.duration(item.total),
    note: [item.task_attempt > 1 && `tentativa ${item.task_attempt}`, item.in_progress && "não concluída"]
      .filter(Boolean).join(", ") || null,
    parts: Object.entries(PARTS).map(([name, label]) => ({
      color: name, value: item[name], text: `${item.task} · ${label}\n${say.duration(item[name])}`,
    })),
  });
  return card("Tempo de cada entrega", "Da mais recente à mais antiga, sem contar esperas e pausas. Agentes, gates e "
    + "RED são trabalho no projeto, e só a parte do Runner é do Flexus.",
    done.length > 0 && stats(["Entrega típica", say.duration(middle(done.map(item => item.total))), "mediana"],
      ...["sessions", "gates_elapsed", "red"].map(name =>
        [PARTS[name], say.percent(spent(name) / say.total(done.map(item => item.total))), "do tempo"]),
      ["Runner", say.percent(spent("runner") / say.total(done.map(item => item.total))), "do tempo, gasto do Flexus"]),
    legend(PARTS), bars(list.slice(0, SHOWN).map(row)),
    asTable("tempo", ["Tarefa", number("Tentativa"), ...Object.values(PARTS).map(number), number("Total")],
      all.map(item => [taskLink(item.task), String(item.task_attempt),
        ...Object.keys(PARTS).map(name => say.duration(item[name])), say.duration(item.total)])));
}

function rounds({ rounds: of, elapsed, held: [slowest] }) {
  if (!of) return null;
  return card("Rodadas de gates",
    `Os gates rodam juntos. Nas ${of} rodadas completas mais recentes, ${slowest.gate} segurou ${slowest.rounds} e `
      + `ficou rodando sozinho por ${say.duration(slowest.alone)}. Dividir ou acelerar esse gate encurta a rodada em `
      + "até esse tempo.",
    stats(["Rodada típica", say.duration(elapsed.median), "mediana"], ["9 de cada 10 até", say.duration(elapsed.p90)],
      ["Mais longa", say.duration(elapsed.longest)]));
}

function gates(list) {
  const rows = items => table(
    ["Gate", "De quem é", number("Típico"), number("9 de cada 10 até"), number("Execuções"), number("Reprovações")],
    items.map(item => [item.gate, OWNERS[item.owner] || say.NONE, say.duration(item.median), say.duration(item.p90),
      String(item.runs), String(item.failed)]),
  );
  const old = list.filter(item => !item.owner);
  return card("Tempo de cada gate", "Só execuções reais. Um resultado reaproveitado não conta.",
    list.length ? rows(list.filter(item => item.owner)) : empty("Nenhum gate registrado."),
    old.length > 0 && fold("gates-antigos", `${old.length} fora dos catálogos atuais`, rows(old)));
}

/** The three kinds of tool that most filled the context. */
function filled(tools) {
  const found = Object.entries(tools || {}).filter(([, chars]) => chars).sort((a, b) => b[1] - a[1]);
  const all = say.total(found.map(([, chars]) => chars));
  return found.slice(0, 3).map(([name, chars]) => `${say.TOOLS[name] || name} ${say.percent(chars / all)}`).join(", ")
    || say.NONE;
}

export function roles(found) {
  const names = say.ROLES.filter(name => found[name]);
  return card("Contexto de cada papel",
    "O contexto volta inteiro a cada resposta, então ele pesa no tempo e no custo. Medianas por sessão, em tokens.",
    names.length ? table(["Papel", number("Ao começar"), number("Maior"), number("Respostas"),
      number("Leituras repetidas"), wide("O que mais encheu o contexto")],
    names.map(name => {
      const own = found[name];
      const again = own.repeated_reads == null ? "não medida"
        : (own.repeated_reads / own.measured_sessions).toLocaleString("pt-BR", { maximumFractionDigits: 1 });
      return [role(name), say.count(own.initial_context_tokens), say.count(own.max_context_tokens),
        say.count(own.calls), again, filled(own.tools)];
    })) : empty("Nenhuma sessão com esses dados."));
}

export default {
  id: "desempenho",
  title: "Desempenho",
  path: () => "performance",
  draw: found => [groups(found.package, "seconds"), attempts(found.attempts), rounds(found.rounds), gates(found.gates),
    roles(found.roles)],
};
