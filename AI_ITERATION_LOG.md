# AI Iteration Log

This log records the user-directed decisions and changes made while building the Cashflo NLP-to-SQL semantic layer system.

## 1. Implementation Plan

User asked for an 8-10 step implementation plan based on the README challenge, without writing code first.

Outcome:

- Created a step-by-step roadmap covering project setup, database initialization, semantic layer, schema discovery, NLU, SQL generation, ambiguity handling, execution, explanations, and submission packaging.

## 2. Step-by-Step Build Direction

User asked to proceed step by step.

Outcome:

- Created the Python project structure.
- Added `pyproject.toml`.
- Added the package under `src/cashflo_nlp_sql`.
- Added the initial `tests` directory.

## 3. Database Initialization

User asked to move to Step 2.

Outcome:

- Added `src/cashflo_nlp_sql/database.py`.
- Built `data/cashflo_sample.db` from `cashflo_sample_schema_and_data.sql`.
- Added database validation for the 12 expected tables.
- Added database tests.

## 4. AI Iteration Log

User asked to add a Markdown file that tracks AI suggestions, user improvements, and changes after every iteration.

Outcome:

- Created `AI_ITERATION_LOG.md`.
- Continued updating it during the build.
- Later condensed it to this user-directed summary.

## 5. Semantic Layer Design

User asked to implement the semantic layer with:

- table descriptions
- column business meanings
- synonyms and business terms
- joins and relationships
- reusable metrics
- time expressions
- ambiguity rules
- query templates
- SQL safety rules

Outcome:

- Added `configs/semantic_layer.yaml`.
- Described all 12 tables and their columns.
- Added synonyms such as `bills -> invoices`, `unpaid -> unpaid invoice statuses`, and `revenue -> paid invoice value`.
- Added approved relationships and join paths.
- Added metrics such as `revenue`, `outstanding`, `invoice_count`, and `payment_amount`.
- Added temporal and ambiguity rules.
- Added semantic-layer tests.

## 6. Semantic Layer Schema Review

User asked to check whether table names and fields in the semantic layer were properly mentioned.

Outcome:

- Compared `configs/semantic_layer.yaml` against the SQLite schema.
- Confirmed no missing or extra tables.
- Confirmed no missing or extra columns.
- Added tests to prevent semantic-layer schema drift.

## 7. Schema Auto-Discovery

User asked to implement schema auto-discovery from SQLite metadata.

Outcome:

- Added `src/cashflo_nlp_sql/schema_discovery.py`.
- Generated `configs/semantic_layer.draft.yaml`.
- Included table names, columns, types, primary keys, foreign keys, and row counts.
- Added schema discovery tests.

## 8. Natural Language Understanding

User asked to implement logic to break questions into structured intent:

- target entity
- metric
- filters
- date range
- grouping
- sorting
- ranking
- window function need
- ambiguity

Outcome:

- Added `src/cashflo_nlp_sql/nlu.py`.
- Added intent dataclasses.
- Supported README-style examples including unpaid bills, revenue last quarter, top vendors, ranking, running totals, and previous invoice amount.
- Added NLU tests.

## 9. SQL Generation Engine

User asked to create the core NLP-to-SQL module using:

- user question
- parsed intent
- semantic layer
- approved joins
- metric definitions

Outcome:

- Added `src/cashflo_nlp_sql/sql_generator.py`.
- Supported simple selects, joins, filters, aggregations, grouping, ordering, ranking, running totals, and `LAG`.
- Added executable SQL generation tests.

## 10. LLM Prompt and Call

User pointed out that the system should include an LLM prompt and LLM call, not only deterministic SQL generation.

Outcome:

- Added `src/cashflo_nlp_sql/llm_sql_engine.py`.
- Added prompt construction using the user question, parsed intent, and semantic layer.
- Added an OpenAI-compatible Responses API client.
- Added JSON response parsing for SQL and explanation.
- Kept deterministic SQL generation as fallback.
- Added LLM engine tests with a fake client.

## 11. SQL Validation Layer

User asked to validate generated SQL before execution.

Validation should check:

- SELECT-only
- no destructive SQL
- tables exist in semantic layer
- columns exist in semantic layer
- joins are approved
- metrics are used correctly
- date filters are resolved
- list queries have `LIMIT`

Outcome:

- Added `src/cashflo_nlp_sql/sql_validator.py`.
- Enforced semantic-layer-aware SQL validation.
- Integrated validation into the LLM pipeline.
- Added validator tests.

## 12. Ambiguity Handling

User asked to add clarification logic for unclear questions such as:

```text
Who are our top 5 vendors?
```

Outcome:

- Added `src/cashflo_nlp_sql/ambiguity.py`.
- Supported clarification mode.
- Supported default assumption mode.
- Default assumption: top vendors means vendors with highest total invoice value.
- Added tests for ambiguity handling.

## 13. Query Execution and Result Formatting

User asked to execute only validated SQL and return:

- generated SQL
- result rows
- row count
- applied filters
- execution status
- clean table-like output

Outcome:

- Added `src/cashflo_nlp_sql/query_executor.py`.
- Validated SQL before execution.
- Returned structured execution results.
- Printed clean table-like output.
- Added query execution tests.

## 14. Plain-English Explanation

User asked to generate a simple explanation for every query, mentioning:

- how the question was interpreted
- which tables were used
- which joins were applied
- which filters were used
- which metric was calculated
- any assumption made

Outcome:

- Added `src/cashflo_nlp_sql/explanation.py`.
- Integrated explanations into query execution output.
- Added explanation tests.

## 15. README Use-Case Tests

User asked to create directly runnable test cases from the README examples.

Outcome:

- Added `tests/test_readme_use_cases.py`.
- Covered simple queries, joins, aggregations, window functions, synonyms, temporal expressions, and ambiguity.
- Added support for product with highest invoiced value and quarter-over-quarter invoice volume comparison.

## 16. Run Instructions

User asked how to run the overall system and to add instructions to the README.

Outcome:

- Updated `README.md` with setup, database creation, query execution, LLM configuration, ambiguity handling, prompt viewing, and test commands.

## 17. Environment Configuration

User asked to create a `.env` file for API key and model.

Outcome:

- Added `.env`.
- Added `.env.example`.
- Added `.gitignore`.
- Added `.env` loading to `llm_sql_engine.py`.
- Shell environment variables still take priority.

## 18. Python Environment Fixes

User hit setup issues with editable install and Python version.

Outcome:

- Updated README setup instructions to upgrade `pip`, `setuptools`, and `wheel`.
- Changed Python requirement from `>=3.11` to `>=3.9`, because the project runs successfully on Python 3.9.

## 19. Business-Friendly Explanations

User said the explanation was too repetitive and technical, and should not expose internal terms like `LLM/fallback explanation`.

Outcome:

- Improved explanation wording for business users.
- Removed internal fallback wording from final output.
- Confirmed the actual watchlist column is `vendors.is_watchlist`.

## 20. Interactive Clarification

User wanted ambiguous questions to ask for clarification and then wait for the answer instead of exiting.

Outcome:

- Updated the CLI to ask a clarification question and read the user's answer.
- Supported answers such as invoice value, invoice count, vendor rating, and payment amount.
- Added a non-interactive option: `--no-interactive-clarification`.

## Current Verification

Latest full test command:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests
```

Latest result:

```text
Ran 81 tests
OK
```
