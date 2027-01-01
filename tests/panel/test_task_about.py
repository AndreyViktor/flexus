"""The icon beside a task title: its button names the task and points at the text with the sentence, milestone and dependencies."""
from __future__ import annotations

import unittest

from page_case import draw

TASK = {"id": "T112", "title": "Gates em lista", "about": {
    "summary": "Mostra os gates em lista.", "milestones": ["G · Resiliência"], "dependencies": ["T106", "T107"]}}


class TaskAboutTest(unittest.TestCase):
    def test_the_button_points_at_the_text_of_the_task(self):
        # T112 C6: botão com nome acessível e aria-describedby para o texto da tarefa.
        [found] = draw("about.js", ["about", TASK])
        button, = [item for item in found["nodes"] if item["tag"] == "button"]
        self.assertIn("aria-describedby", button)
        described, = [item for item in found["nodes"] if item.get("id") == button["aria-describedby"]]
        for expected in ("Mostra os gates em lista.", "G · Resiliência", "T106", "T107"):
            with self.subTest(expected=expected):
                self.assertIn(expected, described["text"])


if __name__ == "__main__":
    unittest.main()
