"""End-to-end tests for the example questions listed in README.md.

Run directly:

    PYTHONPATH=src python3 tests/test_readme_use_cases.py

Or with unittest discovery:

    PYTHONPATH=src python3 -m unittest tests.test_readme_use_cases
"""

import unittest
from datetime import date

from cashflo_nlp_sql.ambiguity import AmbiguityMode
from cashflo_nlp_sql.query_executor import execute_generated_sql
from cashflo_nlp_sql.sql_generator import generate_sql, load_semantic_layer


class ReadmeUseCaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.semantic_layer = load_semantic_layer()
        cls.today = date(2024, 7, 15)

    def run_question(self, question: str, ambiguity_mode: AmbiguityMode = AmbiguityMode.ASK):
        generated = generate_sql(
            question,
            self.semantic_layer,
            today=self.today,
            ambiguity_mode=ambiguity_mode,
        )
        if generated.ambiguity_message:
            return generated, None
        return generated, execute_generated_sql(generated, question)

    def test_simple_invoice_count_last_month(self) -> None:
        generated, result = self.run_question("How many invoices were raised last month?")

        self.assertIn("COUNT(invoices.id) AS invoice_count", generated.sql)
        self.assertEqual(generated.parameters, ("2024-06-01", "2024-07-01"))
        self.assertEqual(result.status, "success")
        self.assertEqual(result.columns, ("invoice_count",))

    def test_simple_watchlist_vendors(self) -> None:
        generated, result = self.run_question("List all vendors on the watchlist.")

        self.assertIn("FROM vendors", generated.sql)
        self.assertIn("LIMIT 100", generated.sql)
        self.assertEqual(result.status, "success")
        self.assertEqual(result.row_count, 2)

    def test_join_overdue_invoices_by_vendor(self) -> None:
        generated, result = self.run_question(
            "Which vendors have overdue invoices greater than INR 1,00,000?"
        )

        self.assertIn("JOIN vendors ON invoices.vendor_id = vendors.id", generated.sql)
        self.assertIn("GROUP BY vendors.id, vendors.name", generated.sql)
        self.assertEqual(result.status, "success")
        self.assertEqual(result.columns, ("name", "overdue_invoice_value"))

    def test_join_invoices_for_engineering_department(self) -> None:
        generated, result = self.run_question(
            "Show me all invoices for the Engineering department."
        )

        self.assertIn("JOIN purchase_orders ON invoices.po_id = purchase_orders.id", generated.sql)
        self.assertIn(
            "JOIN departments ON purchase_orders.department_id = departments.id",
            generated.sql,
        )
        self.assertEqual(result.status, "success")
        self.assertIn("department_name", result.columns)

    def test_aggregation_total_outstanding(self) -> None:
        generated, result = self.run_question("What is the total outstanding amount across all vendors?")

        self.assertIn("SUM(invoices.grand_total) AS outstanding", generated.sql)
        self.assertIn("invoices.status IN", generated.sql)
        self.assertEqual(result.status, "success")
        self.assertEqual(result.columns, ("outstanding",))

    def test_aggregation_product_highest_invoiced_value(self) -> None:
        generated, result = self.run_question("Which product has the highest total invoiced value?")

        self.assertIn("FROM invoice_line_items", generated.sql)
        self.assertIn("JOIN products ON invoice_line_items.product_id = products.id", generated.sql)
        self.assertIn("ORDER BY total_product_invoiced_value DESC", generated.sql)
        self.assertEqual(result.status, "success")
        self.assertEqual(result.row_count, 1)

    def test_window_rank_vendors_by_invoice_value(self) -> None:
        generated, result = self.run_question("Rank vendors by total invoice value.")

        self.assertIn("RANK() OVER", generated.sql)
        self.assertEqual(result.status, "success")
        self.assertIn("vendor_rank", result.columns)

    def test_window_running_payment_total_by_vendor(self) -> None:
        generated, result = self.run_question(
            "For each vendor, show the running total of payments received."
        )

        self.assertIn("SUM(payments.amount) OVER", generated.sql)
        self.assertEqual(result.status, "success")
        self.assertIn("running_payment_total", result.columns)

    def test_window_previous_invoice_amount_by_vendor(self) -> None:
        generated, result = self.run_question(
            "Show each invoice alongside the previous invoice amount for the same vendor."
        )

        self.assertIn("LAG(invoices.grand_total) OVER", generated.sql)
        self.assertEqual(result.status, "success")
        self.assertIn("previous_invoice_amount", result.columns)

    def test_synonym_revenue_last_quarter(self) -> None:
        generated, result = self.run_question("What was our revenue last quarter?")

        self.assertIn("SUM(invoices.grand_total) AS revenue", generated.sql)
        self.assertIn("invoices.status = 'paid'", generated.sql)
        self.assertEqual(generated.parameters, ("2024-04-01", "2024-07-01"))
        self.assertEqual(result.status, "success")

    def test_synonym_unpaid_bills(self) -> None:
        generated, result = self.run_question("Show me all unpaid bills.")

        self.assertIn("FROM invoices", generated.sql)
        self.assertIn("invoices.status IN", generated.sql)
        self.assertEqual(result.status, "success")
        self.assertIn("status", result.columns)

    def test_ambiguous_top_vendors_asks_for_clarification(self) -> None:
        generated, result = self.run_question("Who are our top 5 vendors?")

        self.assertIsNone(result)
        self.assertEqual(generated.sql, "")
        self.assertEqual(
            generated.ambiguity_message,
            "Do you mean top vendors by total invoice value, invoice count, vendor rating, or payment volume?",
        )

    def test_ambiguous_top_vendors_can_assume_default(self) -> None:
        generated, result = self.run_question(
            "Who are our top 5 vendors?",
            ambiguity_mode=AmbiguityMode.ASSUME_DEFAULT,
        )

        self.assertIn("ORDER BY total_invoice_value DESC", generated.sql)
        self.assertIn("LIMIT 5", generated.sql)
        self.assertEqual(result.status, "success")
        self.assertEqual(result.row_count, 5)

    def test_temporal_compare_invoice_volume_this_quarter_vs_last_quarter(self) -> None:
        generated, result = self.run_question(
            "Compare this quarter's invoice volume with last quarter."
        )

        self.assertIn("UNION ALL", generated.sql)
        self.assertEqual(
            generated.parameters,
            ("2024-07-01", "2024-10-01", "2024-04-01", "2024-07-01"),
        )
        self.assertEqual(result.status, "success")
        self.assertEqual(result.row_count, 2)
        self.assertEqual(result.columns, ("period", "invoice_count"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
