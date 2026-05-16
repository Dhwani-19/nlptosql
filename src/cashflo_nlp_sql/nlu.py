"""Rule-based natural-language understanding for Cashflo questions."""

from __future__ import annotations

import re
import argparse
from dataclasses import dataclass, field
from decimal import Decimal


ENTITY_SYNONYMS = {
    "invoices": ("invoice", "invoices", "bill", "bills", "payable", "payables"),
    "vendors": ("vendor", "vendors", "supplier", "suppliers"),
    "products": ("product", "products", "item", "items", "sku"),
    "payments": ("payment", "payments", "paid", "payout", "payouts"),
    "departments": ("department", "departments", "team", "teams", "function"),
    "purchase_orders": ("purchase order", "purchase orders", "po", "pos"),
    "grns": ("grn", "grns", "goods receipt", "goods receipts"),
}

KNOWN_DEPARTMENTS = ("engineering", "operations", "marketing", "hr")
KNOWN_STATUSES = (
    "received",
    "validated",
    "approved",
    "rejected",
    "on_hold",
    "paid",
    "partially_paid",
)


@dataclass(frozen=True)
class IntentFilter:
    field: str
    operator: str
    value: object
    source_text: str


@dataclass(frozen=True)
class DateRangeIntent:
    expression: str
    date_column_hint: str


@dataclass(frozen=True)
class SortingIntent:
    field: str
    direction: str = "desc"
    limit: int | None = None


@dataclass(frozen=True)
class RankingIntent:
    partition_by: str | None = None
    order_by: str | None = None
    function: str = "RANK"


@dataclass(frozen=True)
class WindowIntent:
    function: str
    partition_by: str | None
    order_by: str | None
    target_metric: str | None


@dataclass(frozen=True)
class Ambiguity:
    issue: str
    clarification_question: str
    assumptions: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class QueryIntent:
    original_question: str
    target_entity: str | None
    metric: str | None
    filters: list[IntentFilter] = field(default_factory=list)
    date_range: DateRangeIntent | None = None
    grouping: list[str] = field(default_factory=list)
    sorting: SortingIntent | None = None
    ranking: RankingIntent | None = None
    window_function: WindowIntent | None = None
    ambiguity: Ambiguity | None = None


def parse_question(question: str) -> QueryIntent:
    """Break a user question into structured intent for SQL generation."""
    normalized = normalize_question(question)

    target_entity = identify_target_entity(normalized)
    metric = identify_metric(normalized)
    filters = identify_filters(normalized)
    date_range = identify_date_range(normalized, target_entity)
    grouping = identify_grouping(normalized)
    sorting = identify_sorting(normalized, metric)
    ranking = identify_ranking(normalized, metric)
    window_function = identify_window_function(normalized, metric)
    ambiguity = identify_ambiguity(normalized)

    return QueryIntent(
        original_question=question,
        target_entity=target_entity,
        metric=metric,
        filters=filters,
        date_range=date_range,
        grouping=grouping,
        sorting=sorting,
        ranking=ranking,
        window_function=window_function,
        ambiguity=ambiguity,
    )


def normalize_question(question: str) -> str:
    return re.sub(r"\s+", " ", question.strip().lower())


def identify_target_entity(normalized_question: str) -> str | None:
    entity_positions: list[tuple[int, str]] = []
    for entity, synonyms in ENTITY_SYNONYMS.items():
        positions = [
            normalized_question.find(synonym)
            for synonym in synonyms
            if contains_phrase(normalized_question, synonym)
        ]
        if positions:
            entity_positions.append((min(positions), entity))
    if entity_positions:
        return sorted(entity_positions)[0][1]
    if "revenue" in normalized_question or "outstanding" in normalized_question:
        return "invoices"
    return None


def identify_metric(normalized_question: str) -> str | None:
    if contains_phrase(normalized_question, "revenue"):
        return "revenue"
    if any(contains_phrase(normalized_question, phrase) for phrase in ("outstanding", "unpaid")):
        return "outstanding"
    if contains_phrase(normalized_question, "vendor rating") or contains_phrase(normalized_question, "by rating"):
        return "vendor_rating"
    if contains_phrase(normalized_question, "invoice count") and mentions_entity(normalized_question, "vendors"):
        return "invoice_count"
    if any(contains_phrase(normalized_question, phrase) for phrase in ("how many", "count", "volume", "number of")):
        if mentions_entity(normalized_question, "invoices"):
            return "invoice_count"
        return "count"
    if mentions_entity(normalized_question, "payments") or contains_phrase(normalized_question, "paid amount"):
        return "payment_amount"
    if any(contains_phrase(normalized_question, phrase) for phrase in ("invoice value", "invoiced value", "invoice amount")):
        return "total_invoice_value"
    if contains_phrase(normalized_question, "total") and (
        contains_phrase(normalized_question, "invoice") or contains_phrase(normalized_question, "bill")
    ):
        return "total_invoice_value"
    return None


def identify_filters(normalized_question: str) -> list[IntentFilter]:
    filters: list[IntentFilter] = []

    if contains_phrase(normalized_question, "watchlist"):
        filters.append(IntentFilter("vendors.is_watchlist", "=", 1, "watchlist"))

    if contains_phrase(normalized_question, "unpaid") or contains_phrase(normalized_question, "not paid"):
        filters.append(
            IntentFilter(
                "invoices.status",
                "IN",
                ["received", "validated", "approved", "on_hold", "partially_paid"],
                "unpaid",
            )
        )

    if contains_phrase(normalized_question, "paid") and not contains_phrase(normalized_question, "unpaid"):
        filters.append(IntentFilter("invoices.status", "=", "paid", "paid"))

    if contains_phrase(normalized_question, "overdue") or contains_phrase(normalized_question, "past due"):
        filters.append(IntentFilter("invoices.due_date", "<", "today", "overdue"))
        filters.append(IntentFilter("invoices.status", "!=", "paid", "overdue"))

    for status in KNOWN_STATUSES:
        text_status = status.replace("_", " ")
        if contains_phrase(normalized_question, text_status):
            filters.append(IntentFilter("invoices.status", "=", status, text_status))

    for department in KNOWN_DEPARTMENTS:
        if contains_phrase(normalized_question, department):
            filters.append(IntentFilter("departments.name", "=", department.title(), department))

    amount = extract_amount(normalized_question)
    if amount is not None:
        operator = ">" if any(word in normalized_question for word in ("greater than", "above", "over", "more than")) else "="
        filters.append(IntentFilter("amount", operator, amount, "amount"))

    return filters


def identify_date_range(
    normalized_question: str,
    target_entity: str | None,
) -> DateRangeIntent | None:
    date_column_hint = infer_date_column_hint(normalized_question, target_entity)
    for expression in (
        "last month",
        "this month",
        "last quarter",
        "this quarter",
        "year to date",
        "ytd",
        "today",
        "yesterday",
    ):
        if contains_phrase(normalized_question, expression):
            normalized_expression = "year to date" if expression == "ytd" else expression
            return DateRangeIntent(normalized_expression, date_column_hint)
    return None


def identify_grouping(normalized_question: str) -> list[str]:
    grouping: list[str] = []
    group_patterns = {
        "vendors": ("by vendor", "by vendors", "per vendor", "for each vendor", "by supplier"),
        "departments": ("by department", "by departments", "per department", "for each department"),
        "products": ("by product", "by products", "per product", "for each product"),
        "companies": ("by company", "by companies", "per company"),
    }
    for group, patterns in group_patterns.items():
        if any(contains_phrase(normalized_question, pattern) for pattern in patterns):
            grouping.append(group)
    if contains_phrase(normalized_question, "rank") and mentions_entity(normalized_question, "vendors"):
        grouping.append("vendors")
    return grouping


def identify_sorting(normalized_question: str, metric: str | None) -> SortingIntent | None:
    limit = extract_limit(normalized_question)
    if any(contains_phrase(normalized_question, phrase) for phrase in ("highest", "top", "rank")):
        return SortingIntent(metric or "value", "desc", limit)
    if any(contains_phrase(normalized_question, phrase) for phrase in ("lowest", "bottom")):
        return SortingIntent(metric or "value", "asc", limit)
    if limit is not None:
        return SortingIntent(metric or "value", "desc", limit)
    return None


def identify_ranking(normalized_question: str, metric: str | None) -> RankingIntent | None:
    if contains_phrase(normalized_question, "rank"):
        order_by = metric or "total_invoice_value"
        return RankingIntent(order_by=order_by, function="RANK")
    return None


def identify_window_function(normalized_question: str, metric: str | None) -> WindowIntent | None:
    if contains_phrase(normalized_question, "running total"):
        partition_by = "vendors" if contains_phrase(normalized_question, "vendor") else None
        order_by = "payments.payment_date" if contains_phrase(normalized_question, "payment") else "invoices.invoice_date"
        return WindowIntent("SUM_OVER", partition_by, order_by, metric or "payment_amount")

    if contains_phrase(normalized_question, "previous"):
        partition_by = "vendors" if contains_phrase(normalized_question, "vendor") else None
        return WindowIntent("LAG", partition_by, "invoices.invoice_date", metric or "total_invoice_value")

    return None


def identify_ambiguity(normalized_question: str) -> Ambiguity | None:
    if contains_phrase(normalized_question, "top") and contains_phrase(
        normalized_question, "product"
    ) and not any(
        contains_phrase(normalized_question, phrase)
        for phrase in ("invoice value", "invoiced value", "quantity", "count")
    ):
        return Ambiguity(
            issue="top_products_metric",
            clarification_question=(
                "Do you mean top products by invoiced value, quantity, or invoice count?"
            ),
            assumptions=["Default assumption, if forced, is top products by total invoiced value."],
        )

    asks_top_vendors = contains_phrase(normalized_question, "top") and (
        mentions_entity(normalized_question, "vendors")
    )
    has_metric_hint = any(
        contains_phrase(normalized_question, phrase)
        for phrase in (
            "by value",
            "invoice value",
            "invoice count",
            "by count",
            "by rating",
            "payment amount",
            "paid amount",
        )
    )
    if asks_top_vendors and not has_metric_hint:
        return Ambiguity(
            issue="top_vendors_metric",
            clarification_question=(
                "Do you mean top vendors by invoice value, invoice count, rating, or payment amount?"
            ),
            assumptions=["Default assumption, if forced, is top vendors by total invoice value."],
        )
    return None


def infer_date_column_hint(normalized_question: str, target_entity: str | None) -> str:
    if contains_phrase(normalized_question, "due") or contains_phrase(normalized_question, "overdue"):
        return "invoices.due_date"
    if contains_phrase(normalized_question, "payment"):
        return "payments.payment_date"
    if target_entity == "purchase_orders":
        return "purchase_orders.po_date"
    if target_entity == "grns":
        return "grns.grn_date"
    if target_entity == "vendors":
        return "vendors.onboarded_date"
    return "invoices.invoice_date"


def extract_limit(normalized_question: str) -> int | None:
    match = re.search(r"\btop\s+(\d+)\b", normalized_question)
    if match:
        return int(match.group(1))
    return None


def extract_amount(normalized_question: str) -> Decimal | None:
    if re.search(r"\btop\s+\d+\b", normalized_question):
        without_top_limit = re.sub(r"\btop\s+\d+\b", "", normalized_question)
        normalized_question = without_top_limit
    match = re.search(r"(?:inr|rs\.?|₹)?\s*(\d[\d,]*(?:\.\d+)?)", normalized_question)
    if not match:
        return None
    return Decimal(match.group(1).replace(",", ""))


def contains_phrase(text: str, phrase: str) -> bool:
    escaped = re.escape(phrase.lower())
    return bool(re.search(rf"(?<!\w){escaped}(?!\w)", text))


def mentions_entity(text: str, entity: str) -> bool:
    return any(contains_phrase(text, synonym) for synonym in ENTITY_SYNONYMS[entity])


def main() -> None:
    parser = argparse.ArgumentParser(description="Parse a Cashflo business question into intent.")
    parser.add_argument("question")
    args = parser.parse_args()

    print(parse_question(args.question))


if __name__ == "__main__":
    main()
