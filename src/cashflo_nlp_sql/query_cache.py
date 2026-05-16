"""SQLite-backed cache for previously generated query SQL."""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path

from cashflo_nlp_sql.database import DEFAULT_DB_PATH
from cashflo_nlp_sql.nlu import QueryIntent, parse_question
from cashflo_nlp_sql.sql_validator import validate_sql


DEFAULT_CACHE_PATH = Path(__file__).resolve().parents[2] / "data" / "query_cache.db"


@dataclass(frozen=True)
class CacheEntry:
    id: int
    question: str
    normalized_question: str
    intent_signature: str
    sql: str
    parameters: tuple[object, ...]
    explanation: str


@dataclass(frozen=True)
class CacheLookupResult:
    hit_type: str
    entry: CacheEntry | None = None


def initialize_query_cache(cache_path: Path = DEFAULT_CACHE_PATH) -> None:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(cache_path) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS query_cache (
                id INTEGER PRIMARY KEY,
                question TEXT NOT NULL,
                normalized_question TEXT NOT NULL UNIQUE,
                intent_signature TEXT NOT NULL,
                sql TEXT NOT NULL,
                parameters_json TEXT NOT NULL,
                explanation TEXT,
                usage_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                last_used_at TEXT
            )
            """
        )


def lookup_cached_query(
    question: str,
    cache_path: Path = DEFAULT_CACHE_PATH,
    db_path: Path = DEFAULT_DB_PATH,
    similarity_threshold: float = 0.85,
) -> CacheLookupResult:
    initialize_query_cache(cache_path)
    normalized_question = normalize_question_for_cache(question)
    intent_signature = build_intent_signature(parse_question(question))

    with sqlite3.connect(cache_path) as connection:
        exact = connection.execute(
            """
            SELECT id, question, normalized_question, intent_signature, sql,
                   parameters_json, COALESCE(explanation, '')
            FROM query_cache
            WHERE normalized_question = ?
            """,
            (normalized_question,),
        ).fetchone()
        if exact:
            entry = row_to_cache_entry(exact)
            if validate_sql(entry.sql, db_path).is_valid:
                mark_cache_used(connection, entry.id)
                return CacheLookupResult("exact", entry)

        rows = connection.execute(
            """
            SELECT id, question, normalized_question, intent_signature, sql,
                   parameters_json, COALESCE(explanation, '')
            FROM query_cache
            ORDER BY last_used_at DESC, usage_count DESC, id DESC
            """
        ).fetchall()

        for row in rows:
            entry = row_to_cache_entry(row)
            if entry.intent_signature == intent_signature and validate_sql(entry.sql, db_path).is_valid:
                mark_cache_used(connection, entry.id)
                return CacheLookupResult("intent", entry)

        for row in rows:
            entry = row_to_cache_entry(row)
            similarity = SequenceMatcher(
                None,
                normalized_question,
                entry.normalized_question,
            ).ratio()
            if similarity >= similarity_threshold and validate_sql(entry.sql, db_path).is_valid:
                mark_cache_used(connection, entry.id)
                return CacheLookupResult("similar", entry)

    return CacheLookupResult("miss")


def store_cached_query(
    question: str,
    sql: str,
    parameters: tuple[object, ...] = (),
    explanation: str = "",
    cache_path: Path = DEFAULT_CACHE_PATH,
) -> None:
    initialize_query_cache(cache_path)
    normalized_question = normalize_question_for_cache(question)
    intent_signature = build_intent_signature(parse_question(question))
    now = datetime.utcnow().isoformat(timespec="seconds")

    with sqlite3.connect(cache_path) as connection:
        connection.execute(
            """
            INSERT INTO query_cache (
                question, normalized_question, intent_signature, sql,
                parameters_json, explanation, usage_count, created_at, last_used_at
            )
            VALUES (?, ?, ?, ?, ?, ?, 0, ?, NULL)
            ON CONFLICT(normalized_question) DO UPDATE SET
                question = excluded.question,
                intent_signature = excluded.intent_signature,
                sql = excluded.sql,
                parameters_json = excluded.parameters_json,
                explanation = excluded.explanation
            """,
            (
                question,
                normalized_question,
                intent_signature,
                sql,
                json.dumps(parameters),
                explanation,
                now,
            ),
        )


def normalize_question_for_cache(question: str) -> str:
    normalized = question.lower()
    replacements = {
        "bills": "invoices",
        "bill": "invoice",
        "suppliers": "vendors",
        "supplier": "vendor",
        "outstanding": "unpaid",
    }
    for source, target in replacements.items():
        normalized = re.sub(rf"\b{re.escape(source)}\b", target, normalized)
    normalized = re.sub(r"[^a-z0-9]+", " ", normalized)
    return re.sub(r"\s+", " ", normalized).strip()


def build_intent_signature(intent: QueryIntent) -> str:
    data = {
        "target_entity": intent.target_entity,
        "metric": intent.metric,
        "filters": [
            {
                "field": item.field,
                "operator": item.operator,
                "source_text": item.source_text,
            }
            for item in intent.filters
            if item.field != "amount"
        ],
        "date_range": None if intent.date_range is None else intent.date_range.expression,
        "grouping": intent.grouping,
        "sorting": None
        if intent.sorting is None
        else {
            "field": intent.sorting.field,
            "direction": intent.sorting.direction,
            "limit": intent.sorting.limit,
        },
        "ranking": None if intent.ranking is None else intent.ranking.function,
        "window_function": None
        if intent.window_function is None
        else intent.window_function.function,
    }
    return json.dumps(data, sort_keys=True)


def row_to_cache_entry(row) -> CacheEntry:
    return CacheEntry(
        id=row[0],
        question=row[1],
        normalized_question=row[2],
        intent_signature=row[3],
        sql=row[4],
        parameters=tuple(json.loads(row[5])),
        explanation=row[6],
    )


def mark_cache_used(connection: sqlite3.Connection, cache_id: int) -> None:
    connection.execute(
        """
        UPDATE query_cache
        SET usage_count = usage_count + 1,
            last_used_at = ?
        WHERE id = ?
        """,
        (datetime.utcnow().isoformat(timespec="seconds"), cache_id),
    )
