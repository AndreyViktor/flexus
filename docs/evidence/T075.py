"""Edita arquivos flexus.yaml aleatórios com panel/editing.py e confere o resultado. Não lê nem grava arquivo.

Uso, da raiz do Flexus, com o ambiente virtual do guia de configuração:

    .venv/bin/python -B docs/evidence/T075.py [semente] [segundos]

Cada arquivo mistura blocos, formas em linha, em uma ou várias linhas, listas, textos em bloco e comentários. Depois
de cada edição, o arquivo precisa ter exatamente os valores pedidos, e só podem sumir os comentários do que saiu.
Sai com 1 no primeiro caso que falhar, com o texto de antes e o de depois.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path
import random
import sys
import time

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from flexus_config.configuration import StrictLoader  # noqa: E402
from flexus_config.workflows import NAMES  # noqa: E402
from panel import editing  # noqa: E402
from panel.records import STEPS  # noqa: E402


class Sample:
    """One random file, with the path of the key in each comment."""

    def __init__(self, chance: random.Random):
        self.chance, self.comments = chance, []
        self.data = self._document()
        self.text = "\n".join(self._block(self.data)) + chance.choice(["\n", "", "\n\n"])

    def _agents(self) -> dict:
        found = {}
        for role in self.chance.sample(STEPS, self.chance.randint(1, 3)):
            fields = {"provider": "claude-code", "model": self.chance.choice(["coding", "claude-opus-5-6"]),
                      "effort": self.chance.choice(["low", "high"])}
            found[role] = {key: fields[key] for key in fields if self.chance.random() < .7} or {"effort": "low"}
        return found

    def _workflow(self) -> dict:
        parts = {"corrections": 1, "gates": ["task", "feature"], "agents": self._agents(), "recoveries": 1,
                 "escalation": {"developer": [{"failures": 1, "model": "reasoning"},
                                              {"corrections": 2, "effort": "max"}]}}
        names = [key for key in parts if self.chance.random() < .5] or ["corrections"]
        self.chance.shuffle(names)
        return {key: parts[key] for key in names}

    def _document(self) -> dict:
        parts = {"project": "p", "agents": self._agents(), "paths": {"tasks": "docs/T.md"},
                 "workflows": {name: self._workflow() for name in self.chance.sample(NAMES, self.chance.randint(1, 3))}}
        names = [key for key in parts if self.chance.random() < .7] or ["project"]
        self.chance.shuffle(names)
        return {key: parts[key] for key in names}

    def _comment(self, path: tuple[str, ...], likely: float = .3) -> str:
        if self.chance.random() >= likely:
            return ""
        self.comments.append((path, f"# {'.'.join(path)} {len(self.comments)};"))
        return f"  {self.comments[-1][1]}"

    def _inline(self, value: object, path: tuple[str, ...], pad: str) -> str:
        """A value in the flow form. A mapping may take one line for each key, with comments."""
        if isinstance(value, list):
            return f"[{', '.join(self._inline(item, path, pad) for item in value)}]"
        if not isinstance(value, dict):
            return str(value)
        spread = len(value) > 1 and self.chance.random() < .3 and "[" not in str(value)
        items = [f"{key}: {self._inline(own, (*path, key), pad + '  ')}" for key, own in value.items()]
        if not spread:
            return f"{{ {', '.join(items)} }}"
        lines = [f"{item},{self._comment((*path, key))}" for item, key in zip(items[:-1], value)]
        return "{ " + f"\n{pad}    ".join([*lines, items[-1]]) + " }"

    def _block(self, value: dict, path: tuple[str, ...] = (), depth: int = 0) -> list[str]:
        lines, pad = [], "  " * depth
        for key, own in value.items():
            place, inside = (*path, key), self.chance.random() < .7
            if isinstance(own, dict) and inside:
                lines += [f"{pad}{key}:{self._comment(place)}", *self._block(own, place, depth + 1)]
            elif isinstance(own, list) and inside:
                lines.append(f"{pad}{key}:{self._comment(place)}")
                for item in own:
                    fields = [f"{name}: {field}" for name, field in item.items()] if isinstance(item, dict) else [item]
                    lines += [f"{pad}  {'- ' if first else '  '}{field}{self._comment(place)}"
                              for first, field in zip([True, *[False] * len(fields)], fields)]
            elif key == "project" and inside:
                lines += [f"{pad}{key}: {self.chance.choice(['>-', '|-'])}", f"{pad}  {own}"]
            else:
                lines.append(f"{pad}{key}: {self._inline(own, place, pad)}{self._comment(place)}")
            if self.chance.random() < .1:
                lines.append("")
            if loose := self._comment(path, .1):
                lines.append(pad + loose.strip())
        return lines


def expected(data: dict, path: tuple[str, ...], values: dict) -> None:
    for key in path:
        data = data.setdefault(key, {})
    data.update(values)
    if data["effort"] is None:
        del data["effort"]


def edit(sample: Sample, chance: random.Random) -> str:
    """One edit of the sample. Raises AssertionError when the text is not what was asked."""
    scope, role = chance.choice((None, *NAMES)), chance.choice(STEPS)
    present = [(name, own) for name, flow in sample.data.get("workflows", {}).items() for own in flow.get("agents", {})]
    if present and chance.random() < .5:
        scope, role = chance.choice(present)
    path = ("agents", role) if scope is None else ("workflows", scope, "agents", role)
    own = sample.data.get("workflows", {}).get(scope, {}).get("agents", {})
    before, gone = sample.text, (*path, "effort")
    if role in own and chance.random() < .6:
        kind, depth = "volta ao agente de todos", len(path) - 1
        parents = [sample.data, *(sample.data["workflows"], sample.data["workflows"][scope], own)]
        while depth and len(parents[depth]) == 1:
            depth -= 1
        gone = path[:depth + 1]
        sample.text = editing.drop(before, path)
        editing.without(sample.data, path)
    else:
        values = {"model": chance.choice(["claude-fable-5-2", "reasoning"]), "effort": chance.choice([None, "max"])}
        kind = "escolha com esforço" if values["effort"] else "escolha sem esforço"
        gone = None if values["effort"] else gone
        sample.text = editing.write(before, path, values)
        expected(sample.data, path, values)
    assert yaml.load(sample.text, Loader=StrictLoader) == sample.data, "valores diferentes dos pedidos"
    lost = [name for place, name in sample.comments if name in before and name not in sample.text
            and (gone is None or place[:len(gone)] != gone)]
    assert not lost, f"comentários perdidos: {lost}"
    return kind


def main(seed: int = 1, seconds: float = 20) -> int:
    chance, done, end = random.Random(seed), Counter(), time.monotonic() + seconds
    while time.monotonic() < end:
        sample = Sample(chance)
        assert yaml.load(sample.text, Loader=StrictLoader) == sample.data, sample.text
        for _ in range(chance.randint(1, 3)):
            before = sample.text
            try:
                done[edit(sample, chance)] += 1
            except (AssertionError, ValueError, yaml.YAMLError) as error:
                if str(error) != editing.BY_HAND:
                    print(f"{error}\n--- antes\n{before}\n--- depois\n{sample.text}")
                    return 1
                done["pede edição à mão"] += 1
                break
    print(f"semente {seed}: {sum(done.values())} edições. "
          + ", ".join(f"{key}: {of}" for key, of in sorted(done.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main(*(int(value) for value in sys.argv[1:])))
