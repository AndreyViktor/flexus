"""Change one agent in the text of flexus.yaml and keep every other byte, with the comments of the person."""
from __future__ import annotations

import yaml

from flexus_config.configuration import StrictLoader

NAME = "flexus.yaml"
FIELDS = ("model", "effort")
BY_HAND = f"{NAME} tem uma forma que o painel não edita. Mude o arquivo à mão."


def _find(node, key: str):
    return next((value for name, value in node.value if name.value == key), None)


def _end(node) -> int:
    """End of the last value inside a node. The mark of a block mapping or list already includes what follows it."""
    while isinstance(node, yaml.CollectionNode) and not node.flow_style and node.value:
        node = node.value[-1][1] if isinstance(node, yaml.MappingNode) else node.value[-1]
    return node.end_mark.index


def _line(text: str, index: int) -> int:
    """Start of the line after this position. A text in block ends where the next line already starts."""
    if index and text[index - 1] == "\n":
        return index
    found = text.find("\n", index)
    return len(text) if found < 0 else found + 1


def _complete(text: str) -> str:
    return text if not text or text.endswith("\n") else text + "\n"


def _walk(text: str, path: tuple[str, ...]) -> list:
    """The mappings from the root to the last key of the path that exists."""
    node, found = yaml.compose(text, Loader=StrictLoader), []
    for key in (*path, None):
        if not isinstance(node, yaml.MappingNode):
            raise ValueError(BY_HAND)
        found.append(node)
        if key is None or (node := _find(node, key)) is None:
            return found


def _block(path: tuple[str, ...], literal: str, column: int) -> str:
    """New keys, each one inside the one before it. The value stays in the line of the last one."""
    return "\n".join(f"{' ' * (column + 2 * depth)}{key}:" for depth, key in enumerate(path)) + f" {literal}\n"


def _add(text: str, node: yaml.MappingNode, path: tuple[str, ...], literal: str) -> str:
    """Add the keys of the path, which the mapping does not have, after its last one."""
    if not node.flow_style:
        end = _line(text, _end(node))
        return _complete(text[:end]) + _block(path, literal, node.start_mark.column) + text[end:]
    for key in reversed(path[1:]):
        literal = f"{{ {key}: {literal} }}"
    if not node.value:
        return f"{text[:node.start_mark.index]}{{ {path[0]}: {literal} }}{text[node.end_mark.index:]}"
    end = _end(node.value[-1][1])
    return f"{text[:end]}, {path[0]}: {literal}{text[end:]}"


def _remove(text: str, node: yaml.MappingNode, key: str) -> str:
    place = next(index for index, (name, _) in enumerate(node.value) if name.value == key)
    name, value = node.value[place]
    if not node.flow_style:
        return text[:text.rfind("\n", 0, name.start_mark.index) + 1] + text[_line(text, _end(value)):]
    if place + 1 < len(node.value):
        return text[:name.start_mark.index] + text[node.value[place + 1][0].start_mark.index:]
    start = node.value[place - 1][1].end_mark.index if place else name.start_mark.index
    if "#" in text[start:name.start_mark.index]:
        # The comment belongs to the value before this one. A comma may stay at the end of the mapping.
        start = name.start_mark.index
    return text[:start] + text[value.end_mark.index:]


def write(text: str, path: tuple[str, ...], values: dict) -> str:
    """Give the agent in this path a model, an effort or both. Without a value, the field leaves the file."""
    literal = "{ " + ", ".join(f"{key}: {value}" for key, value in values.items() if value) + " }"
    if yaml.compose(text, Loader=StrictLoader) is None:
        return _complete(text) + _block(path, literal, 0)
    nodes = _walk(text, path)
    if len(nodes) == 1:
        # A new part of the file goes after everything else, comments included.
        if nodes[0].flow_style:
            raise ValueError(BY_HAND)
        return _complete(text) + _block(path, literal, 0)
    if len(nodes) <= len(path):
        return _add(text, nodes[-1], path[len(nodes) - 1:], literal)
    for key in values:
        agent = _walk(text, path)[-1]
        if (present := _find(agent, key)) is None:
            text = _add(text, agent, (key,), values[key]) if values[key] else text
        elif values[key]:
            text = text[:present.start_mark.index] + values[key] + text[present.end_mark.index:]
        else:
            text = _remove(text, agent, key)
    return text


def drop(text: str, path: tuple[str, ...]) -> str:
    """Take out the agent in this path, with every key that would be left empty."""
    nodes = _walk(text, path)
    depth = len(path) - 1
    while depth and len(nodes[depth].value) == 1:
        depth -= 1
    text = _remove(text, nodes[depth], path[depth])
    # The Runner refuses a file without any key.
    return text if depth or len(nodes[0].value) > 1 else f"{_complete(text)}{path[0]}: {{}}\n"


def without(data: dict, path: tuple[str, ...]) -> None:
    """The same as drop, in the values of the file."""
    parents = [data]
    for key in path[:-1]:
        parents.append(parents[-1][key])
    depth = len(path) - 1
    while depth and len(parents[depth]) == 1:
        depth -= 1
    del parents[depth][path[depth]]
    if not data:
        data[path[0]] = {}
