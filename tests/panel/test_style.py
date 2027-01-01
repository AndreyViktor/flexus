"""The colors of the panel live in style.css, in both themes, and their texts stay readable."""
from __future__ import annotations

import re
import unittest

from panel_case import ROOT

STATIC = ROOT / "panel/static"
NEW = {"mute", "good-text", "warning-text", "critical-text", "accent-text", "heat-low", "heat-high",
       *(f"heat-{level}" for level in range(1, 7))}


def themes() -> list[dict]:
    """The colors of the light theme and of the dark one, which keeps what it does not change."""
    blocks = re.findall(r":root(?:\[data-theme=dark\])? \{(.*?)\}", (STATIC / "style.css").read_text(encoding="utf-8"), re.DOTALL)
    light, dark = (dict(re.findall(r"--([\w-]+): (#[0-9a-f]+);", block)) for block in blocks)
    return [light, {**light, **dark}]


def alone(start: str, end: str) -> set[str]:
    """The classes that a part of style.css styles by themselves, so the rule reaches every element with them."""
    part = (STATIC / "style.css").read_text(encoding="utf-8").split(start)[1].split(end)[0]
    rules = re.findall(r"^([^\s/@{}][^{}]*)\{", part, re.MULTILINE)
    return {name.strip() for rule in rules for name in rule.split(",") if re.fullmatch(r"\s*\.[\w-]+\s*", name)}


def luminance(color: str) -> float:
    digits = color[1:] if len(color) == 7 else "".join(digit * 2 for digit in color[1:])
    values = (int(digits[index:index + 2], 16) / 255 for index in (0, 2, 4))
    red, green, blue = (value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4 for value in values)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(first: str, second: str) -> float:
    high, low = sorted((luminance(first), luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


class StyleTest(unittest.TestCase):
    def test_the_green_of_the_panel_is_the_lighter_one_in_both_themes(self):
        # T106 C6.
        light, dark = themes()
        self.assertEqual((light["good"], light["good-text"], dark["good"], dark["good-text"]),
                         ("#4fb56a", "#28763d", "#5cc474", "#93dba4"))

    def test_both_themes_define_the_new_colors(self):
        dark = (STATIC / "style.css").read_text(encoding="utf-8").split(":root[data-theme=dark]")[1].split("}")[0]
        for theme in (themes()[0], dict(re.findall(r"--([\w-]+): (#[0-9a-f]+);", dark))):
            self.assertEqual(NEW - set(theme), set())

    def test_texts_have_contrast_in_both_themes(self):
        for theme in themes():
            pairs = [(text, ground) for text in ("ink", "soft", "good-text", "warning-text", "critical-text",
                                                 "accent-text") for ground in ("card", "bg", "hover")]
            # Each level of the heat map writes over its ground with the color that style.css gives it.
            levels = re.findall(r"\.level-(\d) \{ background: var\(--(heat-\d)\); color: var\(--([\w-]+)\); \}",
                                (STATIC / "style.css").read_text(encoding="utf-8"))
            self.assertEqual([(level, ground) for level, ground, _ in levels],
                             [(str(level), f"heat-{level}") for level in range(1, 7)])
            pairs += [(text, ground) for _, ground, text in levels]
            for text, ground in pairs:
                with self.subTest(text=text, ground=ground, color=theme[text]):
                    self.assertGreaterEqual(contrast(theme[text], theme[ground]), 4.5)

    def test_marks_of_the_charts_have_contrast_in_both_themes(self):
        for theme in themes():
            for mark in ("single", "mute"):
                with self.subTest(mark=mark, color=theme[mark]):
                    self.assertGreaterEqual(contrast(theme[mark], theme["card"]), 3)

    def test_the_diagram_shares_no_class_with_the_charts(self):
        diagram = alone("/* Diagram of a task", "/* A link that opens")
        charts = alone("/* Charts */", "/* Workflows */")
        self.assertIn(".boxes", diagram)
        self.assertIn(".bar", charts)
        self.assertEqual(diagram & charts, set())

    def test_the_gate_list_has_a_height_limit_and_scrolls_by_itself(self):
        # T112 C1: a lista de gates tem altura máxima e rola sem mudar o resto da página.
        rule = re.search(r"\.gates \{([^}]*)\}", (STATIC / "style.css").read_text(encoding="utf-8"))
        self.assertIsNotNone(rule, ".gates sem regra própria")
        self.assertIn("max-height", rule[1])
        self.assertRegex(rule[1], r"overflow-y:\s*auto")

    def test_the_menu_inside_a_screen_scrolls_by_itself(self):
        # T121 C6: em tela estreita, o menu interno rola sem alargar a página, e os itens não encolhem nem quebram.
        style = (STATIC / "style.css").read_text(encoding="utf-8")
        self.assertRegex(re.search(r"\.submenu \{([^}]*)\}", style)[1], r"overflow-x:\s*auto")
        item = re.search(r"\.submenu a \{([^}]*)\}", style)[1]
        self.assertRegex(item, r"flex:\s*none")
        self.assertRegex(item, r"white-space:\s*nowrap")

    def test_no_script_has_a_color_of_its_own(self):
        color = re.compile(r"#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b(?![\w-])|\b(?:rgb|hsl)a?\(")
        found = {path.name: color.findall(path.read_text(encoding="utf-8")) for path in STATIC.rglob("*.js")}
        self.assertEqual({name: items for name, items in found.items() if items}, {})


if __name__ == "__main__":
    unittest.main()
