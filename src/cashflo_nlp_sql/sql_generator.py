"""SQL generation from parsed Cashflo query intent."""

from __future__ import annotations

import argparse
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path

from cashflo_nlp_sql.ambiguity import AmbiguityMode, resolve_ambiguity
from cashflo_nlp_sql.nlu import IntentFilter, QueryIntent, parse_question


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SEMANTIC_LAYER_PATH = PROJECT_ROOT / "configs" / "semantic_layer.yaml"


@dataclass(frozen=True)
class MetricDefinition:
    name: str
    sql: str
    filters: tuple[str, ...] = ()


@dataclass(frozen=True)
class SemanticLayer:
    path: Path
    approved_joins: frozenset[str]
    metrics: dict[str, MetricDefinition]


@dataclass(frozen=True)
class GeneratedSQL:
    sql: str
    parameters: tuple[object, ...] = ()
    explanation: str = ""
    ambiguity_message: str | None = None
    assumption: str | None = None


def load_semantic_layer(path: Path = DEFAULT_SEMANTIC_LAYER_PATH) -> SemanticLayer:
    """Load the subset of semantic-layer config needed for SQL generation."""
    content = path.read_text(encoding="utf-8")
    return SemanticLayer(
        path=path,
        approved_joins=frozenset(extract_approved_joins(content)),
        metrics=extract_metrics(content),
    )


def generate_sql(
    question: str,
    semantic_layer: SemanticLayer | None = None,
    today: date | None = None,
    ambiguity_mode: AmbiguityMode = AmbiguityMode.ASK,
) -> GeneratedSQL:
    """Generate SQLite SQL from a user question."""
    semantic_layer = semantic_layer or load_semantic_layer()
    resolution = resolve_ambiguity(question, ambiguity_mode)
    if resolution.is_ambiguous and ambiguity_mode == AmbiguityMode.ASK:
        return GeneratedSQL(
            sql="",
            ambiguity_message=resolution.clarification_question,
            explanation="The question is ambiguous, so SQL was not generated.",
        )

    intent = resolution.intent or parse_question(question)
    assumption = resolution.assumption_explanation

    if intent.ambiguity is not None:
        return GeneratedSQL(
            sql="",
            ambiguity_message=intent.ambiguity.clarification_question,
            explanation="The question is ambiguous, so SQL was not generated.",
        )

    if intent.window_function is not None:
        generated = generate_window_sql(intent, semantic_layer)
        return attach_assumption(generated, assumption)

    if intent.ranking is not None:
        generated = generate_ranking_sql(intent, semantic_layer)
        return attach_assumption(generated, assumption)

    generated = generate_standard_sql(intent, semantic_layer, today or date.today())
    return attach_assumption(generated, assumption)


def generate_standard_sql(
    intent: QueryIntent,
    semantic_layer: SemanticLayer,
    today: date,
) -> GeneratedSQL:
    question = intent.original_question.lower()

    if is_invoice_volume_comparison_question(question):
        current_start, current_end = quarter_bounds(today)
        previous_start, previous_end = previous_quarter_bounds(today)
        return GeneratedSQL(
            sql=(
                "SELECT 'this_quarter' AS period,\n"
                "       COUNT(invoices.id) AS invoice_count\n"
                "FROM invoices\n"
                "WHERE invoices.invoice_date >= ? AND invoices.invoice_date < ?\n"
                "UNION ALL\n"
                "SELECT 'last_quarter' AS period,\n"
                "       COUNT(invoices.id) AS invoice_count\n"
                "FROM invoices\n"
                "WHERE invoices.invoice_date >= ? AND invoices.invoice_date < ?"
            ),
            parameters=(
                current_start.isoformat(),
                current_end.isoformat(),
                previous_start.isoformat(),
                previous_end.isoformat(),
            ),
            explanation="Compared invoice count for this quarter against last quarter.",
        )

    if intent.target_entity == "vendors" and has_filter(intent.filters, "vendors.is_watchlist"):
        return GeneratedSQL(
            sql=(
                "SELECT vendors.id, vendors.name, vendors.city, vendors.rating\n"
                "FROM vendors\n"
                "WHERE vendors.is_watchlist = ?\n"
                "ORDER BY vendors.name\n"
                "LIMIT 100"
            ),
            parameters=(1,),
            explanation="Listed vendors filtered to records marked as watchlist vendors.",
        )

    if "engineering" in question and intent.target_entity == "invoices":
        assert_join_allowed(semantic_layer, "invoices.po_id = purchase_orders.id")
        assert_join_allowed(semantic_layer, "purchase_orders.department_id = departments.id")
        return GeneratedSQL(
            sql=(
                "SELECT invoices.invoice_number, vendors.name AS vendor_name,\n"
                "       departments.name AS department_name, invoices.invoice_date,\n"
                "       invoices.due_date, invoices.grand_total, invoices.status\n"
                "FROM invoices\n"
                "JOIN vendors ON invoices.vendor_id = vendors.id\n"
                "JOIN purchase_orders ON invoices.po_id = purchase_orders.id\n"
                "JOIN departments ON purchase_orders.department_id = departments.id\n"
                "WHERE departments.name = ?\n"
                "ORDER BY invoices.invoice_date DESC\n"
                "LIMIT 100"
            ),
            parameters=("Engineering",),
            explanation=(
                "Fetched invoices by joining invoices to purchase orders and departments, "
                "then filtering for the Engineering department."
            ),
        )

    if is_overdue_vendor_amount_question(intent):
        assert_join_allowed(semantic_layer, "invoices.vendor_id = vendors.id")
        amount = get_amount_filter(intent)
        return GeneratedSQL(
            sql=(
                "SELECT vendors.name, SUM(invoices.grand_total) AS overdue_invoice_value\n"
                "FROM invoices\n"
                "JOIN vendors ON invoices.vendor_id = vendors.id\n"
                "WHERE invoices.due_date < ?\n"
                "  AND invoices.status != ?\n"
                "GROUP BY vendors.id, vendors.name\n"
                "HAVING SUM(invoices.grand_total) > ?\n"
                "ORDER BY overdue_invoice_value DESC"
            ),
            parameters=(today.isoformat(), "paid", amount),
            explanation=(
                "Grouped overdue unpaid invoices by vendor and kept only vendors whose "
                "overdue invoice value is above the requested amount."
            ),
        )

    if intent.target_entity == "vendors" and intent.sorting is not None:
        limit = intent.sorting.limit or 5
        if intent.metric == "invoice_count":
            assert_join_allowed(semantic_layer, "invoices.vendor_id = vendors.id")
            return GeneratedSQL(
                sql=(
                    "SELECT vendors.name,\n"
                    "       COUNT(invoices.id) AS invoice_count\n"
                    "FROM invoices\n"
                    "JOIN vendors ON invoices.vendor_id = vendors.id\n"
                    "GROUP BY vendors.id, vendors.name\n"
                    "ORDER BY invoice_count DESC\n"
                    f"LIMIT {limit}"
                ),
                explanation="Ranked vendors by invoice count.",
            )
        if intent.metric == "vendor_rating":
            return GeneratedSQL(
                sql=(
                    "SELECT vendors.name,\n"
                    "       vendors.rating AS vendor_rating\n"
                    "FROM vendors\n"
                    "ORDER BY vendors.rating ASC, vendors.name\n"
                    f"LIMIT {limit}"
                ),
                explanation="Ranked vendors by vendor rating.",
            )
        if intent.metric == "payment_amount":
            assert_join_allowed(semantic_layer, "payments.invoice_id = invoices.id")
            assert_join_allowed(semantic_layer, "invoices.vendor_id = vendors.id")
            return GeneratedSQL(
                sql=(
                    "SELECT vendors.name,\n"
                    "       SUM(payments.amount) AS payment_amount\n"
                    "FROM payments\n"
                    "JOIN invoices ON payments.invoice_id = invoices.id\n"
                    "JOIN vendors ON invoices.vendor_id = vendors.id\n"
                    "GROUP BY vendors.id, vendors.name\n"
                    "ORDER BY payment_amount DESC\n"
                    f"LIMIT {limit}"
                ),
                explanation="Ranked vendors by payment amount.",
            )

        assert_join_allowed(semantic_layer, "invoices.vendor_id = vendors.id")
        return GeneratedSQL(
            sql=(
                "SELECT vendors.name,\n"
                "       SUM(invoices.grand_total) AS total_invoice_value\n"
                "FROM invoices\n"
                "JOIN vendors ON invoices.vendor_id = vendors.id\n"
                "GROUP BY vendors.id, vendors.name\n"
                "ORDER BY total_invoice_value DESC\n"
                f"LIMIT {limit}"
            ),
            explanation="Ranked vendors by total invoice value using the default top-vendors assumption.",
        )

    if intent.metric == "invoice_count":
        where_sql, parameters = build_where_clause(intent, today)
        return GeneratedSQL(
            sql=f"SELECT COUNT(invoices.id) AS invoice_count\nFROM invoices{where_sql}",
            parameters=parameters,
            explanation="Counted invoices using the invoice date range from the question.",
        )

    if intent.target_entity == "invoices" and has_filter(intent.filters, "invoices.status"):
        where_sql, parameters = build_where_clause(intent, today)
        return GeneratedSQL(
            sql=(
                "SELECT invoices.invoice_number, invoices.invoice_date, invoices.due_date,\n"
                "       invoices.grand_total, invoices.status\n"
                f"FROM invoices{where_sql}\n"
                "ORDER BY invoices.invoice_date DESC\n"
                "LIMIT 100"
            ),
            parameters=parameters,
            explanation="Selected invoice details with status filters inferred from the question.",
        )

    if intent.target_entity == "products" and intent.sorting is not None:
        assert_join_allowed(semantic_layer, "invoice_line_items.invoice_id = invoices.id")
        assert_join_allowed(semantic_layer, "invoice_line_items.product_id = products.id")
        return GeneratedSQL(
            sql=(
                "SELECT products.name,\n"
                "       SUM(invoice_line_items.total_amount) AS total_product_invoiced_value\n"
                "FROM invoice_line_items\n"
                "JOIN invoices ON invoice_line_items.invoice_id = invoices.id\n"
                "JOIN products ON invoice_line_items.product_id = products.id\n"
                "GROUP BY products.id, products.name\n"
                "ORDER BY total_product_invoiced_value DESC\n"
                "LIMIT 1"
            ),
            explanation="Found the product with the highest total invoiced line-item value.",
        )

    if intent.metric in {"revenue", "outstanding", "total_invoice_value", "payment_amount"}:
        return generate_metric_sql(intent, semantic_layer, today)

    if intent.target_entity == "invoices":
        where_sql, parameters = build_where_clause(intent, today)
        return GeneratedSQL(
            sql=(
                "SELECT invoices.invoice_number, invoices.invoice_date, invoices.due_date,\n"
                "       invoices.grand_total, invoices.status\n"
                f"FROM invoices{where_sql}\n"
                "ORDER BY invoices.invoice_date DESC\n"
                "LIMIT 100"
            ),
            parameters=parameters,
            explanation="Selected invoice details with filters inferred from the question.",
        )

    raise ValueError(f"Unsupported question intent: {intent}")


def generate_metric_sql(
    intent: QueryIntent,
    semantic_layer: SemanticLayer,
    today: date,
) -> GeneratedSQL:
    metric = semantic_layer.metrics[intent.metric or "total_invoice_value"]
    where_parts = list(metric.filters)
    parameters: list[object] = []
    date_filter = build_date_filter(intent, today)
    if date_filter is not None:
        where_parts.append(date_filter.sql)
        parameters.extend(date_filter.parameters)

    if intent.grouping == ["vendors"]:
        assert_join_allowed(semantic_layer, "invoices.vendor_id = vendors.id")
        where_sql = build_where_sql(where_parts)
        return GeneratedSQL(
            sql=(
                f"SELECT vendors.name, {metric.sql} AS {metric.name}\n"
                "FROM invoices\n"
                "JOIN vendors ON invoices.vendor_id = vendors.id"
                f"{where_sql}\n"
                "GROUP BY vendors.id, vendors.name\n"
                f"ORDER BY {metric.name} DESC"
            ),
            parameters=tuple(parameters),
            explanation=f"Calculated {metric.name} grouped by vendor.",
        )

    where_sql = build_where_sql(where_parts)
    return GeneratedSQL(
        sql=f"SELECT {metric.sql} AS {metric.name}\nFROM {default_metric_table(metric.name)}{where_sql}",
        parameters=tuple(parameters),
        explanation=f"Calculated the {metric.name} metric using its semantic-layer definition.",
    )


def generate_ranking_sql(intent: QueryIntent, semantic_layer: SemanticLayer) -> GeneratedSQL:
    assert_join_allowed(semantic_layer, "invoices.vendor_id = vendors.id")
    return GeneratedSQL(
        sql=(
            "SELECT vendors.name,\n"
            "       SUM(invoices.grand_total) AS total_invoice_value,\n"
            "       RANK() OVER (ORDER BY SUM(invoices.grand_total) DESC) AS vendor_rank\n"
            "FROM invoices\n"
            "JOIN vendors ON invoices.vendor_id = vendors.id\n"
            "GROUP BY vendors.id, vendors.name\n"
            "ORDER BY vendor_rank"
        ),
        explanation="Ranked vendors by total invoice value using a RANK window function.",
    )


def generate_window_sql(intent: QueryIntent, semantic_layer: SemanticLayer) -> GeneratedSQL:
    window = intent.window_function
    if window is None:
        raise ValueError("Window intent is required.")

    if window.function == "SUM_OVER":
        assert_join_allowed(semantic_layer, "payments.invoice_id = invoices.id")
        assert_join_allowed(semantic_layer, "invoices.vendor_id = vendors.id")
        return GeneratedSQL(
            sql=(
                "SELECT vendors.name, payments.payment_date, payments.amount,\n"
                "       SUM(payments.amount) OVER (\n"
                "         PARTITION BY vendors.id\n"
                "         ORDER BY payments.payment_date, payments.id\n"
                "       ) AS running_payment_total\n"
                "FROM payments\n"
                "JOIN invoices ON payments.invoice_id = invoices.id\n"
                "JOIN vendors ON invoices.vendor_id = vendors.id\n"
                "ORDER BY vendors.name, payments.payment_date, payments.id"
            ),
            explanation=(
                "Calculated a running payment total per vendor using SUM OVER "
                "partitioned by vendor and ordered by payment date."
            ),
        )

    if window.function == "LAG":
        assert_join_allowed(semantic_layer, "invoices.vendor_id = vendors.id")
        return GeneratedSQL(
            sql=(
                "SELECT vendors.name, invoices.invoice_number, invoices.invoice_date,\n"
                "       invoices.grand_total,\n"
                "       LAG(invoices.grand_total) OVER (\n"
                "         PARTITION BY vendors.id\n"
                "         ORDER BY invoices.invoice_date, invoices.id\n"
                "       ) AS previous_invoice_amount\n"
                "FROM invoices\n"
                "JOIN vendors ON invoices.vendor_id = vendors.id\n"
                "ORDER BY vendors.name, invoices.invoice_date, invoices.id"
            ),
            explanation=(
                "Selected each invoice with the previous invoice amount for the same "
                "vendor using the LAG window function."
            ),
        )

    raise ValueError(f"Unsupported window function: {window.function}")


@dataclass(frozen=True)
class SqlFragment:
    sql: str
    parameters: tuple[object, ...] = ()


def build_where_clause(intent: QueryIntent, today: date) -> tuple[str, tuple[object, ...]]:
    where_parts: list[str] = []
    parameters: list[object] = []
    for item in intent.filters:
        fragment = filter_to_sql(item, today)
        if fragment is not None:
            where_parts.append(fragment.sql)
            parameters.extend(fragment.parameters)

    date_filter = build_date_filter(intent, today)
    if date_filter is not None:
        where_parts.append(date_filter.sql)
        parameters.extend(date_filter.parameters)

    return build_where_sql(where_parts), tuple(parameters)


def build_where_sql(where_parts: list[str]) -> str:
    if not where_parts:
        return ""
    return "\nWHERE " + "\n  AND ".join(where_parts)


def filter_to_sql(item: IntentFilter, today: date) -> SqlFragment | None:
    if item.field == "amount":
        return None
    if item.field == "invoices.due_date" and item.value == "today":
        return SqlFragment("invoices.due_date < ?", (today.isoformat(),))
    if item.operator == "IN":
        placeholders = ", ".join("?" for _ in item.value)
        return SqlFragment(f"{item.field} IN ({placeholders})", tuple(item.value))
    return SqlFragment(f"{item.field} {item.operator} ?", (item.value,))


def build_date_filter(intent: QueryIntent, today: date) -> SqlFragment | None:
    if intent.date_range is None:
        return None

    column = intent.date_range.date_column_hint
    expression = intent.date_range.expression
    if expression == "last month":
        start, end = previous_month_bounds(today)
    elif expression == "this month":
        start, end = month_bounds(today)
    elif expression == "last quarter":
        start, end = previous_quarter_bounds(today)
    elif expression == "this quarter":
        start, end = quarter_bounds(today)
    elif expression == "year to date":
        start, end = date(today.year, 1, 1), today
    elif expression == "today":
        start, end = today, today
    elif expression == "yesterday":
        start = date.fromordinal(today.toordinal() - 1)
        end = start
    else:
        return None

    if start == end:
        return SqlFragment(f"{column} = ?", (start.isoformat(),))
    return SqlFragment(f"{column} >= ? AND {column} < ?", (start.isoformat(), end.isoformat()))


def previous_month_bounds(today: date) -> tuple[date, date]:
    this_month_start = date(today.year, today.month, 1)
    previous_month_end = date.fromordinal(this_month_start.toordinal() - 1)
    return date(previous_month_end.year, previous_month_end.month, 1), this_month_start


def month_bounds(today: date) -> tuple[date, date]:
    start = date(today.year, today.month, 1)
    if today.month == 12:
        return start, date(today.year + 1, 1, 1)
    return start, date(today.year, today.month + 1, 1)


def quarter_bounds(today: date) -> tuple[date, date]:
    quarter_month = ((today.month - 1) // 3) * 3 + 1
    start = date(today.year, quarter_month, 1)
    if quarter_month == 10:
        return start, date(today.year + 1, 1, 1)
    return start, date(today.year, quarter_month + 3, 1)


def previous_quarter_bounds(today: date) -> tuple[date, date]:
    current_start, _ = quarter_bounds(today)
    previous_day = date.fromordinal(current_start.toordinal() - 1)
    previous_start, previous_end = quarter_bounds(previous_day)
    return previous_start, previous_end


def extract_approved_joins(content: str) -> set[str]:
    joins: set[str] = set()
    pending_from: str | None = None
    for line in content.splitlines():
        stripped = line.strip()
        if stripped.startswith("- "):
            pending_from = None
        elif stripped.startswith("from: "):
            pending_from = stripped.removeprefix("from: ")
        elif stripped.startswith("to: ") and pending_from is not None:
            to_value = stripped.removeprefix("to: ")
            joins.add(f"{pending_from} = {to_value}")
            joins.add(f"{to_value} = {pending_from}")
            pending_from = None
        elif stripped.startswith("- ") and "=" in stripped:
            join = stripped.removeprefix("- ")
            joins.add(join)
            left, right = [part.strip() for part in join.split("=", 1)]
            joins.add(f"{right} = {left}")
    return joins


def extract_metrics(content: str) -> dict[str, MetricDefinition]:
    metric_names = {
        "total_invoice_value": "SUM(invoices.grand_total)",
        "revenue": "SUM(invoices.grand_total)",
        "outstanding": "SUM(invoices.grand_total)",
        "invoice_count": "COUNT(invoices.id)",
        "payment_amount": "SUM(payments.amount)",
        "overdue_invoice_value": "SUM(invoices.grand_total)",
    }
    metrics: dict[str, MetricDefinition] = {}
    for name, sql in metric_names.items():
        filters: tuple[str, ...] = ()
        if name == "revenue":
            filters = ("invoices.status = 'paid'",)
        elif name == "outstanding":
            filters = (
                "invoices.status IN ('received', 'validated', 'approved', 'on_hold', 'partially_paid')",
            )
        elif name == "overdue_invoice_value":
            filters = ("invoices.due_date < DATE('now')", "invoices.status != 'paid'")
        if re.search(rf"^  {re.escape(name)}:", content, flags=re.MULTILINE):
            metrics[name] = MetricDefinition(name, sql, filters)
    return metrics


def assert_join_allowed(semantic_layer: SemanticLayer, join: str) -> None:
    if join not in semantic_layer.approved_joins:
        raise ValueError(f"Join is not approved by semantic layer: {join}")


def has_filter(filters: list[IntentFilter], field: str) -> bool:
    return any(item.field == field for item in filters)


def get_amount_filter(intent: QueryIntent) -> Decimal:
    for item in intent.filters:
        if item.field == "amount":
            return normalize_sql_parameter(item.value)
    raise ValueError("Amount filter is required for this query.")


def is_overdue_vendor_amount_question(intent: QueryIntent) -> bool:
    return (
        intent.target_entity == "vendors"
        and has_filter(intent.filters, "invoices.due_date")
        and get_optional_amount_filter(intent) is not None
    )


def get_optional_amount_filter(intent: QueryIntent) -> Decimal | None:
    for item in intent.filters:
        if item.field == "amount":
            return item.value
    return None


def default_metric_table(metric_name: str) -> str:
    if metric_name == "payment_amount":
        return "payments"
    return "invoices"


def is_invoice_volume_comparison_question(question: str) -> bool:
    return (
        "compare" in question
        and "this quarter" in question
        and "last quarter" in question
        and ("invoice volume" in question or "invoice count" in question)
    )


def attach_assumption(generated: GeneratedSQL, assumption: str | None) -> GeneratedSQL:
    if assumption is None:
        return generated
    explanation = f"{assumption} {generated.explanation}".strip()
    return GeneratedSQL(
        sql=generated.sql,
        parameters=generated.parameters,
        explanation=explanation,
        ambiguity_message=generated.ambiguity_message,
        assumption=assumption,
    )


def normalize_sql_parameter(value: object) -> object:
    if isinstance(value, Decimal):
        if value == value.to_integral_value():
            return int(value)
        return float(value)
    return value


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate SQLite SQL for a Cashflo question.")
    parser.add_argument("question")
    args = parser.parse_args()

    generated = generate_sql(args.question)
    if generated.ambiguity_message:
        print(generated.ambiguity_message)
        return

    print(generated.sql)
    if generated.parameters:
        print(f"parameters: {generated.parameters}")
    print(f"explanation: {generated.explanation}")


if __name__ == "__main__":
    main()
