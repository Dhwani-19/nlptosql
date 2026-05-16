import unittest

from cashflo_nlp_sql.sql_validator import validate_sql


class SQLValidatorTests(unittest.TestCase):
    def test_accepts_valid_aggregate_query(self) -> None:
        validation = validate_sql(
            "SELECT SUM(invoices.grand_total) AS revenue "
            "FROM invoices "
            "WHERE invoices.status = 'paid'"
        )

        self.assertTrue(validation.is_valid, validation.errors)

    def test_rejects_non_select_query(self) -> None:
        validation = validate_sql("UPDATE invoices SET status = 'paid'")

        self.assertFalse(validation.is_valid)
        self.assertIn("Only SELECT statements are allowed.", validation.errors)

    def test_rejects_destructive_keyword(self) -> None:
        validation = validate_sql("DROP TABLE invoices")

        self.assertFalse(validation.is_valid)
        self.assertTrue(any("Forbidden SQL keywords" in error for error in validation.errors))

    def test_rejects_unknown_table(self) -> None:
        validation = validate_sql("SELECT * FROM fake_table LIMIT 10")

        self.assertFalse(validation.is_valid)
        self.assertIn("Table is not defined in semantic layer: fake_table.", validation.errors)

    def test_rejects_unknown_column(self) -> None:
        validation = validate_sql("SELECT invoices.fake_column FROM invoices LIMIT 10")

        self.assertFalse(validation.is_valid)
        self.assertIn(
            "Column is not defined in semantic layer: invoices.fake_column.",
            validation.errors,
        )

    def test_rejects_unapproved_join(self) -> None:
        validation = validate_sql(
            "SELECT invoices.invoice_number, products.name "
            "FROM invoices "
            "JOIN products ON invoices.vendor_id = products.id "
            "LIMIT 10"
        )

        self.assertFalse(validation.is_valid)
        self.assertIn(
            "Join is not approved by semantic layer: invoices.vendor_id = products.id.",
            validation.errors,
        )

    def test_rejects_metric_without_required_filter(self) -> None:
        validation = validate_sql("SELECT SUM(invoices.grand_total) AS revenue FROM invoices")

        self.assertFalse(validation.is_valid)
        self.assertIn(
            "Metric revenue is missing required filter: invoices.status = 'paid'.",
            validation.errors,
        )

    def test_rejects_unresolved_date_filter(self) -> None:
        validation = validate_sql(
            "SELECT COUNT(invoices.id) AS invoice_count "
            "FROM invoices "
            "WHERE invoices.invoice_date >= last month"
        )

        self.assertFalse(validation.is_valid)
        self.assertIn(
            "Date filter is not resolved to SQL date values: invoices.invoice_date.",
            validation.errors,
        )

    def test_rejects_list_query_without_limit(self) -> None:
        validation = validate_sql("SELECT invoices.invoice_number FROM invoices")

        self.assertFalse(validation.is_valid)
        self.assertIn("List/detail SELECT queries must include a LIMIT.", validation.errors)

    def test_accepts_list_query_with_limit(self) -> None:
        validation = validate_sql("SELECT invoices.invoice_number FROM invoices LIMIT 100")

        self.assertTrue(validation.is_valid, validation.errors)


if __name__ == "__main__":
    unittest.main()
