import sqlite3
import unittest
from datetime import date

from cashflo_nlp_sql.database import DEFAULT_DB_PATH
from cashflo_nlp_sql.ambiguity import AmbiguityMode
from cashflo_nlp_sql.sql_generator import generate_sql, load_semantic_layer


class SqlGeneratorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.semantic_layer = load_semantic_layer()

    def test_generates_simple_count_query(self) -> None:
        generated = generate_sql(
            "How many invoices were raised last month?",
            self.semantic_layer,
            today=date(2024, 7, 15),
        )

        self.assertIn("COUNT(invoices.id) AS invoice_count", generated.sql)
        self.assertIn("invoices.invoice_date >= ?", generated.sql)
        self.assertEqual(generated.parameters, ("2024-06-01", "2024-07-01"))
        self.assert_query_executes(generated.sql, generated.parameters)

    def test_generates_watchlist_vendor_query(self) -> None:
        generated = generate_sql("List all vendors on the watchlist.", self.semantic_layer)

        self.assertIn("FROM vendors", generated.sql)
        self.assertIn("vendors.is_watchlist = ?", generated.sql)
        self.assertEqual(generated.parameters, (1,))
        self.assert_query_executes(generated.sql, generated.parameters)

    def test_generates_join_query_for_engineering_invoices(self) -> None:
        generated = generate_sql(
            "Show me all invoices for the Engineering department.",
            self.semantic_layer,
        )

        self.assertIn("JOIN purchase_orders ON invoices.po_id = purchase_orders.id", generated.sql)
        self.assertIn(
            "JOIN departments ON purchase_orders.department_id = departments.id",
            generated.sql,
        )
        self.assertEqual(generated.parameters, ("Engineering",))
        self.assert_query_executes(generated.sql, generated.parameters)

    def test_generates_aggregation_with_filters_and_grouping(self) -> None:
        generated = generate_sql(
            "Which vendors have overdue invoices greater than INR 1,00,000?",
            self.semantic_layer,
            today=date(2024, 7, 15),
        )

        self.assertIn("SUM(invoices.grand_total) AS overdue_invoice_value", generated.sql)
        self.assertIn("GROUP BY vendors.id, vendors.name", generated.sql)
        self.assertIn("HAVING SUM(invoices.grand_total) > ?", generated.sql)
        self.assertEqual(generated.parameters, ("2024-07-15", "paid", 100000))
        self.assert_query_executes(generated.sql, generated.parameters)

    def test_generates_revenue_metric_query(self) -> None:
        generated = generate_sql(
            "What was our revenue last quarter?",
            self.semantic_layer,
            today=date(2024, 7, 15),
        )

        self.assertIn("SUM(invoices.grand_total) AS revenue", generated.sql)
        self.assertIn("invoices.status = 'paid'", generated.sql)
        self.assertEqual(generated.parameters, ("2024-04-01", "2024-07-01"))
        self.assert_query_executes(generated.sql, generated.parameters)

    def test_generates_unpaid_bills_query(self) -> None:
        generated = generate_sql("Show me all unpaid bills.", self.semantic_layer)

        self.assertIn("FROM invoices", generated.sql)
        self.assertIn("invoices.status IN", generated.sql)
        self.assertEqual(
            generated.parameters,
            ("received", "validated", "approved", "on_hold", "partially_paid"),
        )
        self.assert_query_executes(generated.sql, generated.parameters)

    def test_generates_ranking_query(self) -> None:
        generated = generate_sql("Rank vendors by total invoice value.", self.semantic_layer)

        self.assertIn("RANK() OVER", generated.sql)
        self.assertIn("GROUP BY vendors.id, vendors.name", generated.sql)
        self.assert_query_executes(generated.sql, generated.parameters)

    def test_generates_running_total_query(self) -> None:
        generated = generate_sql(
            "For each vendor, show the running total of payments received.",
            self.semantic_layer,
        )

        self.assertIn("SUM(payments.amount) OVER", generated.sql)
        self.assertIn("PARTITION BY vendors.id", generated.sql)
        self.assert_query_executes(generated.sql, generated.parameters)

    def test_generates_lag_query(self) -> None:
        generated = generate_sql(
            "Show each invoice alongside the previous invoice amount for the same vendor.",
            self.semantic_layer,
        )

        self.assertIn("LAG(invoices.grand_total) OVER", generated.sql)
        self.assertIn("previous_invoice_amount", generated.sql)
        self.assert_query_executes(generated.sql, generated.parameters)

    def test_ambiguous_question_returns_clarification_instead_of_sql(self) -> None:
        generated = generate_sql("Who are our top 5 vendors?", self.semantic_layer)

        self.assertEqual(generated.sql, "")
        self.assertEqual(
            generated.ambiguity_message,
            "Do you mean top vendors by total invoice value, invoice count, vendor rating, or payment volume?",
        )

    def test_ambiguous_question_can_use_default_assumption(self) -> None:
        generated = generate_sql(
            "Who are our top 5 vendors?",
            self.semantic_layer,
            ambiguity_mode=AmbiguityMode.ASSUME_DEFAULT,
        )

        self.assertIn("SUM(invoices.grand_total) AS total_invoice_value", generated.sql)
        self.assertIn("LIMIT 5", generated.sql)
        self.assertEqual(
            generated.assumption,
            'I assumed "top vendors" means vendors with the highest total invoice value.',
        )
        self.assert_query_executes(generated.sql, generated.parameters)

    def test_clarified_top_vendors_by_invoice_count(self) -> None:
        generated = generate_sql(
            "Who are our top 5 vendors by invoice count",
            self.semantic_layer,
            ambiguity_mode=AmbiguityMode.ASSUME_DEFAULT,
        )

        self.assertIn("COUNT(invoices.id) AS invoice_count", generated.sql)
        self.assertIn("LIMIT 5", generated.sql)
        self.assert_query_executes(generated.sql, generated.parameters)

    def test_clarified_top_vendors_by_payment_amount(self) -> None:
        generated = generate_sql(
            "Who are our top 5 vendors by payment amount",
            self.semantic_layer,
            ambiguity_mode=AmbiguityMode.ASSUME_DEFAULT,
        )

        self.assertIn("SUM(payments.amount) AS payment_amount", generated.sql)
        self.assertIn("LIMIT 5", generated.sql)
        self.assert_query_executes(generated.sql, generated.parameters)

    def test_clarified_top_vendors_by_vendor_rating(self) -> None:
        generated = generate_sql(
            "Who are our top 5 vendors by vendor rating",
            self.semantic_layer,
            ambiguity_mode=AmbiguityMode.ASSUME_DEFAULT,
        )

        self.assertIn("vendors.rating AS vendor_rating", generated.sql)
        self.assertIn("LIMIT 5", generated.sql)
        self.assert_query_executes(generated.sql, generated.parameters)

    def assert_query_executes(self, sql: str, parameters: tuple[object, ...]) -> None:
        with sqlite3.connect(DEFAULT_DB_PATH) as connection:
            connection.execute(sql, parameters).fetchmany(3)


if __name__ == "__main__":
    unittest.main()
