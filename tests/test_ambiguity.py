import unittest

from cashflo_nlp_sql.ambiguity import (
    AmbiguityMode,
    apply_clarification_answer,
    resolve_ambiguity,
)


class AmbiguityHandlingTests(unittest.TestCase):
    def test_asks_clarification_for_top_vendors(self) -> None:
        resolution = resolve_ambiguity("Who are our top 5 vendors?")

        self.assertTrue(resolution.is_ambiguous)
        self.assertEqual(
            resolution.clarification_question,
            "Do you mean top vendors by total invoice value, invoice count, vendor rating, or payment volume?",
        )

    def test_applies_default_assumption_for_top_vendors(self) -> None:
        resolution = resolve_ambiguity(
            "Who are our top 5 vendors?",
            AmbiguityMode.ASSUME_DEFAULT,
        )

        self.assertTrue(resolution.is_ambiguous)
        self.assertEqual(
            resolution.assumption_explanation,
            'I assumed "top vendors" means vendors with the highest total invoice value.',
        )
        self.assertEqual(
            resolution.assumed_question,
            "Who are our top 5 vendors by total invoice value",
        )
        self.assertEqual(resolution.intent.metric, "total_invoice_value")

    def test_non_ambiguous_question_passes_through(self) -> None:
        resolution = resolve_ambiguity("Rank vendors by total invoice value.")

        self.assertFalse(resolution.is_ambiguous)
        self.assertEqual(resolution.intent.metric, "total_invoice_value")

    def test_applies_user_clarification_answer(self) -> None:
        clarified = apply_clarification_answer(
            "Who are our top 5 vendors?",
            "invoice count",
            "top_vendors_metric",
        )

        self.assertEqual(clarified, "Who are our top 5 vendors by invoice count")


if __name__ == "__main__":
    unittest.main()
