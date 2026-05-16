"""Clarification and default-assumption handling for ambiguous questions."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from cashflo_nlp_sql.nlu import QueryIntent, parse_question


class AmbiguityMode(str, Enum):
    ASK = "ask"
    ASSUME_DEFAULT = "assume_default"


@dataclass(frozen=True)
class AmbiguityResolution:
    is_ambiguous: bool
    clarification_question: str | None = None
    assumed_question: str | None = None
    assumption_explanation: str | None = None
    intent: QueryIntent | None = None


TOP_VENDOR_CLARIFICATION = (
    "Do you mean top vendors by total invoice value, invoice count, "
    "vendor rating, or payment volume?"
)


def resolve_ambiguity(
    question: str,
    mode: AmbiguityMode = AmbiguityMode.ASK,
) -> AmbiguityResolution:
    """Resolve or surface ambiguity before SQL generation."""
    intent = parse_question(question)
    if intent.ambiguity is None:
        return AmbiguityResolution(is_ambiguous=False, intent=intent)

    if mode == AmbiguityMode.ASK:
        return AmbiguityResolution(
            is_ambiguous=True,
            clarification_question=clarification_for_issue(intent.ambiguity.issue),
            intent=intent,
        )

    assumed_question = apply_default_assumption(question, intent.ambiguity.issue)
    return AmbiguityResolution(
        is_ambiguous=True,
        assumed_question=assumed_question,
        assumption_explanation=assumption_for_issue(intent.ambiguity.issue),
        intent=parse_question(assumed_question),
    )


def clarification_for_issue(issue: str) -> str:
    if issue == "top_vendors_metric":
        return TOP_VENDOR_CLARIFICATION
    return "Can you clarify what metric or business meaning you want to use?"


def assumption_for_issue(issue: str) -> str:
    if issue == "top_vendors_metric":
        return 'I assumed "top vendors" means vendors with the highest total invoice value.'
    return "I used the default business interpretation from the semantic layer."


def apply_default_assumption(question: str, issue: str) -> str:
    if issue == "top_vendors_metric":
        return f"{question.rstrip(' ?') } by total invoice value"
    return question


def apply_clarification_answer(question: str, answer: str, issue: str) -> str:
    """Convert a user's clarification answer into a clarified question."""
    normalized_answer = answer.strip().lower()
    if issue == "top_vendors_metric":
        if "count" in normalized_answer or "number" in normalized_answer:
            return f"{question.rstrip(' ?')} by invoice count"
        if "rating" in normalized_answer:
            return f"{question.rstrip(' ?')} by vendor rating"
        if "payment" in normalized_answer or "volume" in normalized_answer:
            return f"{question.rstrip(' ?')} by payment amount"
        if "value" in normalized_answer or "amount" in normalized_answer or "invoice" in normalized_answer:
            return f"{question.rstrip(' ?')} by total invoice value"
    return f"{question.rstrip(' ?')} by {answer.strip()}"
