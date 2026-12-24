// What this project decides, and what it leaves with the defaults of Flexus. Nothing is changed here.
import { el } from "../dom.js";
import * as say from "../format.js";
import { card, command, empty, notice, table, wide } from "../parts.js";

const NAMES = {
  runtime: "Runtime do projeto", workflow: "Workflow", profiles: "Perfis de stack", "paths.tasks": "Tarefas",
  "paths.progress": "Progresso", "paths.architecture": "Arquitetura",
  "workflows.lightweight": "Ajustes no workflow Leve", "workflows.standard": "Ajustes no workflow Padrão",
  "workflows.critical": "Ajustes no workflow Crítico", minimum_profiles: "Workflow mínimo por caminho",
};
const STAGES = { task: "em cada tarefa", feature: "ao fechar uma feature", release: "ao publicar uma versão" };
// Fields of a workflow that a project may adjust. Their values are in the section of the workflows.
const FIELDS = {
  roles: "etapas", red: "teste antes do código", gates: "gates", corrections: "correções", recoveries: "recuperações",
  escalation: "agente mais forte",
};
const short = commit => commit.slice(0, 7);

/** The Runner refuses a project that does not fix a validated version. Flexus itself has no such field. */
function pin(found) {
  if (!found.pin || found.pin.accepted) return null;
  const { wanted, active } = found.pin;
  if (wanted) {
    return notice("warning", `O projeto pede o runtime ${short(wanted)}, que não é uma versão validada. O Runner `
      + `recusa o ciclo até o projeto declarar uma, como a ativa, ${short(active)}.`);
  }
  return notice("warning", el("p", {}, "O projeto não diz qual versão do Flexus usa, e sem isso o Runner recusa o "
    + `ciclo. ${found.file ? "Declare em flexus.yaml" : "Crie flexus.yaml com"} a versão ativa:`),
  command(`runtime: ${active}`));
}

function values(found) {
  const text = ({ value }) => (Array.isArray(value) ? value.map(item => FIELDS[item] || item).join(", ") || "nenhum"
    : value);
  return card("Valores do projeto", found.file ? null
    : "Este projeto não tem flexus.yaml, então segue os padrões do Flexus.",
  pin(found),
  table(["Valor", wide("Em uso"), "Quem definiu"], found.values.map(item => [NAMES[item.name] || item.name, text(item),
    item.origin === "project" ? "projeto" : el("span", { class: "soft" }, "padrão do Flexus")])),
  el("p", {}, "O modelo e o esforço de cada etapa ficam em ", el("a", { href: "#workflows" }, "Workflows"), "."));
}

const place = found => card("Onde está", null,
  table(["Item", wide("Valor")], [["Pasta", found.project], ["Último commit", found.head || say.NONE]]));

/** Gates with the same rule share a line, so that the differences are what stands out. */
function gates(list) {
  const rules = new Map();
  for (const { id, stages, profiles, required } of list) {
    const when = [stages ? stages.map(name => STAGES[name] || name).join(" e ") : "sempre",
      profiles.length > 0 && `só em ${profiles.join(", ")}`].filter(Boolean).join(", ");
    const key = `${when} ${required}`;
    if (!rules.has(key)) rules.set(key, [when, required ? "sim" : "não, só informa", []]);
    rules.get(key)[2].push(id);
  }
  const enough = list.some(({ stages, required }) => required && (!stages || stages.includes("task")));
  return card("Gates do projeto", null,
    !enough && notice("warning", "Falta um gate obrigatório que rode em cada tarefa, em quality-gates/project.json. "
      + "Sem ele, o Runner recusa o ciclo."),
    list.length > 0 && table(["Quando roda", "Obrigatório", wide("Gates")],
      [...rules.values()].map(([when, required, ids]) => [when, required, ids.join(", ")])),
    el("p", {}, "O Flexus acrescenta os ", el("a", { href: "#runtime" }, "gates dele"), " em toda entrega."));
}

export default {
  id: "configuracao",
  title: "Configuração",
  path: () => "configuration",
  draw: found => [
    found.error ? card("flexus.yaml ilegível", null, notice("critical", found.error)) : values(found),
    gates(found.gates), place(found),
  ],
};
