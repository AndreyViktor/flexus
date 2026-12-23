// What the other sections take for granted: runtime, aliases, prices, gates and paths. Nothing is changed here.
import { el } from "../dom.js";
import * as say from "../format.js";
import { card, empty, fold, notice, number, table, wide } from "../parts.js";

const ALIASES = ["frontier", "reasoning", "coding", "efficient"];
const PATHS = { tasks: "Tarefas", progress: "Progresso", architecture: "Arquitetura" };

function project(found) {
  const { runtime } = found;
  const link = el("a", { href: "#workflows" }, "Workflows");
  return card("Projeto e runtime", null,
    table(["Item", wide("Valor")], [
      ["Pasta", found.project],
      ["Último commit", found.head || say.NONE],
      ["Runtime promovido", runtime ? `${runtime.commit} em ${runtime.path}` : "não encontrado"],
      ["Workflow", found.workflow || say.NONE],
      ["Perfis de stack", found.profiles.join(", ") || "nenhum"],
      ...Object.entries(found.paths).map(([name, path]) => [PATHS[name] || name, path]),
    ]),
    el("p", { class: "soft" }, "Para trocar modelo ou esforço, use ", link, "."));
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

function prices({ version, entries }) {
  const rows = list => table(["Modelo", number("Entrada"), number("Escrita de cache"), number("Leitura de cache"),
    number("Saída"), number("Desde"), number("Até")],
  list.map(({ model, prices: price, valid_from: from, valid_until: until }) => [model, say.rate(price.input),
    say.rate(price.cache_write_1h ?? price.cache_write_5m), say.rate(price.cache_read), say.rate(price.output),
    say.day(from), say.day(until)]));
  const old = entries.filter(item => item.valid_until);
  return card("Preços", `US$ por milhão de tokens, na tabela ${version}. O custo informado pelo harness prevalece.`,
    rows(entries.filter(item => !item.valid_until)), old.length > 0 && fold("precos", "Preços anteriores", rows(old)));
}

const gates = list => card("Gates do projeto", null, list.length
  ? table(["Gate", wide("Quando roda"), "Obrigatório"], list.map(({ id, stages, required }) =>
    [id, stages ? stages.join(", ") : "em toda etapa", required ? "sim" : "não"]))
  : empty("Nenhum catálogo de gates neste projeto."));

export default {
  id: "configuracao",
  title: "Configuração",
  path: () => "configuration",
  draw: found => [
    found.error && card("Configuração ilegível", null, notice("critical", found.error)),
    project(found), aliases(found), prices(found.prices), gates(found.gates),
  ],
};
