import tempfile
import unittest
from pathlib import Path

from cashflo_nlp_sql.schema_discovery import (
    discover_schema,
    generate_draft_semantic_layer,
    render_draft_semantic_layer,
)


class SchemaDiscoveryTests(unittest.TestCase):
    def test_discover_schema_reads_tables_columns_and_foreign_keys(self) -> None:
        tables = discover_schema()
        table_by_name = {table.name: table for table in tables}

        self.assertEqual(len(tables), 12)
        self.assertIn("invoices", table_by_name)

        invoices = table_by_name["invoices"]
        invoice_columns = {column.name for column in invoices.columns}
        invoice_foreign_keys = {
            (foreign_key.from_column, foreign_key.to_table, foreign_key.to_column)
            for foreign_key in invoices.foreign_keys
        }

        self.assertEqual(invoices.row_count, 101)
        self.assertIn("grand_total", invoice_columns)
        self.assertIn("status", invoice_columns)
        self.assertIn(("vendor_id", "vendors", "id"), invoice_foreign_keys)
        self.assertIn(("company_id", "companies", "id"), invoice_foreign_keys)
        self.assertIn(("po_id", "purchase_orders", "id"), invoice_foreign_keys)

    def test_render_draft_semantic_layer_includes_required_sections(self) -> None:
        draft = render_draft_semantic_layer(discover_schema())

        self.assertIn("tables:", draft)
        self.assertIn("  invoices:", draft)
        self.assertIn("      grand_total:", draft)
        self.assertIn("relationships:", draft)
        self.assertIn("from: invoices.vendor_id", draft)
        self.assertIn("to: vendors.id", draft)
        self.assertIn("sql_safety:", draft)

    def test_generate_draft_semantic_layer_writes_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            output_path = Path(tmp_dir) / "semantic_layer.draft.yaml"

            generated_path = generate_draft_semantic_layer(output_path=output_path)

            self.assertEqual(generated_path, output_path)
            self.assertTrue(output_path.exists())
            self.assertIn("name: cashflo_discovered_semantic_layer_draft", output_path.read_text())


if __name__ == "__main__":
    unittest.main()
