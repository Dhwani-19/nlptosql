"""LLM-backed NLP-to-SQL pipeline using the semantic layer as context."""

from __future__ import annotations

import argparse
import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Protocol

from cashflo_nlp_sql.ambiguity import AmbiguityMode, resolve_ambiguity
from cashflo_nlp_sql.nlu import QueryIntent, parse_question
from cashflo_nlp_sql.sql_generator import generate_sql
from cashflo_nlp_sql.sql_validator import validate_sql


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SEMANTIC_LAYER_PATH = PROJECT_ROOT / "configs" / "semantic_layer.yaml"
DEFAULT_ENV_PATH = PROJECT_ROOT / ".env"


class LLMClient(Protocol):
    def generate(self, prompt: str) -> str:
        """Return model text for a prompt."""


@dataclass(frozen=True)
class LLMGeneratedSQL:
    sql: str
    explanation: str
    parameters: tuple[object, ...] = ()
    used_fallback: bool = False
    validation_errors: tuple[str, ...] = ()
    prompt: str = ""
    ambiguity_message: str | None = None
    assumption: str | None = None


class OpenAIResponsesClient:
    """Minimal OpenAI Responses API client using the standard library."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str = "https://api.openai.com/v1/responses",
        env_path: Path = DEFAULT_ENV_PATH,
    ) -> None:
        env_values = load_env_file(env_path)
        self.api_key = api_key or os.environ.get("OPENAI_API_KEY") or env_values.get("OPENAI_API_KEY")
        self.model = model or os.environ.get("OPENAI_MODEL") or env_values.get("OPENAI_MODEL") or "gpt-4.1-mini"
        self.base_url = base_url

    def generate(self, prompt: str) -> str:
        if not self.api_key:
            raise RuntimeError("OPENAI_API_KEY is required for LLM SQL generation.")

        payload = {
            "model": self.model,
            "input": prompt,
            "temperature": 0,
        }
        request = urllib.request.Request(
            self.base_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"OpenAI API request failed: {exc.code} {detail}") from exc

        return extract_response_text(data)


def generate_sql_with_llm(
    question: str,
    llm_client: LLMClient | None = None,
    semantic_layer_path: Path = DEFAULT_SEMANTIC_LAYER_PATH,
    allow_rule_based_fallback: bool = True,
    ambiguity_mode: AmbiguityMode = AmbiguityMode.ASK,
) -> LLMGeneratedSQL:
    """Generate SQL through an LLM, validate it, and optionally fallback to rules."""
    resolution = resolve_ambiguity(question, ambiguity_mode)
    if resolution.is_ambiguous and ambiguity_mode == AmbiguityMode.ASK:
        return LLMGeneratedSQL(
            sql="",
            explanation="The question is ambiguous, so SQL was not generated.",
            ambiguity_message=resolution.clarification_question,
        )

    effective_question = resolution.assumed_question or question
    intent = resolution.intent or parse_question(effective_question)
    semantic_layer_text = semantic_layer_path.read_text(encoding="utf-8")
    prompt = build_sql_generation_prompt(effective_question, intent, semantic_layer_text)
    client = llm_client or OpenAIResponsesClient()

    try:
        raw_response = client.generate(prompt)
        parsed = parse_llm_json_response(raw_response)
        sql = parsed["sql"].strip().rstrip(";")
        explanation = parsed["explanation"].strip()
    except Exception as exc:
        if not allow_rule_based_fallback:
            raise
        fallback = generate_sql(effective_question, ambiguity_mode=AmbiguityMode.ASSUME_DEFAULT)
        fallback_validation = validate_sql(fallback.sql)
        return LLMGeneratedSQL(
            sql=fallback.sql,
            parameters=fallback.parameters,
            explanation=f"LLM generation failed, used rule-based fallback. Reason: {exc}",
            used_fallback=True,
            validation_errors=fallback_validation.errors,
            prompt=prompt,
            assumption=resolution.assumption_explanation,
        )

    validation = validate_sql(sql)
    if validation.is_valid:
        return LLMGeneratedSQL(
            sql=sql,
            explanation=explanation,
            prompt=prompt,
            assumption=resolution.assumption_explanation,
        )

    if allow_rule_based_fallback:
        fallback = generate_sql(effective_question, ambiguity_mode=AmbiguityMode.ASSUME_DEFAULT)
        fallback_validation = validate_sql(fallback.sql)
        return LLMGeneratedSQL(
            sql=fallback.sql,
            parameters=fallback.parameters,
            explanation=(
                "LLM SQL failed validation, used rule-based fallback. "
                f"Validation errors: {'; '.join(validation.errors)}"
            ),
            used_fallback=True,
            validation_errors=validation.errors + fallback_validation.errors,
            prompt=prompt,
            assumption=resolution.assumption_explanation,
        )

    return LLMGeneratedSQL(
        sql=sql,
        explanation=explanation,
        validation_errors=validation.errors,
        prompt=prompt,
        assumption=resolution.assumption_explanation,
    )


def build_sql_generation_prompt(
    question: str,
    intent: QueryIntent,
    semantic_layer_text: str,
) -> str:
    """Build the prompt that asks the LLM to generate validated SQLite SQL."""
    return f"""You are an expert SQLite analyst for a B2B accounts payable platform.

Generate exactly one read-only SQLite SELECT query for the user's question.

Use only the semantic layer below. Do not invent tables, columns, joins, metrics, or status values.
Use approved relationships and join paths from the semantic layer.
Use metric definitions exactly as described.
Use parameter-free SQL for date expressions when possible, but keep SQL read-only.
Do not include markdown.

Return only valid JSON with this shape:
{{
  "sql": "SELECT ...",
  "explanation": "Plain-English explanation of how the question was interpreted."
}}

Safety rules:
- Only SELECT statements are allowed.
- Do not generate INSERT, UPDATE, DELETE, DROP, ALTER, CREATE, PRAGMA, VACUUM, ATTACH, or DETACH.
- Generate a single SQL statement.
- Prefer explicit JOIN syntax.
- Use LIMIT 100 for detail/list queries unless the user asks for an aggregate or ranking.

Parsed intent:
{json.dumps(intent_to_json(intent), indent=2)}

Semantic layer:
{semantic_layer_text}

User question:
{question}
"""


def intent_to_json(intent: QueryIntent) -> dict[str, object]:
    return {
        "target_entity": intent.target_entity,
        "metric": intent.metric,
        "filters": [json_safe_dataclass_dict(filter_item) for filter_item in intent.filters],
        "date_range": None if intent.date_range is None else intent.date_range.__dict__,
        "grouping": intent.grouping,
        "sorting": None if intent.sorting is None else intent.sorting.__dict__,
        "ranking": None if intent.ranking is None else intent.ranking.__dict__,
        "window_function": None
        if intent.window_function is None
        else intent.window_function.__dict__,
        "ambiguity": None if intent.ambiguity is None else intent.ambiguity.__dict__,
    }


def json_safe_dataclass_dict(item) -> dict[str, object]:
    return {key: json_safe_value(value) for key, value in item.__dict__.items()}


def json_safe_value(value: object) -> object:
    if isinstance(value, Decimal):
        if value == value.to_integral_value():
            return int(value)
        return float(value)
    if isinstance(value, list):
        return [json_safe_value(item) for item in value]
    if isinstance(value, tuple):
        return [json_safe_value(item) for item in value]
    if isinstance(value, dict):
        return {key: json_safe_value(item) for key, item in value.items()}
    return value


def parse_llm_json_response(raw_response: str) -> dict[str, str]:
    cleaned = raw_response.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        cleaned = cleaned.removeprefix("json").strip()
    parsed = json.loads(cleaned)
    if not isinstance(parsed, dict):
        raise ValueError("LLM response must be a JSON object.")
    if not isinstance(parsed.get("sql"), str) or not isinstance(parsed.get("explanation"), str):
        raise ValueError("LLM response must include string fields: sql and explanation.")
    return {"sql": parsed["sql"], "explanation": parsed["explanation"]}


def extract_response_text(data: dict[str, object]) -> str:
    if isinstance(data.get("output_text"), str):
        return data["output_text"]

    output = data.get("output")
    if isinstance(output, list):
        text_parts: list[str] = []
        for item in output:
            if not isinstance(item, dict):
                continue
            content = item.get("content")
            if not isinstance(content, list):
                continue
            for content_item in content:
                if isinstance(content_item, dict) and isinstance(content_item.get("text"), str):
                    text_parts.append(content_item["text"])
        if text_parts:
            return "\n".join(text_parts)

    raise ValueError("Could not extract text from OpenAI response.")


def load_env_file(path: Path = DEFAULT_ENV_PATH) -> dict[str, str]:
    """Load simple KEY=VALUE pairs from a .env file without overriding os.environ."""
    if not path.exists():
        return {}

    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate SQLite SQL using an LLM.")
    parser.add_argument("question")
    parser.add_argument("--show-prompt", action="store_true")
    parser.add_argument(
        "--assume-default",
        action="store_true",
        help="Use semantic-layer default assumptions for ambiguous questions.",
    )
    args = parser.parse_args()

    generated = generate_sql_with_llm(
        args.question,
        ambiguity_mode=AmbiguityMode.ASSUME_DEFAULT if args.assume_default else AmbiguityMode.ASK,
    )
    if generated.ambiguity_message:
        print(generated.ambiguity_message)
        return
    if args.show_prompt:
        print(generated.prompt)
        print("\n---\n")
    print(generated.sql)
    if generated.parameters:
        print(f"parameters: {generated.parameters}")
    print(f"explanation: {generated.explanation}")
    if generated.assumption:
        print(f"assumption: {generated.assumption}")
    if generated.validation_errors:
        print(f"validation_errors: {generated.validation_errors}")


if __name__ == "__main__":
    main()
