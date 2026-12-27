// Every project of the command line, to see at once which one needs attention.
import { el } from "../dom.js";
import * as say from "../format.js";
import { badge, card, notice, number, table, wide } from "../parts.js";

export default {
  id: "projetos",
  title: "Projetos",
  path: () => "/api/projects",
  draw(found, page) {
    const known = new Map(page.overview.projects.map(item => [item.id, item]));
    // The list may change between the two readings.
    const listed = found.filter(item => known.has(item.id));
    const broken = listed.filter(item => item.error);
    const open = ({ id }) => el("button", { class: "link", type: "button", on: { click: () => page.choose(id) } },
      known.get(id).name);
    return [
      card(null, "Escolha um projeto para ver as outras seções dele. Para ocultar um, use flexus panel --hide PASTA.",
        table(["Projeto", "Agora", number("Pendências"), number("Concluídas"), "Próxima", number("Sessões"),
          number("Custo"), wide("Pasta")],
        listed.filter(item => !item.error).map(item => [open(item),
          item.running ? el("span", {}, badge("running"), ` ${item.running}`)
            : item.checking ? el("span", {}, badge("running"), " conferência inicial") : "parado",
          String(item.attention),
          item.tasks ? `${item.done} de ${item.tasks}` : say.NONE, item.next || say.NONE, String(item.sessions),
          say.usd(item.cost), known.get(item.id).path]))),
      broken.length > 0 && card("Projetos ilegíveis", null,
        broken.map(item => notice("critical", `${known.get(item.id).name}: ${item.error}`))),
    ];
  },
};
