import tempfile
import unittest
from pathlib import Path

from cashflo_nlp_sql.ambiguity import AmbiguityMode
from cashflo_nlp_sql.query_executor import (
    QueryExecutionResult,
    answer_question,
    execute_validated_sql,
    format_result_table,
)


class QueryExecutorTests(unittest.TestCase):
    def test_executes_only_validated_sql(self) -> None:
        result = execute_validated_sql(
            "SELECT COUNT(invoices.id) AS invoice_count FROM invoices"
        )

        self.assertEqual(result.status, "success")
        self.assertEqual(result.columns, ("invoice_count",))
        self.assertEqual(result.rows[0][0], 101)
        self.assertEqual(result.row_count, 1)

    def test_validation_failure_prevents_execution(self) -> None:
        result = execute_validated_sql("DELETE FROM invoices")

        self.assertEqual(result.status, "validation_failed")
        self.assertEqual(result.rows, ())
        self.assertTrue(result.validation_errors)

    def test_answer_question_returns_clarification_for_ambiguous_question(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            result = answer_question(
                "Who are our top 5 vendors?",
                cache_path=Path(tmp_dir) / "query_cache.db",
            )

        self.assertEqual(result.status, "clarification_required")
        self.assertIn("total invoice value", result.ambiguity_message)

    def test_answer_question_can_execute_with_default_assumption(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            result = answer_question(
                "Who are our top 5 vendors?",
                ambiguity_mode=AmbiguityMode.ASSUME_DEFAULT,
                cache_path=Path(tmp_dir) / "query_cache.db",
            )

        self.assertEqual(result.status, "success")
        self.assertEqual(result.row_count, 5)
        self.assertEqual(result.columns, ("name", "total_invoice_value"))
        self.assertIn("highest total invoice value", result.assumption)
        self.assertIn("ranking vendors by their total invoice value", result.explanation)
        self.assertIn("I connected the data using invoices to their vendors.", result.explanation)
        self.assertIn("I calculated total invoice value.", result.explanation)
        self.assertNotIn("LLM/fallback", result.explanation)

    def test_format_result_table(self) -> None:
        result = QueryExecutionResult(
            sql="SELECT 1 AS value",
            columns=("value",),
            rows=((1,),),
            row_count=1,
            status="success",
            explanation="Test explanation.",
        )

        output = format_result_table(result)

        self.assertIn("Status: success", output)
        self.assertIn("Row count: 1", output)
        self.assertIn("SQL:", output)
        self.assertIn("value", output)
        self.assertIn("1", output)


if __name__ == "__main__":
    unittest.main()
