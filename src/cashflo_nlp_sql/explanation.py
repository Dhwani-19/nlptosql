"""Plain-English explanations for generated SQL queries."""

from __future__ import annotations

from dataclasses import dataclass

from cashflo_nlp_sql.nlu import QueryIntent, parse_question
from cashflo_nlp_sql.sql_validator import (
    extract_join_conditions,
    extract_table_references,
)


@dataclass(frozen=True)
class QueryExplanation:
    interpreted_as: str
    tables_used: tuple[str, ...]
    joins_applied: tuple[str, ...]
    filters_used: tuple[str, ...]
    metric_calculated: str | None
    assumption: str | None

    def to_text(self) -> str:
        parts = [self.interpreted_as]
        if self.joins_applied:
            parts.append(f"I connected the data using {join_phrase(self.joins_applied)}.")
        else:
            parts.append("No joins were needed because the required information is available in one table.")
        if self.filters_used:
            parts.append(f"I filtered for {', '.join(self.filters_used)}.")
        else:
            parts.append("No additional filters were needed.")
        if self.metric_calculated:
            parts.append(f"I calculated {self.metric_calculated}.")
        if self.assumption:
            parts.append(self.assumption)
        return " ".join(parts)


METRIC_LABELS = {
    "invoice_count": "invoice count",
    "revenue": "revenue as the total value of paid invoices",
    "outstanding": "the total unpaid invoice value",
    "total_invoice_value": "total invoice value",
    "payment_amount": "total payment amount",
}

TABLE_DESCRIPTIONS = {
    "vendors": "vendor details, including city, rating, payment terms, and watchlist status",
    "invoices": "invoice amounts, dates, due dates, and payment status",
    "purchase_orders": "purchase order ownership and department links",
    "departments": "department names and budget ownership",
    "products": "product names, categories, and standard rates",
    "invoice_line_items": "product-level amounts billed on invoices",
    "payments": "payments made against invoices",
}

FILTER_LABELS = {
    "vendors.is_watchlist = 1": "vendors marked for watchlist monitoring",
    "invoices.status = paid": "paid invoices",
    "invoices.status != paid": "invoices that are not fully paid",
    "invoices.due_date < today": "invoices past their due date",
    "departments.name = Engineering": "the Engineering department",
}


def build_explanation(
    question: str,
    sql: str,
    assumption: str | None = None,
    intent: QueryIntent | None = None,
) -> QueryExplanation:
    """Build a structured explanation from the question, intent, and SQL."""
    intent = intent or parse_question(question)
    tables_used = tuple(sorted(extract_table_references(sql)))
    joins_applied = tuple(f"{left} = {right}" for left, right in extract_join_conditions(sql))
    filters_used = tuple(format_intent_filter(item) for item in intent.filters)
    metric_calculated = infer_metric_label(intent, sql)

    return QueryExplanation(
        interpreted_as=interpret_intent(intent),
        tables_used=tables_used,
        joins_applied=joins_applied,
        filters_used=filters_used,
        metric_calculated=metric_calculated,
        assumption=assumption,
    )


def build_explanation_text(
    question: str,
    sql: str,
    assumption: str | None = None,
    intent: QueryIntent | None = None,
) -> str:
    return build_explanation(question, sql, assumption, intent).to_text()


def interpret_intent(intent: QueryIntent) -> str:
    if intent.target_entity == "vendors" and any(
        item.field == "vendors.is_watchlist" for item in intent.filters
    ):
        return (
            "I understood 'vendors on the watchlist' as vendors marked for risk "
            "or monitoring. I used the vendors table because it contains "
            "vendor details and the watchlist flag."
        )

    if intent.metric == "revenue":
        period = f" for {intent.date_range.expression}" if intent.date_range else ""
        return (
            f"I understood revenue{period} as the total value of invoices that have "
            "been paid."
        )

    if intent.metric == "outstanding":
        return (
            "I understood outstanding amount as invoice value that has not been "
            "fully paid yet."
        )

    if intent.ranking and intent.target_entity == "vendors":
        return (
            "I understood the request as ranking vendors by their total invoice "
            "value."
        )

    if (
        intent.target_entity == "vendors"
        and intent.ambiguity is not None
        and intent.ambiguity.issue == "top_vendors_metric"
    ):
        return (
            "I understood the request as ranking vendors by their total invoice "
            "value."
        )

    if intent.window_function and intent.window_function.function == "SUM_OVER":
        return (
            "I understood the request as calculating a running payment total for "
            "each vendor over time."
        )

    if intent.window_function and intent.window_function.function == "LAG":
        return (
            "I understood the request as showing each invoice with the previous "
            "invoice amount for the same vendor."
        )

    if intent.target_entity:
        return f"I understood the request as retrieving {intent.target_entity.replace('_', ' ')} records."

    return "I understood the request as a business question over the accounts payable data."


def format_intent_filter(item) -> str:
    value = item.value
    if isinstance(value, list):
        value = ", ".join(str(entry) for entry in value)
    raw_filter = f"{item.field} {item.operator} {value}"
    return FILTER_LABELS.get(raw_filter, raw_filter)


def infer_metric_label(intent: QueryIntent, sql: str) -> str | None:
    if intent.metric:
        return METRIC_LABELS.get(intent.metric, intent.metric.replace("_", " "))
    lowered_sql = sql.lower()
    for metric, label in METRIC_LABELS.items():
        if f" as {metric}" in lowered_sql:
            return label
    if "rank()" in lowered_sql and "sum(invoices.grand_total)" in lowered_sql:
        return "total invoice value"
    if "sum(payments.amount) over" in lowered_sql:
        return "running total payment amount"
    if "lag(invoices.grand_total)" in lowered_sql:
        return "previous invoice amount"
    return None


def join_phrase(joins: tuple[str, ...]) -> str:
    labels = []
    for join in joins:
        if join == "invoices.vendor_id = vendors.id":
            labels.append("invoices to their vendors")
        elif join == "invoices.po_id = purchase_orders.id":
            labels.append("invoices to their purchase orders")
        elif join == "purchase_orders.department_id = departments.id":
            labels.append("purchase orders to departments")
        elif join == "payments.invoice_id = invoices.id":
            labels.append("payments to their invoices")
        elif join == "invoice_line_items.invoice_id = invoices.id":
            labels.append("invoice line items to invoices")
        elif join == "invoice_line_items.product_id = products.id":
            labels.append("invoice line items to products")
        else:
            labels.append(join)
    return ", ".join(labels)
