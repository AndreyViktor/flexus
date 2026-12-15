"""Check that the versioned price table is validated when loaded and refuses overlapping validity."""
import json
from pathlib import Path
import tempfile
import unittest


PRICES = {"input": 4, "cache_write_5m": 5, "cache_write_1h": 8, "cache_read": 0.2, "output": 20}


def entry(valid_from="2026-01-01", valid_until=None, model="claude-test-1"):
    """One table entry for the test model, with a validity period."""
    result = {"provider": "anthropic", "model": model, "valid_from": valid_from, "currency": "USD",
              "source": "inferred", "basis": "teste", "prices": PRICES}
    if valid_until is not None:
        result["valid_until"] = valid_until
    return result


class LoadTableTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)

    def table(self, *entries):
        path = self.directory / "api.json"
        path.write_text(json.dumps({"version": "2026-12-15", "currency_unit": "per_million_tokens",
                                    "entries": list(entries)}))
        return path

    def test_a_table_with_one_entry_per_period_loads(self):
        from runner import prices

        path = self.table(entry(valid_from="2026-01-01", valid_until="2026-06-01"), entry(valid_from="2026-06-01"))
        self.assertIsNotNone(prices.load_table(path))

    def test_overlapping_validity_of_one_model_is_refused(self):
        from runner import prices

        path = self.table(entry(valid_from="2026-01-01", valid_until="2026-06-01"), entry(valid_from="2026-05-01"))
        with self.assertRaisesRegex(ValueError, "claude-test-1"):
            prices.load_table(path)
