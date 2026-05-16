# Cashflo NLP-to-SQL Semantic Layer

This project implements a semantic-layer-backed NLP-to-SQL system for a Cashflo-style B2B accounts payable database.

Business users can ask questions such as:

```text
What was our revenue last quarter?
List all vendors on the watchlist.
Show me all invoices for the Engineering department.
```

The system converts the question into SQLite SQL, validates the SQL for safety and correctness, executes it, and returns a table-like result with a business-friendly explanation.

## What Is Included

- Curated semantic layer in `configs/semantic_layer.yaml`
- SQLite database initialization from `cashflo_sample_schema_and_data.sql`
- Schema auto-discovery helper that generates `configs/semantic_layer.draft.yaml`
- Natural-language intent parser
- LLM-backed SQL generation prompt and OpenAI-compatible client
- Deterministic SQL fallback when no API key is available
- SQL validation layer
- Query execution and result formatting
- Ambiguity handling with interactive clarification
- Query caching for repeated or similar questions

## Architecture

```text
User Question
    |
    v
Natural Language Understanding
    - target entity
    - metric
    - filters
    - date range
    - grouping / sorting
    - ranking / window function
    - ambiguity
    |
    v
Ambiguity Handling
    - ask clarification
    - or apply default assumption
    |
    v
Query Cache
    - exact question match
    - intent match
    - similar question match
    |
    v
LLM SQL Generation
    - prompt includes semantic layer
    - prompt includes safety rules
    - expects JSON with SQL + explanation
    |
    v
Deterministic Fallback
    - used when no API key is available
    - also used when LLM SQL fails validation
    |
    v
SQL Validation
    - SELECT-only
    - no destructive SQL
    - known tables and columns only
    - approved joins only
    - correct metric filters
    - resolved date filters
    - LIMIT on list/detail queries
    |
    v
SQLite Execution
    |
    v
Formatted Result + Business Explanation
```

## Important Files

```text
configs/semantic_layer.yaml              Curated semantic layer
configs/semantic_layer.draft.yaml        Auto-discovered draft semantic layer
src/cashflo_nlp_sql/database.py          Database setup and validation
src/cashflo_nlp_sql/schema_discovery.py  Schema auto-discovery
src/cashflo_nlp_sql/nlu.py               Natural-language intent parsing
src/cashflo_nlp_sql/ambiguity.py         Clarification and assumptions
src/cashflo_nlp_sql/llm_sql_engine.py    LLM prompt and API client
src/cashflo_nlp_sql/sql_generator.py     Deterministic fallback SQL generator
src/cashflo_nlp_sql/sql_validator.py     SQL safety and semantic validation
src/cashflo_nlp_sql/query_executor.py    End-to-end execution pipeline
src/cashflo_nlp_sql/query_cache.py       Query caching
src/cashflo_nlp_sql/explanation.py       Business-friendly explanations
tests/test_readme_use_cases.py           README/challenge use-case tests
```

## Requirements

- Python 3.9 or newer
- SQLite, available through Python standard library
- Optional: OpenAI API key for LLM-backed SQL generation

The system works without an API key by using the deterministic fallback generator.

## Setup

Create and activate a virtual environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip setuptools wheel
python -m pip install -e ".[dev]"
```

If you do not want to install the package, run commands with `PYTHONPATH=src`.

Create the SQLite database:

```bash
PYTHONPATH=src python3 -m cashflo_nlp_sql.database
```

This creates:

```text
data/cashflo_sample.db
```

## Optional LLM Configuration

Create or update `.env`:

```bash
OPENAI_API_KEY=your-api-key
OPENAI_MODEL=gpt-4.1-mini
```

The app reads `.env` automatically. Shell environment variables take priority over `.env`.

Without `OPENAI_API_KEY`, the pipeline still works through deterministic fallback SQL generation.

## Run the System

Ask a question:

```bash
PYTHONPATH=src python3 -m cashflo_nlp_sql.query_executor "List all vendors on the watchlist."
```

Run with the installed package inside `.venv`:

```bash
python -m cashflo_nlp_sql.query_executor "List all vendors on the watchlist."
```

Show the LLM prompt:

```bash
PYTHONPATH=src python3 -m cashflo_nlp_sql.llm_sql_engine --show-prompt "Rank vendors by total invoice value."
```

## Sample Input and Output

### Example 1: Simple Filter

Input:

```bash
PYTHONPATH=src python3 -m cashflo_nlp_sql.query_executor "List all vendors on the watchlist."
```

Output:

```text
Status: success
Row count: 2
Applied filters: vendors.is_watchlist = 1
Cache: miss

SQL:
SELECT vendors.id, vendors.name, vendors.city, vendors.rating
FROM vendors
WHERE vendors.is_watchlist = ?
ORDER BY vendors.name
LIMIT 100
Parameters: (1,)

Explanation:
I understood 'vendors on the watchlist' as vendors marked for risk or monitoring. I used the vendors table because it contains vendor details and the watchlist flag. No joins were needed because the required information is available in one table. I filtered for vendors marked for watchlist monitoring.

Results:
id | name              | city   | rating
---+-------------------+--------+-------
12 | MegaTrade Exports | Mumbai | D
7  | NovaChem Supplies | Delhi  | A
```

### Example 2: Metric and Temporal Expression

Input:

```bash
PYTHONPATH=src python3 -m cashflo_nlp_sql.query_executor "What was our revenue last quarter?"
```

Output shape:

```text
Status: success
Row count: 1

SQL:
SELECT SUM(invoices.grand_total) AS revenue
FROM invoices
WHERE invoices.status = 'paid'
  AND invoices.invoice_date >= ? AND invoices.invoice_date < ?

Explanation:
I understood revenue for last quarter as the total value of invoices that have been paid. I used these tables: invoices. No joins were needed because the required information is available in one table. No additional filters were needed. I calculated revenue as the total value of paid invoices.

Results:
revenue
-----------------
...
```

### Example 3: Join and Aggregation

Input:

```bash
PYTHONPATH=src python3 -m cashflo_nlp_sql.query_executor "Which vendors have overdue invoices greater than INR 1,00,000?"
```

Output shape:

```text
Status: success
Row count: 15
Applied filters: invoices.due_date < today, invoices.status != paid, amount > 100000

SQL:
SELECT vendors.name, SUM(invoices.grand_total) AS overdue_invoice_value
FROM invoices
JOIN vendors ON invoices.vendor_id = vendors.id
WHERE invoices.due_date < ?
  AND invoices.status != ?
GROUP BY vendors.id, vendors.name
HAVING SUM(invoices.grand_total) > ?
ORDER BY overdue_invoice_value DESC

Explanation:
I understood the request as retrieving vendors records. I connected the data using invoices to their vendors. I filtered for invoices past their due date, invoices that are not fully paid, amount > 100000.
```

### Example 4: Ambiguity Handling

Input:

```bash
PYTHONPATH=src python3 -m cashflo_nlp_sql.query_executor "Who are our top 5 vendors?"
```

The CLI asks:

```text
Do you mean top vendors by total invoice value, invoice count, vendor rating, or payment volume?
>
```

If you answer:

```text
invoice count
```

the system continues and returns vendors ranked by invoice count.

For non-interactive scripts:

```bash
PYTHONPATH=src python3 -m cashflo_nlp_sql.query_executor --no-interactive-clarification "Who are our top 5 vendors?"
```

To apply the default assumption:

```bash
PYTHONPATH=src python3 -m cashflo_nlp_sql.query_executor --assume-default "Who are our top 5 vendors?"
```

Default assumption:

```text
top vendors = vendors with the highest total invoice value
```

## Semantic Layer

The semantic layer describes the database in business terms:

- table descriptions
- column meanings
- synonyms such as `bills -> invoices`
- business terms such as `unpaid -> not fully paid invoices`
- metrics such as `revenue = SUM(invoices.grand_total) WHERE invoices.status = 'paid'`
- approved joins and join paths
- temporal expressions such as `last month` and `last quarter`
- ambiguity rules
- SQL safety rules

Main file:

```text
configs/semantic_layer.yaml
```

Auto-discovery can generate a draft semantic layer:

```bash
PYTHONPATH=src python3 -m cashflo_nlp_sql.schema_discovery
```

## Query Caching

Successful question-to-SQL results are cached in:

```text
data/query_cache.db
```

Cache lookup supports:

- exact normalized question match
- intent-signature match
- similar question match

The output shows:

```text
Cache: miss
Cache: exact
Cache: intent
Cache: similar
```

Cached SQL is always validated again before execution.

## Test Commands

Run README/challenge use cases:

```bash
PYTHONPATH=src python3 tests/test_readme_use_cases.py
```

Run all tests:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests
```

Run with pytest:

```bash
python3 -m pip install --upgrade pip setuptools wheel
python3 -m pip install -e ".[dev]"
PYTHONPATH=src python3 -m pytest -v
```

## Notes

- The actual watchlist column in the provided database is `vendors.is_watchlist`.
- The system avoids exposing internal implementation details in business explanations.
- The deterministic fallback is intentional so the project remains runnable without paid API access.
