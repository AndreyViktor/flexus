// The part of Markdown that an answer uses, built as nodes. A link shows its target and never becomes a link.
import { el } from "./dom.js";
import { command } from "./parts.js";

const INLINE = /(`[^`]+`|\*\*[^*]+\*\*|\[[^\]]+\]\([^)\s]+\))/;
const ITEM = /^\s*(?:[-*]|\d+[.)])\s+/;

/** Code, bold and links inside a sentence. */
export function inline(text) {
  return text.split(INLINE).map(part => {
    if (part.length > 2 && part.startsWith("`")) return el("code", {}, part.slice(1, -1));
    if (part.length > 4 && part.startsWith("**")) return el("strong", {}, part.slice(2, -2));
    const link = part.match(/^\[([^\]]+)\]\(([^)\s]+)\)$/);
    if (!link) return part;
    return link[1] === link[2] ? el("code", {}, link[1]) : [link[1], " (", el("code", {}, link[2]), ")"];
  });
}

/** Lines from the start that satisfy the test. */
function take(lines, test) {
  const end = lines.findIndex(line => !test(line));
  return lines.splice(0, end < 0 ? lines.length : end);
}

export function markdown(text) {
  const lines = text.split("\n");
  const nodes = [];
  while (lines.length) {
    const [first] = lines;
    if (!first.trim()) {
      lines.shift();
    } else if (first.startsWith("```")) {
      lines.shift();
      nodes.push(command(take(lines, line => !line.startsWith("```")).join("\n")));
      lines.shift();
    } else if (/^#{1,6}\s/.test(first)) {
      nodes.push(el("h3", {}, inline(lines.shift().replace(/^#+\s+/, ""))));
    } else if (first.startsWith("|")) {
      nodes.push(command(take(lines, line => line.startsWith("|")).join("\n")));
    } else if (ITEM.test(first)) {
      const items = take(lines, line => ITEM.test(line) || (/^\s{2,}\S/.test(line)));
      const joined = items.reduce((found, line) => {
        if (ITEM.test(line)) found.push(line.replace(ITEM, ""));
        else found[found.length - 1] += ` ${line.trim()}`;
        return found;
      }, []);
      nodes.push(el(/^\s*\d/.test(first) ? "ol" : "ul", {}, joined.map(item => el("li", {}, inline(item)))));
    } else {
      const text_ = take(lines, line => line.trim() && !/^(```|#{1,6}\s|\|)/.test(line) && !ITEM.test(line));
      nodes.push(el("p", {}, inline(text_.join(" "))));
    }
  }
  return nodes;
}
