import unittest
from decimal import Decimal

from cashflo_nlp_sql.nlu import parse_question


class NaturalLanguageUnderstandingTests(unittest.TestCase):
    def test_identifies_invoice_count_and_last_month(self) -> None:
        intent = parse_question("How many invoices were raised last month?")

        self.assertEqual(intent.target_entity, "invoices")
        self.assertEqual(intent.metric, "invoice_count")
        self.assertEqual(intent.date_range.expression, "last month")
        self.assertEqual(intent.date_range.date_column_hint, "invoices.invoice_date")

    def test_identifies_watchlist_vendor_filter(self) -> None:
        intent = parse_question("List all vendors on the watchlist.")

        self.assertEqual(intent.target_entity, "vendors")
        self.assertIn(("vendors.is_watchlist", "=", 1), filter_tuples(intent))

    def test_identifies_overdue_vendor_amount_filter(self) -> None:
        intent = parse_question("Which vendors have overdue invoices greater than INR 1,00,000?")

        self.assertEqual(intent.target_entity, "vendors")
        self.assertIn(("invoices.due_date", "<", "today"), filter_tuples(intent))
        self.assertIn(("invoices.status", "!=", "paid"), filter_tuples(intent))
        self.assertIn(("amount", ">", Decimal("100000")), filter_tuples(intent))

    def test_identifies_department_filter(self) -> None:
        intent = parse_question("Show me all invoices for the Engineering department.")

        self.assertEqual(intent.target_entity, "invoices")
        self.assertIn(("departments.name", "=", "Engineering"), filter_tuples(intent))

    def test_identifies_revenue_metric_and_last_quarter(self) -> None:
        intent = parse_question("What was our revenue last quarter?")

        self.assertEqual(intent.target_entity, "invoices")
        self.assertEqual(intent.metric, "revenue")
        self.assertEqual(intent.date_range.expression, "last quarter")

    def test_identifies_unpaid_bills(self) -> None:
        intent = parse_question("Show me all unpaid bills.")

        self.assertEqual(intent.target_entity, "invoices")
        self.assertEqual(intent.metric, "outstanding")
        self.assertIn(
            (
                "invoices.status",
                "IN",
                ["received", "validated", "approved", "on_hold", "partially_paid"],
            ),
            filter_tuples(intent),
        )

    def test_identifies_vendor_ranking(self) -> None:
        intent = parse_question("Rank vendors by total invoice value.")

        self.assertEqual(intent.target_entity, "vendors")
        self.assertEqual(intent.metric, "total_invoice_value")
        self.assertEqual(intent.grouping, ["vendors"])
        self.assertEqual(intent.ranking.function, "RANK")
        self.assertEqual(intent.ranking.order_by, "total_invoice_value")

    def test_identifies_running_total_window(self) -> None:
        intent = parse_question("For each vendor, show the running total of payments received.")

        self.assertEqual(intent.target_entity, "vendors")
        self.assertEqual(intent.metric, "payment_amount")
        self.assertEqual(intent.grouping, ["vendors"])
        self.assertEqual(intent.window_function.function, "SUM_OVER")
        self.assertEqual(intent.window_function.partition_by, "vendors")

    def test_identifies_previous_invoice_lag(self) -> None:
        intent = parse_question("Show each invoice alongside the previous invoice amount for the same vendor.")

        self.assertEqual(intent.target_entity, "invoices")
        self.assertEqual(intent.window_function.function, "LAG")
        self.assertEqual(intent.window_function.partition_by, "vendors")

    def test_identifies_top_vendor_ambiguity(self) -> None:
        intent = parse_question("Who are our top 5 vendors?")

        self.assertEqual(intent.target_entity, "vendors")
        self.assertEqual(intent.sorting.limit, 5)
        self.assertEqual(intent.ambiguity.issue, "top_vendors_metric")


def filter_tuples(intent):
    return [(item.field, item.operator, item.value) for item in intent.filters]


if __name__ == "__main__":
    unittest.main()
