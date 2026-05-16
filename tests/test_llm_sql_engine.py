import unittest
from typing import Union
from pathlib import Path
import tempfile

from cashflo_nlp_sql.ambiguity import AmbiguityMode
from cashflo_nlp_sql.llm_sql_engine import (
    OpenAIResponsesClient,
    build_sql_generation_prompt,
    generate_sql_with_llm,
    load_env_file,
    parse_llm_json_response,
)
from cashflo_nlp_sql.nlu import parse_question
from cashflo_nlp_sql.sql_validator import validate_sql


class FakeLLMClient:
    def __init__(self, response: Union[str, Exception]) -> None:
        self.response = response
        self.last_prompt = ""

    def generate(self, prompt: str) -> str:
        self.last_prompt = prompt
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


class LLMSQLEngineTests(unittest.TestCase):
    def test_prompt_contains_question_intent_semantic_layer_and_safety_rules(self) -> None:
        intent = parse_question("What was our revenue last quarter?")
        prompt = build_sql_generation_prompt(
            "What was our revenue last quarter?",
            intent,
            "tables:\n  invoices:\nmetrics:\n  revenue:\n",
        )

        self.assertIn("What was our revenue last quarter?", prompt)
        self.assertIn('"metric": "revenue"', prompt)
        self.assertIn("Semantic layer:", prompt)
        self.assertIn("Only SELECT statements are allowed", prompt)

    def test_prompt_serializes_decimal_amount_filters(self) -> None:
        intent = parse_question("Which vendors have overdue invoices greater than INR 1,00,000?")

        prompt = build_sql_generation_prompt(
            "Which vendors have overdue invoices greater than INR 1,00,000?",
            intent,
            "tables:\n  invoices:\n",
        )

        self.assertIn('"value": 100000', prompt)

    def test_parse_llm_json_response(self) -> None:
        parsed = parse_llm_json_response(
            '{"sql": "SELECT COUNT(*) FROM invoices", "explanation": "Counts invoices."}'
        )

        self.assertEqual(parsed["sql"], "SELECT COUNT(*) FROM invoices")
        self.assertEqual(parsed["explanation"], "Counts invoices.")

    def test_generate_sql_with_fake_llm_and_validate(self) -> None:
        fake_client = FakeLLMClient(
            '{"sql": "SELECT COUNT(invoices.id) AS invoice_count FROM invoices", '
            '"explanation": "Counted invoice records."}'
        )

        generated = generate_sql_with_llm(
            "How many invoices were raised?",
            llm_client=fake_client,
            allow_rule_based_fallback=False,
        )

        self.assertEqual(
            generated.sql,
            "SELECT COUNT(invoices.id) AS invoice_count FROM invoices",
        )
        self.assertFalse(generated.used_fallback)
        self.assertFalse(generated.validation_errors)
        self.assertIn("tables:", fake_client.last_prompt)

    def test_invalid_llm_sql_falls_back_to_rule_based_generator(self) -> None:
        fake_client = FakeLLMClient(
            '{"sql": "DROP TABLE invoices", "explanation": "Bad SQL."}'
        )

        generated = generate_sql_with_llm(
            "How many invoices were raised last month?",
            llm_client=fake_client,
        )

        self.assertTrue(generated.used_fallback)
        self.assertIn("COUNT(invoices.id)", generated.sql)
        self.assertTrue(generated.validation_errors)

    def test_ambiguous_question_returns_clarification_without_llm_call(self) -> None:
        fake_client = FakeLLMClient(
            '{"sql": "SELECT 1", "explanation": "Should not be called."}'
        )

        generated = generate_sql_with_llm("Who are our top 5 vendors?", llm_client=fake_client)

        self.assertEqual(generated.sql, "")
        self.assertEqual(fake_client.last_prompt, "")
        self.assertEqual(
            generated.ambiguity_message,
            "Do you mean top vendors by total invoice value, invoice count, vendor rating, or payment volume?",
        )

    def test_ambiguous_question_can_use_default_assumption_with_llm(self) -> None:
        fake_client = FakeLLMClient(
            '{"sql": "SELECT vendors.name, SUM(invoices.grand_total) AS total_invoice_value '
            'FROM invoices JOIN vendors ON invoices.vendor_id = vendors.id '
            'GROUP BY vendors.id, vendors.name ORDER BY total_invoice_value DESC LIMIT 5", '
            '"explanation": "Used total invoice value."}'
        )

        generated = generate_sql_with_llm(
            "Who are our top 5 vendors?",
            llm_client=fake_client,
            ambiguity_mode=AmbiguityMode.ASSUME_DEFAULT,
            allow_rule_based_fallback=False,
        )

        self.assertFalse(generated.used_fallback)
        self.assertIn("LIMIT 5", generated.sql)
        self.assertEqual(
            generated.assumption,
            'I assumed "top vendors" means vendors with the highest total invoice value.',
        )
        self.assertIn("by total invoice value", fake_client.last_prompt)

    def test_sql_validator_rejects_destructive_sql(self) -> None:
        validation = validate_sql("DROP TABLE invoices")

        self.assertFalse(validation.is_valid)
        self.assertIn("Only SELECT statements are allowed.", validation.errors)

    def test_load_env_file_reads_openai_settings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            env_path = Path(tmp_dir) / ".env"
            env_path.write_text(
                "OPENAI_API_KEY=test-key\nOPENAI_MODEL=test-model\n",
                encoding="utf-8",
            )

            values = load_env_file(env_path)

        self.assertEqual(values["OPENAI_API_KEY"], "test-key")
        self.assertEqual(values["OPENAI_MODEL"], "test-model")

    def test_openai_client_reads_env_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            env_path = Path(tmp_dir) / ".env"
            env_path.write_text(
                "OPENAI_API_KEY=test-key\nOPENAI_MODEL=test-model\n",
                encoding="utf-8",
            )

            client = OpenAIResponsesClient(env_path=env_path)

        self.assertEqual(client.api_key, "test-key")
        self.assertEqual(client.model, "test-model")


if __name__ == "__main__":
    unittest.main()
