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


FIXTURE = Path(__file__).resolve().parent / "fixtures/2026-12-11-opus.json"
TOKENS = {"uncached_input_tokens": 100, "cache_write_tokens": 0, "cache_read_tokens": 1000, "output_tokens": 10}
TIER = {"input": 8, "cache_write_5m": 10, "cache_write_1h": 16, "cache_read": 0.4, "output": 40}


def table(*entries):
    return {"version": "teste-2", "currency_unit": "per_million_tokens", "entries": list(entries)}


def record(models, responses=None, **values):
    return {"started_at": "2026-12-14T10:00:00Z", "ended_at": None, "models": models, "responses": responses,
            "cache_write_5m_tokens": None, "cache_write_1h_tokens": None, **values}


class LoadTableValidationTests(LoadTableTests):
    def test_repository_table_and_tiers_load(self):
        from runner import prices

        self.assertTrue(prices.load_table()["version"])
        tiered = {**entry(), "context_tiers": [{"above_input_tokens": 1000, "prices": TIER}]}
        self.assertIsNotNone(prices.load_table(self.table(tiered)))

    def test_open_entry_after_another_open_one_is_refused(self):
        from runner import prices

        with self.assertRaisesRegex(ValueError, "claude-test-1"):
            prices.load_table(self.table(entry(valid_from="2026-01-01"), entry(valid_from="2026-06-01")))

    def test_invalid_tables_are_refused(self):
        from runner import prices

        cases = [{**entry(), "prices": {key: value for key, value in PRICES.items() if key != missing}}
                 for missing in PRICES]
        cases += [{**entry(), "prices": {**PRICES, "output": -1}}, {**entry(), "source": "guess"},
                  {**entry(), "context_tiers": [{"prices": TIER}]}]
        for case in cases:
            with self.subTest(case=case), self.assertRaisesRegex(ValueError, "Tabela de preços inválida"):
                prices.load_table(self.table(case))
        path = self.directory / "sem-versão.json"
        path.write_text(json.dumps({"currency_unit": "per_million_tokens", "entries": []}))
        with self.assertRaisesRegex(ValueError, "version"):
            prices.load_table(path)


class EstimateTests(unittest.TestCase):
    def test_the_eight_opus_sessions_of_the_report_are_reproduced(self):
        from runner import prices

        table = prices.load_table()
        sessions = json.loads(FIXTURE.read_text(encoding="utf-8"))["sessions"]
        self.assertEqual(len(sessions), 8)
        for session in sessions:
            with self.subTest(task=session["task"], role=session["role"]):
                result = prices.estimate(session, table)
                self.assertEqual(result["approximate"], [])
                self.assertAlmostEqual(result["usd"], session["cost_usd"], delta=0.001)

    def test_null_cost_has_a_reason(self):
        from runner import prices

        priced = table(entry(model="claude-test-1"))
        cases = [(record({"outro": TOKENS}), "no_price"),
                 (record({"claude-test-1": TOKENS}, started_at="2025-12-31T23:00:00Z"), "no_price"),
                 (record({"claude-test-1": TOKENS}, started_at=None), "missing_date"),
                 (record(None), "missing_tokens"),
                 (record({"claude-test-1": TOKENS, "outro": TOKENS}), "no_price")]
        cases += [(record({"claude-test-1": {key: value for key, value in TOKENS.items() if key != missing}}),
                   "missing_tokens") for missing in TOKENS]
        for case, reason in cases:
            with self.subTest(case=case):
                self.assertEqual(prices.estimate(case, priced),
                                 {"usd": None, "prices": "teste-2", "approximate": [], "reason": reason})
        ended = prices.estimate(record({"claude-test-1": TOKENS}, started_at=None, ended_at="2026-02-01T00:00:00Z"),
                                priced)
        self.assertIsNotNone(ended["usd"])

    def test_context_tier_uses_each_response(self):
        from runner import prices

        tiered = table({**entry(), "context_tiers": [{"above_input_tokens": 1000, "prices": TIER}]})
        small = ["claude-test-1", 100, 0, 500, 10]
        large = ["claude-test-1", 200, 0, 1000, 20]
        below = {"uncached_input_tokens": 200, "cache_write_tokens": 0, "cache_read_tokens": 1000, "output_tokens": 20}
        # Base: 200 * 4 + 1000 * 0.2 + 20 * 20 = 1400 per million.
        self.assertEqual(prices.estimate(record({"claude-test-1": below}, [small, small]), tiered),
                         {"usd": 0.0014, "prices": "teste-2", "approximate": [], "reason": None})
        both = {"uncached_input_tokens": 300, "cache_write_tokens": 0, "cache_read_tokens": 1500, "output_tokens": 30}
        # 100 * 4 + 500 * 0.2 + 10 * 20 = 700 at base, 200 * 8 + 1000 * 0.4 + 20 * 40 = 2800 in the tier.
        self.assertEqual(prices.estimate(record({"claude-test-1": both}, [small, large]), tiered)["usd"], 0.0035)
        # Base for the whole session: 300 * 4 + 1500 * 0.2 + 30 * 20 = 2100.
        for responses in (None, [small, small]):
            with self.subTest(responses=responses):
                self.assertEqual(prices.estimate(record({"claude-test-1": both}, responses), tiered),
                                 {"usd": 0.0021, "prices": "teste-2", "approximate": ["context"], "reason": None})
        plain = prices.estimate(record({"claude-test-1": both}), table(entry()))
        self.assertEqual((plain["usd"], plain["approximate"]), (0.0021, []))
