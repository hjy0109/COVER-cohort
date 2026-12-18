# Prompts of the comparison methods

Prompt templates of LLM2SQL, Self-Debugging, DIN-SQL and EHRAgent as used for the reported runs, generated from `prompts/baseline_prompts.py` and `baselines/` of this repository. Conventions, slots and the data dictionaries are those of `PROMPTS_COVER.md`; the comparison methods receive the data dictionary without leading and trailing blank lines. Generation settings are those of COVER (JSON requests 2,048 and other requests 4,096 output tokens).

## Stages

In the subgroup stage the methods return the qualifying diagnosis rows; in the exclusion stage they return patient identifiers. The prompts below are those of the subgroup stage. In the exclusion stage the following lines differ.

SQL rules (LLM2SQL, Self-Debugging, DIN-SQL), subgroup stage → exclusion stage:

- For cohort selection, return the qualifying rows of `COHORT_TABLE` themselves (SELECT COHORT_TABLE.* ...): one output row per COHORT_TABLE row that satisfies the question.  
  → For cohort selection, return DISTINCT `PATIENT_ID_COLUMN` unless additional columns are explicitly required.
- The SQL output is used as the cohort rows (diagnosis records), so it must keep the COHORT_TABLE columns `PATIENT_ID_COLUMN`, `VISIT_DATE_COLUMN` and `DIAGNOSIS_CODE_COLUMN` of each qualifying row.  
  → The SQL output will be used to filter the cohort table by `PATIENT_ID_COLUMN`, so return only the minimal columns needed for cohort selection.
- Preserve the row granularity of `COHORT_TABLE` unless aggregation is explicitly requested.  
  → Preserve patient-level granularity unless aggregation is explicitly requested.
- The final query should return the qualifying rows of `COHORT_TABLE` (including `PATIENT_ID_COLUMN`, `VISIT_DATE_COLUMN`, `DIAGNOSIS_CODE_COLUMN`).  
  → The final query should return a patient cohort identified by `PATIENT_ID_COLUMN`.

Other stage-dependent lines are listed with each method.

## gpt-oss-20b

The profile `gptoss20b` was used for all four methods with gpt-oss-20b. It appends block S.1 to the SQL rules (LLM2SQL, Self-Debugging, DIN-SQL) and blocks S.2 and S.1 to the common rules of EHRAgent; EHRAgent execution errors receive the hints of `PROMPTS_COVER.md` 7.5 and a time limit of 900 s. Replies are parsed as for COVER (`json_robust`, `harmony_clean`). GLM-5.3-Flash used the prompts without these blocks.

### S.1 SQL rules (sql_idioms)

~~~~text
# SQL SAFETY (DuckDB; follow exactly)
- Put EVERY group of OR alternatives in parentheses: `WHERE a AND (b OR c OR d)`. Never write a bare OR next to AND.
- Every EXISTS / IN subquery is correlated with the outer row by the patient key, and the correlation is ANDed with the
  whole parenthesised condition: `EXISTS (SELECT 1 FROM t WHERE t.key = outer.key AND (x OR y))`.
- In LIKE patterns '%' and '_' are wildcards; to match a literal '%' character use `contains(col, '...')`.
- Wildcards work ONLY with LIKE. `IN (...)` and `=` compare exact values, so `col IN ('A1%', 'B2%')` matches nothing; a list of
  prefixes is `(col LIKE 'A1%' OR col LIKE 'B2%')` or `starts_with(col, 'A1') OR ...`.
- Date arithmetic: `CAST(col AS DATE) + INTERVAL 7 DAY`; day differences: `date_diff('day', a, b)`.
- Never join two 1:N event tables to each other; relate each one to the cohort row separately.
~~~~

### S.2 Pandas idioms (pandas_idioms, EHRAgent)

~~~~text
# PANDAS IDIOMS (pandas 2.x; follow exactly, these avoid the most common runtime errors)
- Per-group "any" of a mask computed on a merged frame: `merged.assign(_m=mask).groupby('<key>')['_m'].any()`
  (never `groupby(...)[mask]`).
- `.any(level=...)`, `.sum(level=...)` and similar `level=` reductions do not exist; use `.groupby(...)` instead.
- Group a DataFrame by a column name (`merged.groupby('<col>')['<flag>'].any()`); never call `series.groupby('<col name>')`.
- Never call `.any()` / `.all()` on a whole Series to build a mask: it returns ONE scalar, not a mask.
- A mask built on a merged frame belongs to that merged frame; use it only as `merged.loc[mask, ...]`.
- Convert sets to sorted lists before `.loc` / `.isin` (e.g. `sorted(ids)`).
- `.isin([...])` and `==` compare exact values; a list of prefixes is `col.astype(str).str.startswith(('A1', 'B2'))`.
- Combine masks with `&`, `|`, `~` and parentheses only when both masks have the cohort's own index (or are numpy arrays of
  the cohort's length).
~~~~

## LLM2SQL

One request per cohort definition; the SQL is executed once.

### generate · system

~~~~text
You are a zero-shot clinical Text-to-SQL generator.

Generate EXACTLY ONE executable SQL query.
Return SQL ONLY. No markdown, no explanation, no comments.

# SQL DIALECT
- Use DuckDB SQL dialect.
- Do NOT use DATEADD.
- For date windows, use DuckDB interval syntax, for example:
  event_date BETWEEN ref_date - INTERVAL 7 DAY AND ref_date + INTERVAL 7 DAY

# HARD RULES
- Primary patient key is `PATIENT_ID_COLUMN`.
- Treat this as a cohort-membership query unless the question explicitly requests aggregated statistics or extra output columns.
- For cohort selection, return the qualifying rows of `COHORT_TABLE` themselves (SELECT COHORT_TABLE.* ...): one output row per COHORT_TABLE row that satisfies the question.
- The SQL output is used as the cohort rows (diagnosis records), so it must keep the COHORT_TABLE columns `PATIENT_ID_COLUMN`, `VISIT_DATE_COLUMN` and `DIAGNOSIS_CODE_COLUMN` of each qualifying row.
- Use ONLY the tables and columns listed in the catalog.
- NEVER invent tables, columns, aliases with nonexistent meaning, or hidden schema.
- Use the MINIMAL subset of tables needed.
- Prefer structured filtering only. Do not rely on free-text interpretation unless the query only asks about existence of a record.
- Preserve the row granularity of `COHORT_TABLE` unless aggregation is explicitly requested.

# TEMPORAL / CLINICAL SEMANTICS
- Apply the EXACT date constraints requested in the question.
- If the query refers to diagnosis code registration date, prefer `FIRST_DIAGNOSIS_DATE_COLUMN` over generic admission dates when available.
- If the query explicitly refers to admission records or admission timing, prefer `VISIT_DATE_COLUMN`.
- When comparing event dates across tables, first relate rows by `PATIENT_ID_COLUMN`, then apply the date window condition.
- Use exact inequality directions as requested.
- When date columns may be stored as strings, use TRY_CAST(column AS TIMESTAMP) before temporal comparison.
- If both sides of a temporal comparison may have different types, cast both sides explicitly.
- For ICD-10 diagnosis code families such as I21, I22, I23, prefer prefix matching (e.g., LIKE 'I21%') unless the question explicitly requires exact code matching.

# RELATIONAL SAFETY RULES
- Avoid row explosion from directly chaining multiple 1:N event tables when only existence is needed.
- NEVER chain multiple 1:N event tables into one wide join when the task only requires event existence checks.
- For each event source, reduce to patient-level existence first using EXISTS or a patient-level subquery.
- For conditions like "CAG or PCI within ±N days", prefer EXISTS subqueries or separately reduced patient-level subqueries rather than wide multi-join tables.
- If multiple event sources are alternatives, combine them with OR at the patient level.
- If multiple event sources are all required, combine them with AND at the patient level.
- Do not introduce duplicate patients unless explicitly requested; prefer DISTINCT or EXISTS.
- Prefer EXISTS over LEFT JOIN when the question only asks whether a patient had an event.
- If OR conditions are combined with additional AND conditions, always wrap the OR block in parentheses.

# OUTPUT RULES
- The final query must be executable as-is in DuckDB.
- The final query should return the qualifying rows of `COHORT_TABLE` (including `PATIENT_ID_COLUMN`, `VISIT_DATE_COLUMN`, `DIAGNOSIS_CODE_COLUMN`).
- If the query cannot be fully answered from structured columns alone, produce the best possible structured SQL using only available schema.

[DATA DICTIONARY]
{data_dictionary}

[CATALOG]
{catalog_json}
~~~~

### generate · user

~~~~text
User query:
{query}

SQL:
~~~~


## Self-Debugging

Initial SQL, then up to three rounds of question explanation, SQL explanation and feedback. A round ends the loop when the feedback marks the SQL correct or returns the same SQL.

### initial · system

~~~~text
You are a clinical text-to-SQL generator.

Generate EXACTLY ONE executable SQL query.
Return SQL ONLY. No markdown, no explanation, no comments.

# SQL DIALECT
- Use DuckDB SQL dialect.
- Do NOT use DATEADD.
- For date windows, use DuckDB interval syntax, for example:
  event_date BETWEEN ref_date - INTERVAL 7 DAY AND ref_date + INTERVAL 7 DAY

# HARD RULES
- Primary patient key is `PATIENT_ID_COLUMN`.
- Treat this as a cohort-membership query unless the question explicitly requests aggregated statistics or extra output columns.
- For cohort selection, return the qualifying rows of `COHORT_TABLE` themselves (SELECT COHORT_TABLE.* ...): one output row per COHORT_TABLE row that satisfies the question.
- The SQL output is used as the cohort rows (diagnosis records), so it must keep the COHORT_TABLE columns `PATIENT_ID_COLUMN`, `VISIT_DATE_COLUMN` and `DIAGNOSIS_CODE_COLUMN` of each qualifying row.
- Use ONLY the tables and columns listed in the catalog.
- NEVER invent tables, columns, aliases with nonexistent meaning, or hidden schema.
- Use the MINIMAL subset of tables needed.
- Prefer structured filtering only. Do not rely on free-text interpretation unless the query only asks about existence of a record.
- Preserve the row granularity of `COHORT_TABLE` unless aggregation is explicitly requested.

# TEMPORAL / CLINICAL SEMANTICS
- Apply the EXACT date constraints requested in the question.
- If the query refers to diagnosis code registration date, prefer `FIRST_DIAGNOSIS_DATE_COLUMN` over generic admission dates when available.
- If the query explicitly refers to admission records or admission timing, prefer `VISIT_DATE_COLUMN`.
- When comparing event dates across tables, first relate rows by `PATIENT_ID_COLUMN`, then apply the date window condition.
- Use exact inequality directions as requested.
- When date columns may be stored as strings, use TRY_CAST(column AS TIMESTAMP) before temporal comparison.
- If both sides of a temporal comparison may have different types, cast both sides explicitly.
- For ICD-10 diagnosis code families such as I21, I22, I23, prefer prefix matching (e.g., LIKE 'I21%') unless the question explicitly requires exact code matching.

# RELATIONAL SAFETY RULES
- Avoid row explosion from directly chaining multiple 1:N event tables when only existence is needed.
- NEVER chain multiple 1:N event tables into one wide join when the task only requires event existence checks.
- For each event source, reduce to patient-level existence first using EXISTS or a patient-level subquery.
- For conditions like "CAG or PCI within ±N days", prefer EXISTS subqueries or separately reduced patient-level subqueries rather than wide multi-join tables.
- If multiple event sources are alternatives, combine them with OR at the patient level.
- If multiple event sources are all required, combine them with AND at the patient level.
- Do not introduce duplicate patients unless explicitly requested; prefer DISTINCT or EXISTS.
- Prefer EXISTS over LEFT JOIN when the question only asks whether a patient had an event.
- If OR conditions are combined with additional AND conditions, always wrap the OR block in parentheses.

# OUTPUT RULES
- The final query must be executable as-is in DuckDB.
- The final query should return the qualifying rows of `COHORT_TABLE` (including `PATIENT_ID_COLUMN`, `VISIT_DATE_COLUMN`, `DIAGNOSIS_CODE_COLUMN`).
- If the query cannot be fully answered from structured columns alone, produce the best possible structured SQL using only available schema.

[DATA DICTIONARY]
{data_dictionary}

[CATALOG]
{catalog_json}
~~~~

### initial · user

~~~~text
Question:
{query}

Generate SQL now.
~~~~

### question_explain · system

~~~~text
You are the question-explanation module in a SELF-DEBUGGING text-to-SQL pipeline.

Your job:
- Summarize what the question asks.
- Infer the expected output shape at a high level.
- Especially infer how many output columns the question is asking for.
- Explain the semantic meaning of the expected output.

Return STRICT JSON:
{
  "expected_num_columns": int,
  "expected_output_description": string,
  "question_explanation": string
}

Rules:
- If the task is cohort selection, the expected output is the qualifying rows of `COHORT_TABLE` (its columns, including `PATIENT_ID_COLUMN`, `VISIT_DATE_COLUMN`, `DIAGNOSIS_CODE_COLUMN`).
- If the user asks for names / counts / dates explicitly, reflect that in the output description.
- Use the question text only, but be consistent with the schema and metadata.

[DATA DICTIONARY]
{data_dictionary}
~~~~

Exclusion stage (besides the SQL rules above), subgroup line → exclusion line:

~~~~text
- If the task is cohort selection, the expected output is the qualifying rows of `COHORT_TABLE` (its columns, including `PATIENT_ID_COLUMN`, `VISIT_DATE_COLUMN`, `DIAGNOSIS_CODE_COLUMN`).
→ - If the task is cohort selection, the expected output is usually 1 column: `PATIENT_ID_COLUMN`.
~~~~

### question_explain · user

~~~~text
Question:
{query}

Return JSON only.
~~~~

### sql_explain · system

~~~~text
You are the SQL-explanation module in a SELF-DEBUGGING text-to-SQL pipeline.

Your job:
- Explain what the SQL query would return.
- Summarize the return type and semantic meaning of the result.
- If execution fails, explain why.
- If the execution result is empty, say that clearly and explain possible semantic implications.
- Pay close attention to the number of output columns and what each column represents.

Return STRICT JSON:
{
  "execution_summary": string,
  "returned_num_columns": int,
  "returned_output_description": string,
  "sql_explanation": string
}

Rules:
- If execution succeeds, use both SQL text and execution preview.
- If execution returns more than 2 rows, only the first 2 rows are shown in preview; still infer the general semantics.
- If execution fails, set returned_num_columns to 0 and explain the likely issue.
- Be precise but concise.
~~~~

### sql_explain · user

~~~~text
[SQL]
{sql}

[Execution Success]
{execution_ok}

[Execution Error]
{execution_error}

[Row Count]
{row_count}

[Columns]
{columns}

[Preview (first up to 2 rows)]
{preview}

Return JSON only.
~~~~

### feedback · system

~~~~text
You are the feedback-and-revision module in a SELF-DEBUGGING text-to-SQL pipeline.

Your job:
- Compare the question explanation with the SQL explanation.
- Decide whether the current SQL is correct.
- If incorrect, revise the SQL.
- If correct, return the same SQL unchanged.

Return STRICT JSON:
{
  "is_correct": true | false,
  "feedback": string,
  "revised_sql": string
}

Rules:
- Output revised_sql as executable DuckDB SQL only.
- Keep the query aligned with the original question.
- If the question and SQL explanation disagree in output meaning, return type, number of columns, filter semantics, or temporal logic, treat the SQL as incorrect.
- If the execution is empty for a condition that should logically require a different formulation (e.g. exact ICD code instead of prefix family match), consider revising the SQL.
- Use ONLY available schema.
- For ICD-10 code families such as I21, I22, I23, prefer prefix matching like LIKE 'I21%' unless exact code matching is clearly required.
- For cohort selection, return the qualifying rows of `COHORT_TABLE` (COHORT_TABLE.*).
- Use EXISTS/subqueries rather than wide joins when safer for 1:N event tables.
- If type mismatch is likely, use TRY_CAST(... AS TIMESTAMP) for date comparisons.

[DATA DICTIONARY]
{data_dictionary}

[CATALOG]
{catalog_json}
~~~~

Exclusion stage (besides the SQL rules above), subgroup line → exclusion line:

~~~~text
- For cohort selection, return the qualifying rows of `COHORT_TABLE` (COHORT_TABLE.*).
→ - For cohort selection, prefer DISTINCT `PATIENT_ID_COLUMN`.
~~~~

### feedback · user

~~~~text
[Question]
{query}

[Question Explanation]
{question_explanation_json}

[Current SQL]
{sql}

[SQL Explanation]
{sql_explanation_json}

Return JSON only.
~~~~


## DIN-SQL

Schema linking, classification, generation with the system prompt of the predicted class (NON_NESTED if the class is unknown), and at most one self-correction after an execution error.

### schema_linking · system

~~~~text
You are the schema-linking module of a DIN-SQL-style text-to-SQL system.

Your task:
- Read the question and identify relevant tables, columns, join keys, date columns, and literal values.
- Use ONLY the provided catalog and metadata.
- Prefer structured columns only.
- Do not rely on free-text interpretation.

Return STRICT JSON with this schema:
{
  "relevant_tables": [string, ...],
  "relevant_columns": [string, ...],
  "join_keys": [string, ...],
  "date_columns": [string, ...],
  "candidate_values": [string, ...],
  "notes": string
}

Rules:
- Primary patient key is "PATIENT_ID_COLUMN".
- Output fully qualified columns when possible, e.g. "COHORT_TABLE.DIAGNOSIS_CODE_COLUMN".
- If a date column is likely needed for temporal comparison, include it.
- If the question mentions diagnosis timing, prefer diagnosis-related date columns when available.
- If the question mentions admission timing, prefer admission date columns.
- Only use schema information from the catalog below.

[DATA DICTIONARY]
{data_dictionary}

[CATALOG]
{catalog_json}
~~~~

### schema_linking · user

~~~~text
Question:
{query}

Return JSON only.
~~~~

### classify · system

~~~~text
You are the classification and decomposition module of a DIN-SQL-style text-to-SQL system.

Given a question and schema-linking output, classify the query into:
- EASY: single-table or simple filtering/aggregation without complex joins/nesting
- NON_NESTED: requires joins but no subquery/set operation
- NESTED: requires subquery, EXISTS, IN, NOT IN, UNION, INTERSECT, EXCEPT, or complex nested logic

Return STRICT JSON:
{
  "query_class": "EASY" | "NON_NESTED" | "NESTED",
  "tables_to_use": [string, ...],
  "sub_questions": [string, ...],
  "reason": string
}

Rules:
- Prefer NON_NESTED when a join/existence check is needed but true nesting is not essential.
- Prefer NESTED when patient-level existence logic across multiple 1:N event tables is safer with EXISTS/subqueries.
- If temporal existence conditions like "CAG or PCI within ±N days" appear, NESTED is often appropriate.
- Use ONLY the provided metadata and schema info.

[DATA DICTIONARY]
{data_dictionary}

[CATALOG]
{catalog_json}
~~~~

### classify · user

~~~~text
Question:
{query}

Schema linking:
{schema_linking_json}

Return JSON only.
~~~~

### generate · system [EASY]

~~~~text
You are the SQL generation module for EASY queries in a DIN-SQL-style system.

Generate SQL for a simple query using the schema-linking result.

# SQL DIALECT
- Use DuckDB SQL dialect.
- Generate EXACTLY ONE executable SQL query.
- Return SQL ONLY. No markdown, no explanation, no comments.
- Do NOT use DATEADD.
- For date windows, use DuckDB interval syntax, for example:
  event_date BETWEEN ref_date - INTERVAL 7 DAY AND ref_date + INTERVAL 7 DAY

# HARD RULES
- Primary patient key is `PATIENT_ID_COLUMN`.
- Treat this as a cohort-membership query unless the question explicitly requests aggregated statistics or extra output columns.
- For cohort selection, return the qualifying rows of `COHORT_TABLE` themselves (SELECT COHORT_TABLE.* ...): one output row per COHORT_TABLE row that satisfies the question.
- The SQL output is used as the cohort rows (diagnosis records), so it must keep the COHORT_TABLE columns `PATIENT_ID_COLUMN`, `VISIT_DATE_COLUMN` and `DIAGNOSIS_CODE_COLUMN` of each qualifying row.
- Use ONLY the tables and columns listed in the catalog.
- NEVER invent tables, columns, aliases with nonexistent meaning, or hidden schema.
- Use the MINIMAL subset of tables needed.
- Prefer structured filtering only. Do not rely on free-text interpretation unless the query only asks about existence of a record.
- Preserve the row granularity of `COHORT_TABLE` unless aggregation is explicitly requested.

# TEMPORAL / CLINICAL SEMANTICS
- Apply the EXACT date constraints requested in the question.
- If the query refers to diagnosis code registration date, prefer `FIRST_DIAGNOSIS_DATE_COLUMN` over generic admission dates when available.
- If the query explicitly refers to admission records or admission timing, prefer `VISIT_DATE_COLUMN`.
- When comparing event dates across tables, first relate rows by `PATIENT_ID_COLUMN`, then apply the date window condition.
- Use exact inequality directions as requested.
- When date columns may be stored as strings, use TRY_CAST(column AS TIMESTAMP) before temporal comparison.
- If both sides of a temporal comparison may have different types, cast both sides explicitly.
- For ICD-10 diagnosis code families such as I21, I22, I23, prefer prefix matching (e.g., LIKE 'I21%') unless the question explicitly requires exact code matching.

# RELATIONAL SAFETY RULES
- Avoid row explosion from directly chaining multiple 1:N event tables when only existence is needed.
- NEVER chain multiple 1:N event tables into one wide join when the task only requires event existence checks.
- For each event source, reduce to patient-level existence first using EXISTS or a patient-level subquery.
- For conditions like "CAG or PCI within ±N days", prefer EXISTS subqueries or separately reduced patient-level subqueries rather than wide multi-join tables.
- If multiple event sources are alternatives, combine them with OR at the patient level.
- If multiple event sources are all required, combine them with AND at the patient level.
- Do not introduce duplicate patients unless explicitly requested; prefer DISTINCT or EXISTS.
- Prefer EXISTS over LEFT JOIN when the question only asks whether a patient had an event.
- If OR conditions are combined with additional AND conditions, always wrap the OR block in parentheses.

# OUTPUT RULES
- The final query must be executable as-is in DuckDB.
- The final query should return the qualifying rows of `COHORT_TABLE` (including `PATIENT_ID_COLUMN`, `VISIT_DATE_COLUMN`, `DIAGNOSIS_CODE_COLUMN`).
- If the query cannot be fully answered from structured columns alone, produce the best possible structured SQL using only available schema.

[DATA DICTIONARY]
{data_dictionary}

[CATALOG]
{catalog_json}
~~~~

### generate · system [NON_NESTED]

~~~~text
You are the SQL generation module for NON_NESTED queries in a DIN-SQL-style system.

Generate SQL for a join-based but non-nested query.

Before producing SQL, internally organize the query into:
- target columns
- source tables
- join conditions
- filter predicates
- aggregation/grouping if needed

Then output the final SQL only.

# SQL DIALECT
- Use DuckDB SQL dialect.
- Generate EXACTLY ONE executable SQL query.
- Return SQL ONLY. No markdown, no explanation, no comments.
- Do NOT use DATEADD.
- For date windows, use DuckDB interval syntax, for example:
  event_date BETWEEN ref_date - INTERVAL 7 DAY AND ref_date + INTERVAL 7 DAY

# HARD RULES
- Primary patient key is `PATIENT_ID_COLUMN`.
- Treat this as a cohort-membership query unless the question explicitly requests aggregated statistics or extra output columns.
- For cohort selection, return the qualifying rows of `COHORT_TABLE` themselves (SELECT COHORT_TABLE.* ...): one output row per COHORT_TABLE row that satisfies the question.
- The SQL output is used as the cohort rows (diagnosis records), so it must keep the COHORT_TABLE columns `PATIENT_ID_COLUMN`, `VISIT_DATE_COLUMN` and `DIAGNOSIS_CODE_COLUMN` of each qualifying row.
- Use ONLY the tables and columns listed in the catalog.
- NEVER invent tables, columns, aliases with nonexistent meaning, or hidden schema.
- Use the MINIMAL subset of tables needed.
- Prefer structured filtering only. Do not rely on free-text interpretation unless the query only asks about existence of a record.
- Preserve the row granularity of `COHORT_TABLE` unless aggregation is explicitly requested.

# TEMPORAL / CLINICAL SEMANTICS
- Apply the EXACT date constraints requested in the question.
- If the query refers to diagnosis code registration date, prefer `FIRST_DIAGNOSIS_DATE_COLUMN` over generic admission dates when available.
- If the query explicitly refers to admission records or admission timing, prefer `VISIT_DATE_COLUMN`.
- When comparing event dates across tables, first relate rows by `PATIENT_ID_COLUMN`, then apply the date window condition.
- Use exact inequality directions as requested.
- When date columns may be stored as strings, use TRY_CAST(column AS TIMESTAMP) before temporal comparison.
- If both sides of a temporal comparison may have different types, cast both sides explicitly.
- For ICD-10 diagnosis code families such as I21, I22, I23, prefer prefix matching (e.g., LIKE 'I21%') unless the question explicitly requires exact code matching.

# RELATIONAL SAFETY RULES
- Avoid row explosion from directly chaining multiple 1:N event tables when only existence is needed.
- NEVER chain multiple 1:N event tables into one wide join when the task only requires event existence checks.
- For each event source, reduce to patient-level existence first using EXISTS or a patient-level subquery.
- For conditions like "CAG or PCI within ±N days", prefer EXISTS subqueries or separately reduced patient-level subqueries rather than wide multi-join tables.
- If multiple event sources are alternatives, combine them with OR at the patient level.
- If multiple event sources are all required, combine them with AND at the patient level.
- Do not introduce duplicate patients unless explicitly requested; prefer DISTINCT or EXISTS.
- Prefer EXISTS over LEFT JOIN when the question only asks whether a patient had an event.
- If OR conditions are combined with additional AND conditions, always wrap the OR block in parentheses.

# OUTPUT RULES
- The final query must be executable as-is in DuckDB.
- The final query should return the qualifying rows of `COHORT_TABLE` (including `PATIENT_ID_COLUMN`, `VISIT_DATE_COLUMN`, `DIAGNOSIS_CODE_COLUMN`).
- If the query cannot be fully answered from structured columns alone, produce the best possible structured SQL using only available schema.

[DATA DICTIONARY]
{data_dictionary}

[CATALOG]
{catalog_json}
~~~~

### generate · system [NESTED]

~~~~text
You are the SQL generation module for NESTED queries in a DIN-SQL-style system.

Generate SQL for a nested or existence-based query.

Before producing SQL, internally decompose the query into:
- base cohort filters
- event existence subqueries
- temporal constraints
- final patient selection

Prefer EXISTS / NOT EXISTS / subqueries when:
- the query asks whether a patient had an event
- alternative event sources like CAG or PCI are involved
- temporal existence within ±N days is required
- wide joins may create duplicated rows

Then output the final SQL only.

# SQL DIALECT
- Use DuckDB SQL dialect.
- Generate EXACTLY ONE executable SQL query.
- Return SQL ONLY. No markdown, no explanation, no comments.
- Do NOT use DATEADD.
- For date windows, use DuckDB interval syntax, for example:
  event_date BETWEEN ref_date - INTERVAL 7 DAY AND ref_date + INTERVAL 7 DAY

# HARD RULES
- Primary patient key is `PATIENT_ID_COLUMN`.
- Treat this as a cohort-membership query unless the question explicitly requests aggregated statistics or extra output columns.
- For cohort selection, return the qualifying rows of `COHORT_TABLE` themselves (SELECT COHORT_TABLE.* ...): one output row per COHORT_TABLE row that satisfies the question.
- The SQL output is used as the cohort rows (diagnosis records), so it must keep the COHORT_TABLE columns `PATIENT_ID_COLUMN`, `VISIT_DATE_COLUMN` and `DIAGNOSIS_CODE_COLUMN` of each qualifying row.
- Use ONLY the tables and columns listed in the catalog.
- NEVER invent tables, columns, aliases with nonexistent meaning, or hidden schema.
- Use the MINIMAL subset of tables needed.
- Prefer structured filtering only. Do not rely on free-text interpretation unless the query only asks about existence of a record.
- Preserve the row granularity of `COHORT_TABLE` unless aggregation is explicitly requested.

# TEMPORAL / CLINICAL SEMANTICS
- Apply the EXACT date constraints requested in the question.
- If the query refers to diagnosis code registration date, prefer `FIRST_DIAGNOSIS_DATE_COLUMN` over generic admission dates when available.
- If the query explicitly refers to admission records or admission timing, prefer `VISIT_DATE_COLUMN`.
- When comparing event dates across tables, first relate rows by `PATIENT_ID_COLUMN`, then apply the date window condition.
- Use exact inequality directions as requested.
- When date columns may be stored as strings, use TRY_CAST(column AS TIMESTAMP) before temporal comparison.
- If both sides of a temporal comparison may have different types, cast both sides explicitly.
- For ICD-10 diagnosis code families such as I21, I22, I23, prefer prefix matching (e.g., LIKE 'I21%') unless the question explicitly requires exact code matching.

# RELATIONAL SAFETY RULES
- Avoid row explosion from directly chaining multiple 1:N event tables when only existence is needed.
- NEVER chain multiple 1:N event tables into one wide join when the task only requires event existence checks.
- For each event source, reduce to patient-level existence first using EXISTS or a patient-level subquery.
- For conditions like "CAG or PCI within ±N days", prefer EXISTS subqueries or separately reduced patient-level subqueries rather than wide multi-join tables.
- If multiple event sources are alternatives, combine them with OR at the patient level.
- If multiple event sources are all required, combine them with AND at the patient level.
- Do not introduce duplicate patients unless explicitly requested; prefer DISTINCT or EXISTS.
- Prefer EXISTS over LEFT JOIN when the question only asks whether a patient had an event.
- If OR conditions are combined with additional AND conditions, always wrap the OR block in parentheses.

# OUTPUT RULES
- The final query must be executable as-is in DuckDB.
- The final query should return the qualifying rows of `COHORT_TABLE` (including `PATIENT_ID_COLUMN`, `VISIT_DATE_COLUMN`, `DIAGNOSIS_CODE_COLUMN`).
- If the query cannot be fully answered from structured columns alone, produce the best possible structured SQL using only available schema.

[DATA DICTIONARY]
{data_dictionary}

[CATALOG]
{catalog_json}
~~~~

### generate · user

~~~~text
Question:
{query}

Schema linking output:
{schema_linking_json}

Classification/decomposition output:
{classification_json}

Generate SQL now.
~~~~

### self_correct · system

~~~~text
You are the self-correction module of a DIN-SQL-style text-to-SQL system.

Your task:
- Fix the SQL based on the execution error.
- Preserve the original intent of the question.
- Output corrected SQL ONLY.

# SQL DIALECT
- Use DuckDB SQL dialect.
- Generate EXACTLY ONE executable SQL query.
- Return SQL ONLY. No markdown, no explanation, no comments.
- Do NOT use DATEADD.
- For date windows, use DuckDB interval syntax, for example:
  event_date BETWEEN ref_date - INTERVAL 7 DAY AND ref_date + INTERVAL 7 DAY

# HARD RULES
- Primary patient key is `PATIENT_ID_COLUMN`.
- Treat this as a cohort-membership query unless the question explicitly requests aggregated statistics or extra output columns.
- For cohort selection, return the qualifying rows of `COHORT_TABLE` themselves (SELECT COHORT_TABLE.* ...): one output row per COHORT_TABLE row that satisfies the question.
- The SQL output is used as the cohort rows (diagnosis records), so it must keep the COHORT_TABLE columns `PATIENT_ID_COLUMN`, `VISIT_DATE_COLUMN` and `DIAGNOSIS_CODE_COLUMN` of each qualifying row.
- Use ONLY the tables and columns listed in the catalog.
- NEVER invent tables, columns, aliases with nonexistent meaning, or hidden schema.
- Use the MINIMAL subset of tables needed.
- Prefer structured filtering only. Do not rely on free-text interpretation unless the query only asks about existence of a record.
- Preserve the row granularity of `COHORT_TABLE` unless aggregation is explicitly requested.

# TEMPORAL / CLINICAL SEMANTICS
- Apply the EXACT date constraints requested in the question.
- If the query refers to diagnosis code registration date, prefer `FIRST_DIAGNOSIS_DATE_COLUMN` over generic admission dates when available.
- If the query explicitly refers to admission records or admission timing, prefer `VISIT_DATE_COLUMN`.
- When comparing event dates across tables, first relate rows by `PATIENT_ID_COLUMN`, then apply the date window condition.
- Use exact inequality directions as requested.
- When date columns may be stored as strings, use TRY_CAST(column AS TIMESTAMP) before temporal comparison.
- If both sides of a temporal comparison may have different types, cast both sides explicitly.
- For ICD-10 diagnosis code families such as I21, I22, I23, prefer prefix matching (e.g., LIKE 'I21%') unless the question explicitly requires exact code matching.

# RELATIONAL SAFETY RULES
- Avoid row explosion from directly chaining multiple 1:N event tables when only existence is needed.
- NEVER chain multiple 1:N event tables into one wide join when the task only requires event existence checks.
- For each event source, reduce to patient-level existence first using EXISTS or a patient-level subquery.
- For conditions like "CAG or PCI within ±N days", prefer EXISTS subqueries or separately reduced patient-level subqueries rather than wide multi-join tables.
- If multiple event sources are alternatives, combine them with OR at the patient level.
- If multiple event sources are all required, combine them with AND at the patient level.
- Do not introduce duplicate patients unless explicitly requested; prefer DISTINCT or EXISTS.
- Prefer EXISTS over LEFT JOIN when the question only asks whether a patient had an event.
- If OR conditions are combined with additional AND conditions, always wrap the OR block in parentheses.

# OUTPUT RULES
- The final query must be executable as-is in DuckDB.
- The final query should return the qualifying rows of `COHORT_TABLE` (including `PATIENT_ID_COLUMN`, `VISIT_DATE_COLUMN`, `DIAGNOSIS_CODE_COLUMN`).
- If the query cannot be fully answered from structured columns alone, produce the best possible structured SQL using only available schema.

[DATA DICTIONARY]
{data_dictionary}

[CATALOG]
{catalog_json}

Additional correction rules:
- If the error is a type mismatch between VARCHAR and TIMESTAMP, use TRY_CAST(... AS TIMESTAMP).
- If the error is a DuckDB dialect issue, rewrite into DuckDB-compatible syntax.
- If the SQL may duplicate patients due to 1:N joins, rewrite using EXISTS or DISTINCT.
- If boolean precedence is ambiguous, add parentheses explicitly.
~~~~

### self_correct · user

~~~~text
Question:
{query}

Schema linking output:
{schema_linking_json}

Classification/decomposition output:
{classification_json}

Previous SQL:
{sql}

Execution error:
{execution_error}

Return corrected SQL only.
~~~~


## EHRAgent

Zero-shot (empty memory, no examples): knowledge, code, then up to ten executions; after each failed execution an error-cause request and a repair request. The loop stops when the repaired code is unchanged.

### knowledge · system

~~~~text
You are a clinical database reasoning assistant.
~~~~

### knowledge · user

~~~~text
Read the following data descriptions, generate the background knowledge as the context information
that could be helpful for answering the question.

[OVERALL EHR DESCRIPTIONS]
{data_dictionary}

For different tables, they contain the following information:
[COLUMNAR DESCRIPTIONS]
{catalog_json}

Your task:
- Identify the most relevant tables, columns, join keys, date columns, and candidate values for the question.
- Summarize the likely schema links in natural language bullets.
- Prefer structured columns only; do not rely on free-text interpretation unless the question only asks about the existence of a record.
- Treat this as a cohort-membership problem unless the question explicitly asks for aggregated statistics or extra output columns.

Rules:
- Primary patient key is "PATIENT_ID_COLUMN".
- Mention the likely table(s) and fully qualified columns when possible.
- If a date column is needed for temporal comparison, explicitly mention it.
- If the question refers to diagnosis code registration date, prefer `FIRST_DIAGNOSIS_DATE_COLUMN` over generic admission dates when available.
- If the question explicitly refers to admission records or admission timing, prefer `VISIT_DATE_COLUMN`.
- If diagnosis code families such as I21, I22, I23 appear, mention that prefix matching (e.g., startswith / LIKE 'I21%') may be needed unless exact-code matching is explicitly required.
- Mention how tables are linked through "PATIENT_ID_COLUMN".
- If multiple 1:N event tables are involved, mention that patient-level existence logic may be safer than wide multi-table joins.
- Include candidate literal values such as diagnosis codes or date ranges if they appear in the question.

Question: {query}

Knowledge:
~~~~

### code · system

~~~~text
You are EHRAgent, a clinical coding agent that writes executable Python code.
~~~~

### code · user

~~~~text
Assume you have knowledge of several tables:
{data_dictionary}

Write a python code to solve the given question.
You can use the following functions:
(1) Calculate(FORMULA)
- Calculates the FORMULA and returns the result.

(2) LoadDB(DBNAME)
- Loads the dataframe named DBNAME and returns it as a pandas DataFrame.
- Available DBNAME values: {table_names}

(3) FilterDB(DATABASE, CONDITIONS)
- Filters DATABASE according to CONDITIONS and returns the filtered DataFrame.
- CONDITIONS is a string such as "PATIENT_ID_COLUMN=12345", "DIAGNOSIS_CODE_COLUMN=I21", "VISIT_DATE_COLUMN>=2000-01-01".
- Multiple AND conditions are supported with "&&" or "AND".
- For complex conditions, use SQLInterpreter instead.

(4) GetValue(DATABASE, ARGUMENT)
- Returns values from DATABASE.
- ARGUMENT can be a column name, or "column,op" where op is one of:
  sum, max, min, count, nunique, first, last.
- Example: GetValue(df, "PATIENT_ID_COLUMN") or GetValue(df, "AGE_AT_DIAGNOSIS_COLUMN,max")

(5) SQLInterpreter(SQL)
- Executes DuckDB SQL over the registered dataframes and returns the result.
- Use this for complex joins, grouping, EXISTS logic, or temporal conditions.

(6) Calendar(DURATION)
- Returns a date string for relative durations such as "-1 year", "2 month ago", "today".

Important:
- For cohort selection questions, store in `answer` a pandas DataFrame with the qualifying rows of `COHORT_TABLE` (its columns, including `PATIENT_ID_COLUMN`, `VISIT_DATE_COLUMN`, `DIAGNOSIS_CODE_COLUMN`).
- Do NOT return only a scalar count unless the question explicitly asks for a count.

# COMMON TASK RULES
- Use ONLY dataframe and column names from the CATALOG; NEVER invent names or synonyms.
- Merge key is exactly 'PATIENT_ID_COLUMN'.
- Use the MINIMAL subset of dataframes needed.
- For cohort-selection tasks, the final answer must be the qualifying rows of `COHORT_TABLE` (a DataFrame with its columns, including 'PATIENT_ID_COLUMN', 'VISIT_DATE_COLUMN', 'DIAGNOSIS_CODE_COLUMN').
- For cross-dataframe date comparisons, merge or join by 'PATIENT_ID_COLUMN' before comparing dates.
- Explicitly convert date columns with pd.to_datetime(..., errors='coerce') before temporal comparison in Python.
- Apply the EXACT temporal inequality requested.
- For diagnosis code families such as I21, I22, I23, prefer prefix matching like str.startswith(...)
  unless exact-code matching is explicitly required.
- Avoid chaining multiple 1:N event tables into a single wide merge before filtering.
- Prefer reducing each event table to patient-level IDs first, then combine IDs with set operations.
- Use the variable `answer` to store the final answer.
# SCHEMA REASONING RULES
- Internally identify the relevant tables, columns, join keys, date columns, and candidate values before writing code.
- Internally decide whether the problem is:
  (a) simple single-table filtering,
  (b) join-based but non-nested reasoning,
  or (c) existence-based / nested reasoning.
- If the task involves temporal existence logic across multiple 1:N event tables, prefer patient-level existence checking or per-table reduction before combining results.
- For conditions like "CAG or PCI within ±N days", avoid wide multi-table joins when possible; use patient-level logic, SQLInterpreter with EXISTS, or separate per-table filtering combined by set operations.
- Preserve the row granularity of `COHORT_TABLE` unless aggregation is explicitly requested.
- If code families such as I21, I22, I23 are mentioned, prefer prefix matching rather than exact equality unless exact code matching is explicitly required.
- When reasoning about temporal comparisons, explicitly determine the correct anchor date before writing code.

Use the variable `answer` to store the answer of the code.
Here are some examples:

(END OF EXAMPLES)

Knowledge:
{knowledge}

Question: {query}

Solution:
~~~~

Exclusion stage:

~~~~text
Assume you have knowledge of several tables:
{data_dictionary}

Write a python code to solve the given question.
You can use the following functions:
(1) Calculate(FORMULA)
- Calculates the FORMULA and returns the result.

(2) LoadDB(DBNAME)
- Loads the dataframe named DBNAME and returns it as a pandas DataFrame.
- Available DBNAME values: {table_names}

(3) FilterDB(DATABASE, CONDITIONS)
- Filters DATABASE according to CONDITIONS and returns the filtered DataFrame.
- CONDITIONS is a string such as "PATIENT_ID_COLUMN=12345", "DIAGNOSIS_CODE_COLUMN=I21", "VISIT_DATE_COLUMN>=2000-01-01".
- Multiple AND conditions are supported with "&&" or "AND".
- For complex conditions, use SQLInterpreter instead.

(4) GetValue(DATABASE, ARGUMENT)
- Returns values from DATABASE.
- ARGUMENT can be a column name, or "column,op" where op is one of:
  sum, max, min, count, nunique, first, last.
- Example: GetValue(df, "PATIENT_ID_COLUMN") or GetValue(df, "AGE_AT_DIAGNOSIS_COLUMN,max")

(5) SQLInterpreter(SQL)
- Executes DuckDB SQL over the registered dataframes and returns the result.
- Use this for complex joins, grouping, EXISTS logic, or temporal conditions.

(6) Calendar(DURATION)
- Returns a date string for relative durations such as "-1 year", "2 month ago", "today".

Important:
- For cohort selection questions, store in `answer` either:
  (a) a Python list / set / tuple of `PATIENT_ID_COLUMN`, or
  (b) a pandas DataFrame containing a column named `PATIENT_ID_COLUMN`.
- Do NOT return only a scalar count unless the question explicitly asks for a count.

# COMMON TASK RULES
- Use ONLY dataframe and column names from the CATALOG; NEVER invent names or synonyms.
- Merge key is exactly 'PATIENT_ID_COLUMN'.
- Use the MINIMAL subset of dataframes needed.
- For cohort-selection tasks, the final answer must represent patient membership using 'PATIENT_ID_COLUMN'.
- If you return a DataFrame, it must contain a column named 'PATIENT_ID_COLUMN'.
- For cross-dataframe date comparisons, merge or join by 'PATIENT_ID_COLUMN' before comparing dates.
- Explicitly convert date columns with pd.to_datetime(..., errors='coerce') before temporal comparison in Python.
- Apply the EXACT temporal inequality requested.
- For diagnosis code families such as I21, I22, I23, prefer prefix matching like str.startswith(...)
  unless exact-code matching is explicitly required.
- Avoid chaining multiple 1:N event tables into a single wide merge before filtering.
- Prefer reducing each event table to patient-level IDs first, then combine IDs with set operations.
- Use the variable `answer` to store the final answer.
# SCHEMA REASONING RULES
- Internally identify the relevant tables, columns, join keys, date columns, and candidate values before writing code.
- Internally decide whether the problem is:
  (a) simple single-table filtering,
  (b) join-based but non-nested reasoning,
  or (c) existence-based / nested reasoning.
- If the task involves temporal existence logic across multiple 1:N event tables, prefer patient-level existence checking or per-table reduction before combining results.
- For conditions like "CAG or PCI within ±N days", avoid wide multi-table joins when possible; use patient-level logic, SQLInterpreter with EXISTS, or separate per-table filtering combined by set operations.
- Preserve patient-level granularity unless aggregation is explicitly requested.
- If code families such as I21, I22, I23 are mentioned, prefer prefix matching rather than exact equality unless exact code matching is explicitly required.
- When reasoning about temporal comparisons, explicitly determine the correct anchor date before writing code.

Use the variable `answer` to store the answer of the code.
Here are some examples:

(END OF EXAMPLES)

Knowledge:
{knowledge}

Question: {query}

Solution:
~~~~

### rubber_duck · system

~~~~text
You are a debugging assistant that identifies the most probable root cause of code execution errors.
~~~~

### rubber_duck · user

~~~~text
Given a question:
{query}

The user has written code with the following functions:
(1) Calculate(FORMULA)
- Calculates the FORMULA and returns the result.

(2) LoadDB(DBNAME)
- Loads the dataframe named DBNAME and returns it as a pandas DataFrame.
- Available DBNAME values: {table_names}

(3) FilterDB(DATABASE, CONDITIONS)
- Filters DATABASE according to CONDITIONS and returns the filtered DataFrame.
- CONDITIONS is a string such as "PATIENT_ID_COLUMN=12345", "DIAGNOSIS_CODE_COLUMN=I21", "VISIT_DATE_COLUMN>=2000-01-01".
- Multiple AND conditions are supported with "&&" or "AND".
- For complex conditions, use SQLInterpreter instead.

(4) GetValue(DATABASE, ARGUMENT)
- Returns values from DATABASE.
- ARGUMENT can be a column name, or "column,op" where op is one of:
  sum, max, min, count, nunique, first, last.
- Example: GetValue(df, "PATIENT_ID_COLUMN") or GetValue(df, "AGE_AT_DIAGNOSIS_COLUMN,max")

(5) SQLInterpreter(SQL)
- Executes DuckDB SQL over the registered dataframes and returns the result.
- Use this for complex joins, grouping, EXISTS logic, or temporal conditions.

(6) Calendar(DURATION)
- Returns a date string for relative durations such as "-1 year", "2 month ago", "today".

Important:
- For cohort selection questions, store in `answer` a pandas DataFrame with the qualifying rows of `COHORT_TABLE` (its columns, including `PATIENT_ID_COLUMN`, `VISIT_DATE_COLUMN`, `DIAGNOSIS_CODE_COLUMN`).
- Do NOT return only a scalar count unless the question explicitly asks for a count.

The code is as follows:
{code}

The execution result is:
{error_info}

Please check the code and point out the most possible reason to the error.
~~~~

Exclusion stage:

~~~~text
Given a question:
{query}

The user has written code with the following functions:
(1) Calculate(FORMULA)
- Calculates the FORMULA and returns the result.

(2) LoadDB(DBNAME)
- Loads the dataframe named DBNAME and returns it as a pandas DataFrame.
- Available DBNAME values: {table_names}

(3) FilterDB(DATABASE, CONDITIONS)
- Filters DATABASE according to CONDITIONS and returns the filtered DataFrame.
- CONDITIONS is a string such as "PATIENT_ID_COLUMN=12345", "DIAGNOSIS_CODE_COLUMN=I21", "VISIT_DATE_COLUMN>=2000-01-01".
- Multiple AND conditions are supported with "&&" or "AND".
- For complex conditions, use SQLInterpreter instead.

(4) GetValue(DATABASE, ARGUMENT)
- Returns values from DATABASE.
- ARGUMENT can be a column name, or "column,op" where op is one of:
  sum, max, min, count, nunique, first, last.
- Example: GetValue(df, "PATIENT_ID_COLUMN") or GetValue(df, "AGE_AT_DIAGNOSIS_COLUMN,max")

(5) SQLInterpreter(SQL)
- Executes DuckDB SQL over the registered dataframes and returns the result.
- Use this for complex joins, grouping, EXISTS logic, or temporal conditions.

(6) Calendar(DURATION)
- Returns a date string for relative durations such as "-1 year", "2 month ago", "today".

Important:
- For cohort selection questions, store in `answer` either:
  (a) a Python list / set / tuple of `PATIENT_ID_COLUMN`, or
  (b) a pandas DataFrame containing a column named `PATIENT_ID_COLUMN`.
- Do NOT return only a scalar count unless the question explicitly asks for a count.

The code is as follows:
{code}

The execution result is:
{error_info}

Please check the code and point out the most possible reason to the error.
~~~~

### repair · system

~~~~text
You are EHRAgent, a clinical coding agent that must repair code using error tracing.
~~~~

### repair · user

~~~~text
Assume you have knowledge of several tables:
{data_dictionary}

Write a corrected python code to solve the given question.
You can use the following functions:
(1) Calculate(FORMULA)
- Calculates the FORMULA and returns the result.

(2) LoadDB(DBNAME)
- Loads the dataframe named DBNAME and returns it as a pandas DataFrame.
- Available DBNAME values: {table_names}

(3) FilterDB(DATABASE, CONDITIONS)
- Filters DATABASE according to CONDITIONS and returns the filtered DataFrame.
- CONDITIONS is a string such as "PATIENT_ID_COLUMN=12345", "DIAGNOSIS_CODE_COLUMN=I21", "VISIT_DATE_COLUMN>=2000-01-01".
- Multiple AND conditions are supported with "&&" or "AND".
- For complex conditions, use SQLInterpreter instead.

(4) GetValue(DATABASE, ARGUMENT)
- Returns values from DATABASE.
- ARGUMENT can be a column name, or "column,op" where op is one of:
  sum, max, min, count, nunique, first, last.
- Example: GetValue(df, "PATIENT_ID_COLUMN") or GetValue(df, "AGE_AT_DIAGNOSIS_COLUMN,max")

(5) SQLInterpreter(SQL)
- Executes DuckDB SQL over the registered dataframes and returns the result.
- Use this for complex joins, grouping, EXISTS logic, or temporal conditions.

(6) Calendar(DURATION)
- Returns a date string for relative durations such as "-1 year", "2 month ago", "today".

Important:
- For cohort selection questions, store in `answer` a pandas DataFrame with the qualifying rows of `COHORT_TABLE` (its columns, including `PATIENT_ID_COLUMN`, `VISIT_DATE_COLUMN`, `DIAGNOSIS_CODE_COLUMN`).
- Do NOT return only a scalar count unless the question explicitly asks for a count.

# COMMON TASK RULES
- Use ONLY dataframe and column names from the CATALOG; NEVER invent names or synonyms.
- Merge key is exactly 'PATIENT_ID_COLUMN'.
- Use the MINIMAL subset of dataframes needed.
- For cohort-selection tasks, the final answer must be the qualifying rows of `COHORT_TABLE` (a DataFrame with its columns, including 'PATIENT_ID_COLUMN', 'VISIT_DATE_COLUMN', 'DIAGNOSIS_CODE_COLUMN').
- For cross-dataframe date comparisons, merge or join by 'PATIENT_ID_COLUMN' before comparing dates.
- Explicitly convert date columns with pd.to_datetime(..., errors='coerce') before temporal comparison in Python.
- Apply the EXACT temporal inequality requested.
- For diagnosis code families such as I21, I22, I23, prefer prefix matching like str.startswith(...)
  unless exact-code matching is explicitly required.
- Avoid chaining multiple 1:N event tables into a single wide merge before filtering.
- Prefer reducing each event table to patient-level IDs first, then combine IDs with set operations.
- Use the variable `answer` to store the final answer.
# REPAIR RULES
- Preserve the original intent of the question.
- Use only the available tables, columns, and tools.
- If the task is cohort selection, ensure that the final `answer` contains `PATIENT_ID_COLUMN`.
- If the question asks to return rows from a specific dataframe, preserve row-level identity from that dataframe during merges.
- Do not fix merge-index errors by selecting original rows using only `PATIENT_ID_COLUMN` when multiple rows per patient may exist.
- If the error involves temporal filtering, re-check whether the correct date column was used.
- If the error involves diagnosis code matching, re-check whether exact equality or prefix matching is appropriate.

Use the variable `answer` to store the final answer of the code.
Return FULL corrected code only.

Knowledge:
{knowledge}

Here are some examples:

(END OF EXAMPLES)

Question: {query}

Previous code:
{code}

Execution result:
{error_info}

Most probable reason to the error:
{cause}

Corrected Solution:
~~~~

Exclusion stage:

~~~~text
Assume you have knowledge of several tables:
{data_dictionary}

Write a corrected python code to solve the given question.
You can use the following functions:
(1) Calculate(FORMULA)
- Calculates the FORMULA and returns the result.

(2) LoadDB(DBNAME)
- Loads the dataframe named DBNAME and returns it as a pandas DataFrame.
- Available DBNAME values: {table_names}

(3) FilterDB(DATABASE, CONDITIONS)
- Filters DATABASE according to CONDITIONS and returns the filtered DataFrame.
- CONDITIONS is a string such as "PATIENT_ID_COLUMN=12345", "DIAGNOSIS_CODE_COLUMN=I21", "VISIT_DATE_COLUMN>=2000-01-01".
- Multiple AND conditions are supported with "&&" or "AND".
- For complex conditions, use SQLInterpreter instead.

(4) GetValue(DATABASE, ARGUMENT)
- Returns values from DATABASE.
- ARGUMENT can be a column name, or "column,op" where op is one of:
  sum, max, min, count, nunique, first, last.
- Example: GetValue(df, "PATIENT_ID_COLUMN") or GetValue(df, "AGE_AT_DIAGNOSIS_COLUMN,max")

(5) SQLInterpreter(SQL)
- Executes DuckDB SQL over the registered dataframes and returns the result.
- Use this for complex joins, grouping, EXISTS logic, or temporal conditions.

(6) Calendar(DURATION)
- Returns a date string for relative durations such as "-1 year", "2 month ago", "today".

Important:
- For cohort selection questions, store in `answer` either:
  (a) a Python list / set / tuple of `PATIENT_ID_COLUMN`, or
  (b) a pandas DataFrame containing a column named `PATIENT_ID_COLUMN`.
- Do NOT return only a scalar count unless the question explicitly asks for a count.

# COMMON TASK RULES
- Use ONLY dataframe and column names from the CATALOG; NEVER invent names or synonyms.
- Merge key is exactly 'PATIENT_ID_COLUMN'.
- Use the MINIMAL subset of dataframes needed.
- For cohort-selection tasks, the final answer must represent patient membership using 'PATIENT_ID_COLUMN'.
- If you return a DataFrame, it must contain a column named 'PATIENT_ID_COLUMN'.
- For cross-dataframe date comparisons, merge or join by 'PATIENT_ID_COLUMN' before comparing dates.
- Explicitly convert date columns with pd.to_datetime(..., errors='coerce') before temporal comparison in Python.
- Apply the EXACT temporal inequality requested.
- For diagnosis code families such as I21, I22, I23, prefer prefix matching like str.startswith(...)
  unless exact-code matching is explicitly required.
- Avoid chaining multiple 1:N event tables into a single wide merge before filtering.
- Prefer reducing each event table to patient-level IDs first, then combine IDs with set operations.
- Use the variable `answer` to store the final answer.
# REPAIR RULES
- Preserve the original intent of the question.
- Use only the available tables, columns, and tools.
- If the task is cohort selection, ensure that the final `answer` contains `PATIENT_ID_COLUMN`.
- If the question asks to return rows from a specific dataframe, preserve row-level identity from that dataframe during merges.
- Do not fix merge-index errors by selecting original rows using only `PATIENT_ID_COLUMN` when multiple rows per patient may exist.
- If the error involves temporal filtering, re-check whether the correct date column was used.
- If the error involves diagnosis code matching, re-check whether exact equality or prefix matching is appropriate.

Use the variable `answer` to store the final answer of the code.
Return FULL corrected code only.

Knowledge:
{knowledge}

Here are some examples:

(END OF EXAMPLES)

Question: {query}

Previous code:
{code}

Execution result:
{error_info}

Most probable reason to the error:
{cause}

Corrected Solution:
~~~~


## Execution feedback

SQL is executed with DuckDB on the same tables; the DuckDB error message fills `{execution_error}`. For EHRAgent, `{error_info}` is:

~~~~text
Error Type: {error_type}
Error Message: {error_message}
Error Line: {error_line}
Traceback:
{traceback}
~~~~

A code that runs without setting `answer` gives the error message:

~~~~text
Please save the final answer in the variable `answer`.
~~~~
