"""Validated SQLite query execution and result formatting."""

from __future__ import annotations

import argparse
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path

from cashflo_nlp_sql.ambiguity import (
    AmbiguityMode,
    apply_clarification_answer,
    resolve_ambiguity,
)
from cashflo_nlp_sql.database import DEFAULT_DB_PATH
from cashflo_nlp_sql.explanation import build_explanation_text
from cashflo_nlp_sql.llm_sql_engine import LLMGeneratedSQL, generate_sql_with_llm
from cashflo_nlp_sql.nlu import IntentFilter, parse_question
from cashflo_nlp_sql.query_cache import DEFAULT_CACHE_PATH, lookup_cached_query, store_cached_query
from cashflo_nlp_sql.sql_validator import validate_sql


@dataclass(frozen=True)
class QueryExecutionResult:
    sql: str
    columns: tuple[str, ...] = ()
    rows: tuple[tuple[object, ...], ...] = ()
    row_count: int = 0
    applied_filters: tuple[str, ...] = ()
    status: str = "not_executed"
    explanation: str = ""
    parameters: tuple[object, ...] = ()
    validation_errors: tuple[str, ...] = ()
    ambiguity_message: str | None = None
    assumption: str | None = None
    cache_status: str = "miss"


def execute_validated_sql(
    sql: str,
    parameters: tuple[object, ...] = (),
    explanation: str = "",
    applied_filters: tuple[str, ...] = (),
    db_path: Path = DEFAULT_DB_PATH,
) -> QueryExecutionResult:
    """Validate SQL, execute it against SQLite, and return structured results."""
    validation = validate_sql(sql, db_path)
    if not validation.is_valid:
        return QueryExecutionResult(
            sql=sql,
            status="validation_failed",
            explanation=explanation,
            parameters=parameters,
            applied_filters=applied_filters,
            validation_errors=validation.errors,
        )

    try:
        with sqlite3.connect(db_path) as connection:
            cursor = connection.execute(sql, parameters)
            columns = tuple(description[0] for description in cursor.description or ())
            rows = tuple(tuple(row) for row in cursor.fetchall())
    except sqlite3.Error as exc:
        return QueryExecutionResult(
            sql=sql,
            status="execution_failed",
            explanation=explanation,
            parameters=parameters,
            applied_filters=applied_filters,
            validation_errors=(str(exc),),
        )

    return QueryExecutionResult(
        sql=sql,
        columns=columns,
        rows=rows,
        row_count=len(rows),
        applied_filters=applied_filters,
        status="success",
        explanation=explanation,
        parameters=parameters,
    )


def answer_question(
    question: str,
    ambiguity_mode: AmbiguityMode = AmbiguityMode.ASK,
    db_path: Path = DEFAULT_DB_PATH,
    cache_path: Path = DEFAULT_CACHE_PATH,
) -> QueryExecutionResult:
    """Run the full question-to-SQL-to-results pipeline."""
    parsed_intent = parse_question(question)
    if parsed_intent.ambiguity is None:
        cached = lookup_cached_query(question, cache_path=cache_path, db_path=db_path)
        if cached.entry is not None:
            result = execute_validated_sql(
                cached.entry.sql,
                cached.entry.parameters,
                build_explanation_text(question, cached.entry.sql),
                applied_filters=tuple(format_filter(item) for item in parsed_intent.filters),
                db_path=db_path,
            )
            return QueryExecutionResult(
                sql=result.sql,
                columns=result.columns,
                rows=result.rows,
                row_count=result.row_count,
                applied_filters=result.applied_filters,
                status=result.status,
                explanation=result.explanation,
                parameters=result.parameters,
                validation_errors=result.validation_errors,
                cache_status=cached.hit_type,
            )

    generated = generate_sql_with_llm(question, ambiguity_mode=ambiguity_mode)
    if generated.ambiguity_message:
        return QueryExecutionResult(
            sql="",
            status="clarification_required",
            explanation=generated.explanation,
            ambiguity_message=generated.ambiguity_message,
        )

    result = execute_generated_sql(generated, question, db_path)
    if result.status == "success":
        store_cached_query(question, result.sql, result.parameters, result.explanation, cache_path)
    return QueryExecutionResult(
        sql=result.sql,
        columns=result.columns,
        rows=result.rows,
        row_count=result.row_count,
        applied_filters=result.applied_filters,
        status=result.status,
        explanation=result.explanation,
        parameters=result.parameters,
        validation_errors=result.validation_errors,
        assumption=generated.assumption,
        cache_status="miss",
    )


def execute_generated_sql(
    generated: LLMGeneratedSQL,
    question: str,
    db_path: Path = DEFAULT_DB_PATH,
) -> QueryExecutionResult:
    explanation = build_explanation_text(
        question,
        generated.sql,
        assumption=generated.assumption,
    )

    return execute_validated_sql(
        generated.sql,
        generated.parameters,
        explanation,
        applied_filters=tuple(format_filter(item) for item in parse_question(question).filters),
        db_path=db_path,
    )


def format_filter(item: IntentFilter) -> str:
    return f"{item.field} {item.operator} {item.value}"


def format_result_table(result: QueryExecutionResult, max_rows: int = 20) -> str:
    """Render a query result in a clean plain-text table-like format."""
    lines: list[str] = [
        f"Status: {result.status}",
        f"Row count: {result.row_count}",
    ]

    if result.assumption:
        lines.append(f"Assumption: {result.assumption}")
    if result.ambiguity_message:
        lines.append(f"Clarification: {result.ambiguity_message}")
    if result.applied_filters:
        lines.append("Applied filters: " + ", ".join(result.applied_filters))
    if result.validation_errors:
        lines.append("Validation errors: " + "; ".join(result.validation_errors))
    lines.append(f"Cache: {result.cache_status}")

    lines.extend(["", "SQL:", result.sql or "(not generated)"])

    if result.parameters:
        lines.append(f"Parameters: {result.parameters}")
    if result.explanation:
        lines.extend(["", "Explanation:", result.explanation])

    if not result.columns:
        return "\n".join(lines)

    lines.extend(["", "Results:"])
    lines.extend(render_table(result.columns, result.rows[:max_rows]))
    if result.row_count > max_rows:
        lines.append(f"... {result.row_count - max_rows} more rows")
    return "\n".join(lines)


def render_table(columns: tuple[str, ...], rows: tuple[tuple[object, ...], ...]) -> list[str]:
    string_rows = [[format_cell(value) for value in row] for row in rows]
    widths = [
        max(len(column), *(len(row[index]) for row in string_rows)) if string_rows else len(column)
        for index, column in enumerate(columns)
    ]

    header = " | ".join(column.ljust(widths[index]) for index, column in enumerate(columns))
    separator = "-+-".join("-" * width for width in widths)
    body = [
        " | ".join(row[index].ljust(widths[index]) for index in range(len(columns)))
        for row in string_rows
    ]
    return [header, separator, *body]


def format_cell(value: object) -> str:
    if value is None:
        return ""
    return str(value)


def main() -> None:
    parser = argparse.ArgumentParser(description="Answer a Cashflo question with validated SQL.")
    parser.add_argument("question")
    parser.add_argument(
        "--assume-default",
        action="store_true",
        help="Use semantic-layer default assumptions for ambiguous questions.",
    )
    parser.add_argument(
        "--no-interactive-clarification",
        action="store_true",
        help="Print clarification and exit instead of waiting for an answer.",
    )
    args = parser.parse_args()

    ambiguity_mode = AmbiguityMode.ASSUME_DEFAULT if args.assume_default else AmbiguityMode.ASK
    question = args.question
    if ambiguity_mode == AmbiguityMode.ASK and not args.no_interactive_clarification:
        resolution = resolve_ambiguity(question, AmbiguityMode.ASK)
        if resolution.is_ambiguous and resolution.clarification_question:
            print(resolution.clarification_question)
            print("> ", end="", flush=True)
            answer = sys.stdin.readline().strip()
            if not answer:
                print("No clarification provided. Exiting.")
                return
            question = apply_clarification_answer(
                question,
                answer,
                resolution.intent.ambiguity.issue if resolution.intent and resolution.intent.ambiguity else "",
            )
            ambiguity_mode = AmbiguityMode.ASSUME_DEFAULT

    result = answer_question(
        question,
        ambiguity_mode=ambiguity_mode,
    )
    print(format_result_table(result))


if __name__ == "__main__":
    main()
