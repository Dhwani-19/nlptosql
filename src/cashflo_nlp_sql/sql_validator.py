"""Safety and schema validation for generated SQLite SQL."""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from cashflo_nlp_sql.database import DEFAULT_DB_PATH
from cashflo_nlp_sql.sql_generator import (
    DEFAULT_SEMANTIC_LAYER_PATH,
    SemanticLayer,
    load_semantic_layer,
)


FORBIDDEN_KEYWORDS = {
    "INSERT",
    "UPDATE",
    "DELETE",
    "DROP",
    "ALTER",
    "CREATE",
    "REPLACE",
    "TRUNCATE",
    "ATTACH",
    "DETACH",
    "PRAGMA",
    "VACUUM",
}


@dataclass(frozen=True)
class ValidationResult:
    is_valid: bool
    errors: tuple[str, ...] = ()


def validate_sql(
    sql: str,
    db_path: Path = DEFAULT_DB_PATH,
    semantic_layer_path: Path = DEFAULT_SEMANTIC_LAYER_PATH,
) -> ValidationResult:
    """Validate SQL is safe, schema-aware, and semantically constrained."""
    errors: list[str] = []
    normalized = sql.strip()
    semantic_layer = load_semantic_layer(semantic_layer_path)
    semantic_schema = extract_semantic_schema(semantic_layer_path)

    if not normalized:
        return ValidationResult(False, ("SQL is empty.",))

    if not starts_with_select(normalized):
        errors.append("Only SELECT statements are allowed.")

    if has_multiple_statements(normalized):
        errors.append("Multiple SQL statements are not allowed.")

    forbidden = sorted(FORBIDDEN_KEYWORDS & set(extract_keywords(normalized)))
    if forbidden:
        errors.append(f"Forbidden SQL keywords found: {', '.join(forbidden)}.")

    errors.extend(validate_tables(normalized, semantic_schema))
    errors.extend(validate_columns(normalized, semantic_schema))
    errors.extend(validate_joins(normalized, semantic_layer))
    errors.extend(validate_metrics(normalized, semantic_layer))
    errors.extend(validate_date_filters(normalized, semantic_schema))
    errors.extend(validate_limit_for_list_queries(normalized))

    if not errors:
        try:
            with sqlite3.connect(db_path) as connection:
                connection.execute(
                    f"EXPLAIN QUERY PLAN {normalized}",
                    tuple(None for _ in range(normalized.count("?"))),
                )
        except sqlite3.Error as exc:
            errors.append(f"SQLite validation failed: {exc}.")

    return ValidationResult(not errors, tuple(errors))


def has_multiple_statements(sql: str) -> bool:
    stripped = sql.rstrip()
    if stripped.endswith(";"):
        stripped = stripped[:-1]
    return ";" in stripped


def extract_keywords(sql: str) -> list[str]:
    return [token.upper() for token in re.findall(r"\b[A-Za-z_]+\b", sql)]


def starts_with_select(sql: str) -> bool:
    return bool(re.match(r"^\s*SELECT\b", sql, flags=re.IGNORECASE))


def extract_semantic_schema(path: Path = DEFAULT_SEMANTIC_LAYER_PATH) -> dict[str, set[str]]:
    """Extract table and column names from the curated semantic layer."""
    content = path.read_text(encoding="utf-8").splitlines()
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


def validate_tables(sql: str, semantic_schema: dict[str, set[str]]) -> list[str]:
    errors: list[str] = []
    for table in extract_table_references(sql):
        if table not in semantic_schema:
            errors.append(f"Table is not defined in semantic layer: {table}.")
    return errors


def validate_columns(sql: str, semantic_schema: dict[str, set[str]]) -> list[str]:
    errors: list[str] = []
    for table, column in extract_qualified_columns(sql):
        if table not in semantic_schema:
            continue
        if column not in semantic_schema[table]:
            errors.append(f"Column is not defined in semantic layer: {table}.{column}.")
    return sorted(set(errors))


def validate_joins(sql: str, semantic_layer: SemanticLayer) -> list[str]:
    errors: list[str] = []
    for left, right in extract_join_conditions(sql):
        join = f"{left} = {right}"
        reverse_join = f"{right} = {left}"
        if join not in semantic_layer.approved_joins and reverse_join not in semantic_layer.approved_joins:
            errors.append(f"Join is not approved by semantic layer: {join}.")
    return errors


def validate_metrics(sql: str, semantic_layer: SemanticLayer) -> list[str]:
    errors: list[str] = []
    normalized = normalize_sql_for_matching(sql)
    metric_aliases = set(semantic_layer.metrics)

    for alias in extract_select_aliases(sql):
        if alias not in metric_aliases:
            continue
        metric = semantic_layer.metrics[alias]
        if normalize_sql_for_matching(metric.sql) not in normalized:
            errors.append(f"Metric {alias} does not use its semantic-layer expression.")
        if alias == "overdue_invoice_value" and uses_resolved_overdue_filters(normalized):
            continue
        for metric_filter in metric.filters:
            if normalize_sql_for_matching(metric_filter) not in normalized:
                errors.append(f"Metric {alias} is missing required filter: {metric_filter}.")

    return errors


def validate_date_filters(sql: str, semantic_schema: dict[str, set[str]]) -> list[str]:
    errors: list[str] = []
    for table, column in extract_qualified_columns(sql):
        column_lower = column.lower()
        if table not in semantic_schema or column not in semantic_schema[table]:
            continue
        if not (column_lower.endswith("_date") or column_lower == "created_at"):
            continue
        if re.search(
            rf"\b{re.escape(table)}\.{re.escape(column)}\s*(=|<|>|<=|>=|BETWEEN)\s*(last|this|today|yesterday|quarter|month)\b",
            sql,
            flags=re.IGNORECASE,
        ):
            errors.append(f"Date filter is not resolved to SQL date values: {table}.{column}.")
    return sorted(set(errors))


def validate_limit_for_list_queries(sql: str) -> list[str]:
    if is_aggregate_or_window_query(sql):
        return []
    if re.search(r"\bLIMIT\s+\d+\b", sql, flags=re.IGNORECASE):
        return []
    return ["List/detail SELECT queries must include a LIMIT."]


def extract_table_references(sql: str) -> set[str]:
    return {
        match.group(1)
        for match in re.finditer(
            r"\b(?:FROM|JOIN)\s+([A-Za-z_][A-Za-z0-9_]*)\b",
            sql,
            flags=re.IGNORECASE,
        )
    }


def extract_qualified_columns(sql: str) -> set[tuple[str, str]]:
    return {
        (match.group(1), match.group(2))
        for match in re.finditer(
            r"\b([A-Za-z_][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)\b",
            sql,
        )
    }


def extract_join_conditions(sql: str) -> list[tuple[str, str]]:
    joins: list[tuple[str, str]] = []
    pattern = re.compile(
        r"\bJOIN\s+[A-Za-z_][A-Za-z0-9_]*\s+ON\s+"
        r"([A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*)\s*=\s*"
        r"([A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*)",
        flags=re.IGNORECASE,
    )
    for match in pattern.finditer(sql):
        joins.append((match.group(1), match.group(2)))
    return joins


def extract_select_aliases(sql: str) -> set[str]:
    return {
        match.group(1)
        for match in re.finditer(
            r"\bAS\s+([A-Za-z_][A-Za-z0-9_]*)\b",
            sql,
            flags=re.IGNORECASE,
        )
    }


def is_aggregate_or_window_query(sql: str) -> bool:
    return bool(
        re.search(
            r"\b(COUNT|SUM|AVG|MIN|MAX|RANK|DENSE_RANK|ROW_NUMBER|LAG|LEAD)\s*\(",
            sql,
            flags=re.IGNORECASE,
        )
        or re.search(r"\bGROUP\s+BY\b", sql, flags=re.IGNORECASE)
        or re.search(r"\bOVER\s*\(", sql, flags=re.IGNORECASE)
    )


def normalize_sql_for_matching(sql: str) -> str:
    return re.sub(r"\s+", " ", sql.strip().lower())


def uses_resolved_overdue_filters(normalized_sql: str) -> bool:
    return (
        "invoices.due_date < ?" in normalized_sql
        and "invoices.status != ?" in normalized_sql
    )
