import unittest

from cashflo_nlp_sql.explanation import build_explanation, build_explanation_text


class ExplanationTests(unittest.TestCase):
    def test_explains_tables_joins_filters_and_metric(self) -> None:
        sql = (
            "SELECT vendors.name, SUM(invoices.grand_total) AS total_invoice_value "
            "FROM invoices "
            "JOIN vendors ON invoices.vendor_id = vendors.id "
            "WHERE invoices.due_date < ? AND invoices.status != ? "
            "GROUP BY vendors.id, vendors.name "
            "ORDER BY total_invoice_value DESC"
        )

        explanation = build_explanation(
            "Which vendors have overdue invoices greater than INR 1,00,000?",
            sql,
        )

        self.assertEqual(explanation.tables_used, ("invoices", "vendors"))
        self.assertEqual(explanation.joins_applied, ("invoices.vendor_id = vendors.id",))
        self.assertIn("invoices past their due date", explanation.filters_used)
        self.assertEqual(explanation.metric_calculated, "total invoice value")

    def test_explanation_text_mentions_assumption(self) -> None:
        text = build_explanation_text(
            "Who are our top 5 vendors?",
            "SELECT vendors.name, SUM(invoices.grand_total) AS total_invoice_value "
            "FROM invoices JOIN vendors ON invoices.vendor_id = vendors.id "
            "GROUP BY vendors.id, vendors.name ORDER BY total_invoice_value DESC LIMIT 5",
            assumption='I assumed "top vendors" means vendors with the highest total invoice value.',
        )

        self.assertIn("ranking vendors by their total invoice value", text)
        self.assertIn("I connected the data using invoices to their vendors.", text)
        self.assertIn("I assumed", text)

    def test_watchlist_explanation_is_business_friendly(self) -> None:
        text = build_explanation_text(
            "List all vendors on the watchlist.",
            "SELECT vendors.id, vendors.name, vendors.city, vendors.rating "
            "FROM vendors WHERE vendors.is_watchlist = ? ORDER BY vendors.name LIMIT 100",
        )

        self.assertIn("vendors marked for risk or monitoring", text)
        self.assertIn("watchlist flag", text)
        self.assertIn("vendors marked for watchlist monitoring", text)
        self.assertNotIn("LLM/fallback", text)


if __name__ == "__main__":
    unittest.main()
