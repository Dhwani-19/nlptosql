"""Database setup and validation utilities."""

from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SQL_PATH = PROJECT_ROOT / "cashflo_sample_schema_and_data.sql"
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "cashflo_sample.db"

EXPECTED_TABLES = {
    "approval_matrix",
    "companies",
    "departments",
    "vendors",
    "products",
    "purchase_orders",
    "po_line_items",
    "grns",
    "grn_line_items",
    "invoices",
    "invoice_line_items",
    "payments",
}


def initialize_database(
    sql_path: Path = DEFAULT_SQL_PATH,
    db_path: Path = DEFAULT_DB_PATH,
    overwrite: bool = True,
) -> Path:
    """Create the SQLite database from the seed SQL file."""
    if not sql_path.exists():
        raise FileNotFoundError(f"SQL seed file not found: {sql_path}")

    db_path.parent.mkdir(parents=True, exist_ok=True)
    if overwrite and db_path.exists():
        db_path.unlink()

    script = sql_path.read_text(encoding="utf-8")
    with sqlite3.connect(db_path) as connection:
        connection.executescript(script)

    validate_database(db_path)
    return db_path


def validate_database(db_path: Path = DEFAULT_DB_PATH) -> dict[str, int]:
    """Validate expected tables exist and return row counts by table."""
    if not db_path.exists():
        raise FileNotFoundError(f"SQLite database not found: {db_path}")

    with sqlite3.connect(db_path) as connection:
        rows = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
        actual_tables = {row[0] for row in rows}

        missing_tables = EXPECTED_TABLES - actual_tables
        if missing_tables:
            missing = ", ".join(sorted(missing_tables))
            raise RuntimeError(f"Database is missing expected tables: {missing}")

        return {
            table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in sorted(EXPECTED_TABLES)
        }


def main() -> None:
    parser = argparse.ArgumentParser(description="Initialize the Cashflo SQLite database.")
    parser.add_argument("--sql", type=Path, default=DEFAULT_SQL_PATH)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument(
        "--no-overwrite",
        action="store_true",
        help="Keep an existing database file instead of recreating it.",
    )
    args = parser.parse_args()

    db_path = initialize_database(
        sql_path=args.sql,
        db_path=args.db,
        overwrite=not args.no_overwrite,
    )
    counts = validate_database(db_path)

    print(f"Initialized database: {db_path}")
    for table, count in counts.items():
        print(f"{table}: {count}")


if __name__ == "__main__":
    main()
