"""Problems that the reviews found, with their text, and whether the first review is getting better."""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import re

from runner.delivery.roles import HANDOFFS, REVIEWERS

RECENT = 5
NOTE = "note"
SEVERITIES = ("high", "medium", "low")
FIELDS = ("problem", "cause", "correction", "severity", "category", "origin", "file", "criterion")
REVIEW = re.compile(rf"(\d+)-({'|'.join(REVIEWERS)})\.json")


def findings(project: Path) -> list[dict]:
    """Findings of the versioned reviews. A first format has no severity, and an unreadable file is left out."""
    found = []
    for path in sorted((project / HANDOFFS).glob("T[0-9][0-9][0-9]/*.json")):
        if not (name := REVIEW.fullmatch(path.name)):
            continue
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
            for item in document["findings"]:
                found.append({"task": path.parent.name, "number": int(name[1]), "role": name[2],
                              **{key: item.get(key) for key in FIELDS}})
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    return found


def _approval(tasks: dict, names: list[str]) -> dict:
    return {"approved": sum(tasks[name]["first_review_approved"] for name in names), "tasks": len(names)}


def quality(tasks: dict, order: list[str], found: list[dict]) -> dict:
    """Tasks have the values of the report, and the order is the one in which they ran.

    A note asks for nothing, so it does not count as a problem.
    """
    reviewed = [name for name in order if tasks[name]["first_review_approved"] is not None]
    problems = [item for item in found if item["severity"] != NOTE]
    place = {name: index for index, name in enumerate(order)}
    rank = {name: index for index, name in enumerate(SEVERITIES)}
    problems.sort(key=lambda item: (-place.get(item["task"], -1), rank.get(item["severity"], len(rank)),
                                    -item["number"]))
    return {"first_review": _approval(tasks, reviewed), "recent": _approval(tasks, reviewed[-RECENT:]),
            "before": _approval(tasks, reviewed[:-RECENT]),
            "corrections": sum(tasks[name]["corrections"] for name in order),
            "tasks": [{"task": name, **{key: tasks[name][key] for key in ("first_review_approved", "corrections")},
                       "problems": sum(item["task"] == name for item in problems)} for name in reversed(order)],
            "problems": len(problems), "notes": len(found) - len(problems), "findings": problems,
            **{key: dict(Counter(item[key] for item in problems)) for key in ("category", "origin", "severity")}}
