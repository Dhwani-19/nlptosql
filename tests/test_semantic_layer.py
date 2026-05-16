import unittest
import sqlite3
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SEMANTIC_LAYER_PATH = PROJECT_ROOT / "configs" / "semantic_layer.yaml"
DB_PATH = PROJECT_ROOT / "data" / "cashflo_sample.db"


def extract_semantic_tables_and_columns() -> dict[str, set[str]]:
    content = SEMANTIC_LAYER_PATH.read_text(encoding="utf-8").splitlines()
    semantic_tables: dict[str, set[str]] = {}
    in_tables = False
    current_table = None
    in_columns = False

    for line in content:
        if line == "tables:":
            in_tables = True
            continue

        if in_tables and line and not line.startswith(" "):
            break

        if not in_tables:
            continue

        if line.startswith("  ") and not line.startswith("    ") and line.strip().endswith(":"):
            current_table = line.strip()[:-1]
            semantic_tables[current_table] = set()
            in_columns = False
        elif current_table and line.strip() == "columns:":
            in_columns = True
        elif current_table and in_columns:
            if line.startswith("      ") and ":" in line:
                semantic_tables[current_table].add(line.strip().split(":", 1)[0])
            elif line.startswith("    ") and line.strip() and not line.startswith("      "):
                in_columns = False

    return semantic_tables


def get_database_tables_and_columns() -> dict[str, set[str]]:
    with sqlite3.connect(DB_PATH) as connection:
        return {
            table: {
                row[1]
                for row in connection.execute(f"PRAGMA table_info({table})").fetchall()
            }
            for (table,) in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }


class SemanticLayerConfigTests(unittest.TestCase):
    def test_semantic_layer_config_exists_with_required_sections(self) -> None:
        content = SEMANTIC_LAYER_PATH.read_text(encoding="utf-8")

        for section in (
            "business_terms:",
            "tables:",
            "relationships:",
            "join_paths:",
            "metrics:",
            "time_expressions:",
            "ambiguity_rules:",
            "query_templates:",
            "sql_safety:",
        ):
            self.assertIn(section, content)

    def test_semantic_layer_mentions_core_business_mappings(self) -> None:
        content = SEMANTIC_LAYER_PATH.read_text(encoding="utf-8")

        for expected_text in (
            "bill",
            "unpaid",
            "revenue",
            "invoices.po_id = purchase_orders.id",
            "purchase_orders.department_id = departments.id",
            "allowed_statement_types: [SELECT]",
        ):
            self.assertIn(expected_text, content)

    def test_semantic_layer_tables_and_columns_match_database_schema(self) -> None:
        semantic_schema = extract_semantic_tables_and_columns()
        database_schema = get_database_tables_and_columns()

        self.assertEqual(set(semantic_schema), set(database_schema))
        for table, database_columns in database_schema.items():
            self.assertEqual(
                semantic_schema[table],
                database_columns,
                f"Column mismatch for table {table}",
            )


if __name__ == "__main__":
    unittest.main()
