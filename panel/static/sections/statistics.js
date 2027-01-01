// The screens of charts in one, each in its tab. The address is #estatisticas/{tab}, followed by what the tab shows.
import { filter, query } from "../package.js";
import models from "./compare.js";
import costs from "./costs.js";
import deliveries from "./deliveries.js";
import performance from "./performance.js";
import quality from "./quality.js";

const ID = "estatisticas";
const TABS = [models, deliveries, costs, performance, quality];
const tabOf = id => TABS.find(tab => tab.id === id);

/** For each address that this screen answers, the old ones included, what comes after the screen in the current one. */
const MOVED = {
  [ID]: parts => parts,
  comparar: ([tab, ...rest]) => (tab === deliveries.id ? [tab, ...rest] : [models.id, ...rest]),
  custos: parts => [costs.id, ...parts],
  desempenho: () => [performance.id],
  qualidade: () => [quality.id],
  experimento: () => [],
};

/** The address in the current form. Without a known tab, it is the last one used in this browser or the first one. */
export function resolve(hash, last) {
  const [id, ...parts] = hash.slice(1).split("/");
  if (!Object.hasOwn(MOVED, id)) return hash;
  const found = MOVED[id](parts);
  const known = tabOf(found[0]) ? found : [(tabOf(last) || models).id];
  return `#${ID}/${known.join("/")}`;
}

export default {
  id: ID,
  title: "Estatísticas",
  tabs: TABS.map(({ id, title }) => ({ id, title })),
  path: argument => `${tabOf(argument[0]).path(argument)}${query()}`,
  opened: argument => tabOf(argument[0]).opened?.(argument),
  // Another reading of the same tab, by another pair or filter, does not start the page over.
  same: (after, before) => after[0] === before[0],
  draw: (found, page) => [filter(found.package, page.reread), ...tabOf(page.argument[0]).draw(found, page)],
};
