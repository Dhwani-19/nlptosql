"""Schema auto-discovery for generating a draft semantic layer."""

from __future__ import annotations

import argparse
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from cashflo_nlp_sql.database import DEFAULT_DB_PATH


DEFAULT_DRAFT_PATH = Path(__file__).resolve().parents[2] / "configs" / "semantic_layer.draft.yaml"


@dataclass(frozen=True)
class ColumnMetadata:
    name: str
    sqlite_type: str
    nullable: bool
    primary_key: bool
    default: str | None


@dataclass(frozen=True)
class ForeignKeyMetadata:
    from_column: str
    to_table: str
    to_column: str


@dataclass(frozen=True)
class TableMetadata:
    name: str
    columns: list[ColumnMetadata]
    foreign_keys: list[ForeignKeyMetadata]
    row_count: int


def discover_schema(db_path: Path = DEFAULT_DB_PATH) -> list[TableMetadata]:
    """Read SQLite metadata and return table, column, and foreign-key details."""
    if not db_path.exists():
        raise FileNotFoundError(f"SQLite database not found: {db_path}")

    with sqlite3.connect(db_path) as connection:
        table_names = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
            ).fetchall()
        ]

        tables = []
        for table_name in table_names:
            columns = [
                ColumnMetadata(
                    name=row[1],
                    sqlite_type=row[2] or "TEXT",
                    nullable=not bool(row[3]),
                    default=None if row[4] is None else str(row[4]),
                    primary_key=bool(row[5]),
                )
                for row in connection.execute(f"PRAGMA table_info({table_name})").fetchall()
            ]
            foreign_keys = [
                ForeignKeyMetadata(
                    from_column=row[3],
                    to_table=row[2],
                    to_column=row[4],
                )
                for row in connection.execute(f"PRAGMA foreign_key_list({table_name})").fetchall()
            ]
            row_count = connection.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0]
            tables.append(
                TableMetadata(
                    name=table_name,
                    columns=columns,
                    foreign_keys=foreign_keys,
                    row_count=row_count,
                )
            )

    return tables


def infer_business_description(table_name: str) -> str:
    readable_name = table_name.replace("_", " ")
    return f"Draft description for {readable_name}. Refine this with business context."


def infer_column_meaning(column_name: str) -> str:
    readable_name = column_name.replace("_", " ")
    return f"Draft meaning for {readable_name}. Refine this with business context."


def infer_semantic_type(sqlite_type: str) -> str:
    normalized = sqlite_type.upper()
    if "INT" in normalized:
        return "integer"
    if any(token in normalized for token in ("DECIMAL", "NUMERIC", "REAL", "DOUBLE", "FLOAT")):
        return "decimal"
    if "DATE" in normalized and "TIME" not in normalized:
        return "date"
    if "TIME" in normalized:
        return "timestamp"
    return "text"


def yaml_scalar(value: str | int | bool | None) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    escaped = str(value).replace('"', '\\"')
    return f'"{escaped}"'


def render_draft_semantic_layer(tables: list[TableMetadata]) -> str:
    """Render discovered metadata as a draft semantic-layer YAML string."""
    lines = [
        "version: 1",
        "name: cashflo_discovered_semantic_layer_draft",
        "description: >",
        "  Auto-generated draft semantic layer from SQLite metadata.",
        "  Human review is required before using this for NLP-to-SQL generation.",
        "",
        "tables:",
    ]

    for table in tables:
        primary_keys = [column.name for column in table.columns if column.primary_key]
        lines.extend(
            [
                f"  {table.name}:",
                f"    description: {yaml_scalar(infer_business_description(table.name))}",
                f"    row_count: {table.row_count}",
                f"    primary_key: {primary_keys[0] if primary_keys else 'null'}",
                "    columns:",
            ]
        )
        for column in table.columns:
            lines.extend(
                [
                    f"      {column.name}:",
                    f"        type: {infer_semantic_type(column.sqlite_type)}",
                    f"        sqlite_type: {yaml_scalar(column.sqlite_type)}",
                    f"        nullable: {yaml_scalar(column.nullable)}",
                    f"        primary_key: {yaml_scalar(column.primary_key)}",
                    f"        default: {yaml_scalar(column.default)}",
                    f"        meaning: {yaml_scalar(infer_column_meaning(column.name))}",
                ]
            )
        lines.append("")

    lines.append("relationships:")
    relationships_added = False
    for table in tables:
        for foreign_key in table.foreign_keys:
            relationships_added = True
            lines.extend(
                [
                    f"  - name: {table.name}_to_{foreign_key.to_table}",
                    f"    from: {table.name}.{foreign_key.from_column}",
                    f"    to: {foreign_key.to_table}.{foreign_key.to_column}",
                    "    type: many_to_one",
                    "    business_meaning: \"Draft relationship meaning. Refine this with business context.\"",
                ]
            )
    if not relationships_added:
        lines.append("  []")

    lines.extend(
        [
            "",
            "metrics: {}",
            "business_terms: {}",
            "time_expressions: {}",
            "ambiguity_rules: {}",
            "query_templates: {}",
            "sql_safety:",
            "  allowed_statement_types: [SELECT]",
            "  allow_multiple_statements: false",
        ]
    )
    return "\n".join(lines) + "\n"


def generate_draft_semantic_layer(
    db_path: Path = DEFAULT_DB_PATH,
    output_path: Path = DEFAULT_DRAFT_PATH,
) -> Path:
    """Discover SQLite schema and write a draft semantic-layer YAML file."""
    tables = discover_schema(db_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(render_draft_semantic_layer(tables), encoding="utf-8")
    return output_path


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate a draft semantic layer from SQLite metadata."
    )
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--output", type=Path, default=DEFAULT_DRAFT_PATH)
    args = parser.parse_args()

    output_path = generate_draft_semantic_layer(args.db, args.output)
    print(f"Generated draft semantic layer: {output_path}")


if __name__ == "__main__":
    main()
