"""Estimate the API-equivalent cost of a session from its tokens and a versioned price table.

The estimate is not a charge nor a quota. It stays apart from the cost reported by the harness.
"""
from __future__ import annotations

import datetime
import json
from pathlib import Path

from jsonschema import Draft202012Validator

TABLE = Path(__file__).resolve().parents[1] / "prices/api.json"
SCHEMA = Path(__file__).resolve().parents[1] / "schemas/prices-0.1.0.schema.json"
MILLION = 1_000_000
# Why an estimate is null, and what makes it approximate.
NO_PRICE, MISSING_DATE, MISSING_TOKENS = "no_price", "missing_date", "missing_tokens"
CONTEXT, CACHE_VALIDITY = "context", "cache_validity"
# The tokens are the incremental sum of an interrupted session, without the total of the harness.
INCREMENTAL = "incremental"
# Reported and estimated cost may differ up to this percentage before the difference is shown.
TOLERANCE = 5
CATEGORIES = ("uncached_input_tokens", "cache_write_tokens", "cache_read_tokens", "output_tokens")


def load_table(path: Path | None = None) -> dict:
    """Read and validate a price table. Two entries of one model may not share a day."""
    path = Path(path) if path is not None else TABLE
    try:
        table = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Tabela de preços ilegível em {path}: {exc}.") from exc
    validator = Draft202012Validator(json.loads(SCHEMA.read_text(encoding="utf-8")))
    error = next(iter(sorted(validator.iter_errors(table), key=lambda error: list(error.absolute_path))), None)
    if error is not None:
        place = "/".join(map(str, error.absolute_path)) or "raiz"
        raise ValueError(f"Tabela de preços inválida em {path}, {place}: {error.message}.")
    periods: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for entry in table["entries"]:
        start, end = entry["valid_from"], entry.get("valid_until", "9999-12-31")
        if end <= start:
            raise ValueError(f"Vigência vazia de {entry['model']} em {path}: {start} a {end}.")
        for other_start, other_end in periods.setdefault((entry["provider"], entry["model"]), []):
            if start < other_end and other_start < end:
                raise ValueError(f"Vigências sobrepostas de {entry['model']} em {path}: {start} e {other_start}.")
        periods[(entry["provider"], entry["model"])].append((start, end))
    return table


def _entry(table: dict, model: str, day: str) -> dict | None:
    return next((entry for entry in table["entries"] if entry["model"] == model
                 and entry["valid_from"] <= day < entry.get("valid_until", "9999-12-31")), None)


def _prices(entry: dict, input_tokens: int) -> dict:
    """Prices of the highest tier that the input of one response exceeds, or the base ones."""
    prices = entry["prices"]
    for tier in sorted(entry.get("context_tiers", ()), key=lambda tier: tier["above_input_tokens"]):
        if input_tokens > tier["above_input_tokens"]:
            prices = tier["prices"]
    return prices


def _cost(prices: dict, tokens: dict, write_5m: int, write_1h: int) -> float:
    return (tokens["uncached_input_tokens"] * prices["input"] + write_5m * prices["cache_write_5m"]
            + write_1h * prices["cache_write_1h"] + tokens["cache_read_tokens"] * prices["cache_read"]
            + tokens["output_tokens"] * prices["output"]) / MILLION


def estimate(record: dict, table: dict) -> dict:
    """Cost of a normalized record: {usd, prices, approximate, reason}. Any missing price or token makes usd null."""
    result = {"usd": None, "prices": table["version"], "approximate": [], "reason": None}
    stamp = record.get("started_at") or record.get("ended_at")
    if not stamp:
        return {**result, "reason": MISSING_DATE}
    day = datetime.datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).date().isoformat()
    models = record.get("models")
    if not isinstance(models, dict) or not models or any(
            not isinstance(tokens, dict) or any(type(tokens.get(key)) is not int for key in CATEGORIES)
            for tokens in models.values()):
        return {**result, "reason": MISSING_TOKENS}
    entries = {model: _entry(table, model, day) for model in models}
    if None in entries.values():
        return {**result, "reason": NO_PRICE}
    approximate = {INCREMENTAL} if record.get("partial") is True else set()
    writers = [model for model, tokens in models.items() if tokens["cache_write_tokens"]]
    split = (record.get("cache_write_5m_tokens"), record.get("cache_write_1h_tokens"))
    exact_split = (len(writers) == 1 and all(type(value) is int for value in split)
                   and sum(split) == models[writers[0]]["cache_write_tokens"])
    if writers and not exact_split:
        approximate.add(CACHE_VALIDITY)
    responses = record.get("responses")
    total = 0.0
    for model, tokens in models.items():
        entry = entries[model]
        write_5m, write_1h = (split if exact_split and model == writers[0] else (0, tokens["cache_write_tokens"]))
        own = [response for response in responses or () if response[0] == model]
        # A response without its final output count cannot be priced alone, so the base prices apply.
        matches = isinstance(responses, list) and all(type(response[4]) is int for response in own) and all(
            sum(response[index + 1] for response in own) == tokens[key] for index, key in enumerate(CATEGORIES))
        if not entry.get("context_tiers") or not matches:
            if entry.get("context_tiers"):
                approximate.add(CONTEXT)
            total += _cost(entry["prices"], tokens, write_5m, write_1h)
            continue
        for _, uncached, write, read, output in own:
            ratio = write / tokens["cache_write_tokens"] if tokens["cache_write_tokens"] else 0
            total += _cost(_prices(entry, uncached + write + read),
                           {"uncached_input_tokens": uncached, "cache_read_tokens": read, "output_tokens": output},
                           write_5m * ratio, write_1h * ratio)
    return {**result, "usd": round(total, 6), "approximate": sorted(approximate)}


def difference(reported: float | None, estimated: float | None) -> float | None:
    """Percentage of the reported cost above the estimate, with one decimal, or None within TOLERANCE or without both."""
    if type(reported) not in (int, float) or type(estimated) not in (int, float) or not estimated:
        return None
    percent = round((reported - estimated) / estimated * 100, 1)
    return percent if abs(percent) > TOLERANCE else None
