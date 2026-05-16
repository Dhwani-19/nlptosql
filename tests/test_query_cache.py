import tempfile
import unittest
from pathlib import Path

from cashflo_nlp_sql.query_cache import (
    lookup_cached_query,
    normalize_question_for_cache,
    store_cached_query,
)
from cashflo_nlp_sql.query_executor import answer_question


class QueryCacheTests(unittest.TestCase):
    def test_normalizes_question_synonyms(self) -> None:
        self.assertEqual(
            normalize_question_for_cache("Show unpaid bills!"),
            "show unpaid invoices",
        )

    def test_exact_cache_hit_reuses_valid_sql(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            cache_path = Path(tmp_dir) / "query_cache.db"
            question = "List all vendors on the watchlist."
            sql = (
                "SELECT vendors.id, vendors.name "
                "FROM vendors "
                "WHERE vendors.is_watchlist = ? "
                "LIMIT 100"
            )
            store_cached_query(question, sql, (1,), "Cached explanation.", cache_path)

            result = lookup_cached_query(question, cache_path)

        self.assertEqual(result.hit_type, "exact")
        self.assertEqual(result.entry.sql, sql)
        self.assertEqual(result.entry.parameters, (1,))

    def test_intent_cache_hit_reuses_equivalent_question(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            cache_path = Path(tmp_dir) / "query_cache.db"
            sql = (
                "SELECT invoices.invoice_number "
                "FROM invoices "
                "WHERE invoices.status IN (?, ?, ?, ?, ?) "
                "ORDER BY invoices.invoice_date DESC "
                "LIMIT 100"
            )
            store_cached_query(
                "Show me all unpaid bills.",
                sql,
                ("received", "validated", "approved", "on_hold", "partially_paid"),
                "Cached explanation.",
                cache_path,
            )

            result = lookup_cached_query("Show me all unpaid invoices.", cache_path)

        self.assertIn(result.hit_type, {"exact", "intent", "similar"})
        self.assertIsNotNone(result.entry)

    def test_answer_question_stores_and_reuses_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            cache_path = Path(tmp_dir) / "query_cache.db"

            first = answer_question(
                "List all vendors on the watchlist.",
                cache_path=cache_path,
            )
            second = answer_question(
                "List all vendors on the watchlist.",
                cache_path=cache_path,
            )

        self.assertEqual(first.status, "success")
        self.assertEqual(first.cache_status, "miss")
        self.assertEqual(second.status, "success")
        self.assertEqual(second.cache_status, "exact")


if __name__ == "__main__":
    unittest.main()
