import tempfile
import unittest
from pathlib import Path

from cashflo_nlp_sql.database import EXPECTED_TABLES, initialize_database, validate_database


class DatabaseSetupTests(unittest.TestCase):
    def test_initialize_database_creates_expected_tables(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            db_path = Path(tmp_dir) / "cashflo_sample.db"

            counts = validate_database(initialize_database(db_path=db_path))

        self.assertEqual(set(counts), EXPECTED_TABLES)
        self.assertEqual(counts["invoices"], 101)
        self.assertEqual(counts["vendors"], 15)
        self.assertEqual(counts["products"], 12)


if __name__ == "__main__":
    unittest.main()
