// What Flexus decides for every project: the version that runs the cycles, its rules, aliases and prices.
import { el } from "../dom.js";
import * as say from "../format.js";
import { card, empty, fold, number, stats, table, taskLink, wide } from "../parts.js";

const ALIASES = ["frontier", "reasoning", "coding", "efficient"];

function version({ runtime, ahead }) {
  if (!runtime) return card("Versão que executa os ciclos", null, empty("Nenhum runtime promovido foi encontrado."));
  const pending = ahead && ahead.commits > 0 && [
    el("p", {}, `O projeto aberto é o próprio Flexus. Ele tem ${say.plural(ahead.commits, "commit", "commits")} que `
      + "este runtime ainda não tem, e nada disso vale nos ciclos antes da próxima promoção."),
    ahead.tasks.length > 0 && el("p", {}, "Tarefas concluídas à espera da promoção:"),
    ahead.tasks.map(({ id, title }) => el("p", {}, taskLink(id, title)))];
  return card("Versão que executa os ciclos", null,
    stats(["Runtime", runtime.commit || say.NONE, runtime.path],
      runtime.promoted_at && ["Promovido", say.moment(runtime.promoted_at)]),
    pending || (ahead && empty("O projeto aberto é o próprio Flexus, e este runtime já tem tudo o que ele tem.")));
}

const link = (id, text) => el("a", { href: `#${id}` }, text);

/** The border between the tool and the project, with the values of this runtime. */
function duties({ flows, gates, limits, runtime }) {
  const old = runtime && !runtime.workflows;
  const steps = ({ id, roles }) => el("div", {}, el("span", { class: "soft" }, `${say.WORKFLOWS[id]}: `),
    roles.map(name => say.ROLE_NAMES[name]).join(" → "));
  return card("Quem define o quê", "O que o Flexus fixa vale em qualquer projeto, e nenhum projeto reduz.",
    table(["Assunto", wide("O Flexus fixa"), wide("O projeto escolhe")], [
      ["Etapas", el("div", {}, flows.map(steps), old && empty("O runtime atual ainda não tem o Crítico.")),
        el("span", {}, "O workflow de cada tarefa, no backlog, e ajustes que não tiram proteção. Veja ",
          link("workflows", "Workflows"))],
      ["Agentes", "A versão de cada alias", el("span", {}, "Modelo e esforço de cada etapa, em ",
        link("workflows", "Workflows"))],
      ["Gates", `${gates.join(" e ")}, em toda entrega`, el("span", {}, "Os testes e verificações dele, em ",
        link("configuracao", "Configuração"))],
      ["Limites", `Até ${limits.corrections} correções por tarefa e até ${limits.recoveries} recuperações`,
        "Menos do que isso em cada workflow, e quantas recuperações cada ciclo pode usar"],
      ["Tarefas", "O formato do backlog, do plano e das evidências",
        el("span", {}, "O que entra, a ordem e o aceite, em ", link("tarefas", "Tarefas"))],
    ]));
}

function aliases(found) {
  const names = Object.keys(found.aliases);
  const promoted = (found.runtime && found.runtime.models) || {};
  const cell = (harness, alias) => {
    const next = found.aliases[harness][alias];
    const now = (promoted[harness] || {})[alias] || next;
    return el("div", {}, now || say.NONE, now !== next && empty(`${next} na próxima promoção`));
  };
  return card("Versão de cada alias", found.runtime && "Vale a do runtime promovido, que é quem executa o ciclo.",
    table(["Alias", ...names.map(name => say.HARNESSES[name] || name)],
      ALIASES.map(alias => [alias, ...names.map(harness => cell(harness, alias))])));
}

function prices({ version: table_, entries }) {
  const rows = (list, ended) => table(["Modelo", number("Entrada"), number("Escrita de cache"),
    number("Leitura de cache"), number("Saída"), number("Desde"), ...(ended ? [number("Até")] : [])],
  list.map(({ model, prices: price, valid_from: from, valid_until: until }) => [model, say.rate(price.input),
    say.rate(price.cache_write_1h ?? price.cache_write_5m), say.rate(price.cache_read), say.rate(price.output),
    say.day(from), ...(ended ? [say.day(until)] : [])]));
  const old = entries.filter(item => item.valid_until);
  return card("Preços", `US$ por milhão de tokens, na tabela ${table_}. O custo informado pelo harness prevalece.`,
    rows(entries.filter(item => !item.valid_until)), 
    old.length > 0 && fold("precos", "Preços anteriores", rows(old, true)));
}

export default {
  id: "runtime",
  title: "Runtime",
  path: () => "flexus",
  draw: found => [version(found), duties(found), aliases(found), prices(found.prices)],
};
