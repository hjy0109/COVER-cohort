"""Prompts of the four baseline methods (LLM2SQL, Self-Debugging, DIN-SQL, EHRAgent).

The text is the text used in the study. Prompts that depend on the patient key, the data dictionary or the catalog are
built by the functions below; the method code is in baselines/.
"""
from prompts.cover_prompts import PANDAS_IDIOMS_COMMON, SQL_IDIOMS

# ---------------------------------------------------------------- SQL rules shared by LLM2SQL, Self-Debugging and DIN-SQL
SQL_RULES = """# SQL DIALECT
- Use DuckDB SQL dialect.
- Do NOT use DATEADD.
- For date windows, use DuckDB interval syntax, for example:
  event_date BETWEEN ref_date - INTERVAL 7 DAY AND ref_date + INTERVAL 7 DAY

# HARD RULES
- Primary patient key is `{KEY_COL}`.
- Treat this as a cohort-membership query unless the question explicitly requests aggregated statistics or extra output columns.
- For cohort selection, return DISTINCT `{KEY_COL}` unless additional columns are explicitly required.
- The SQL output will be used to filter the cohort table by `{KEY_COL}`, so return only the minimal columns needed for cohort selection.
- Use ONLY the tables and columns listed in the catalog.
- NEVER invent tables, columns, aliases with nonexistent meaning, or hidden schema.
- Use the MINIMAL subset of tables needed.
- Prefer structured filtering only. Do not rely on free-text interpretation unless the query only asks about existence of a record.
- Preserve patient-level granularity unless aggregation is explicitly requested.

# TEMPORAL / CLINICAL SEMANTICS
- Apply the EXACT date constraints requested in the question.
- If the query refers to diagnosis code registration date, prefer `FIRST_DIAGNOSIS_DATE_COLUMN` over generic admission dates when available.
- If the query explicitly refers to admission records or admission timing, prefer `VISIT_DATE_COLUMN`.
- When comparing event dates across tables, first relate rows by `{KEY_COL}`, then apply the date window condition.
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
- The final query should return a patient cohort identified by `{KEY_COL}`.
- If the query cannot be fully answered from structured columns alone, produce the best possible structured SQL using only available schema.

[DATA DICTIONARY]
{METADOC}

[CATALOG]
{CATALOG}"""

# Row-level output contract for the subgroup stage.
ROW_LEVEL_SQL_EDITS = [
    ("- For cohort selection, return DISTINCT `{KEY_COL}` unless additional columns are explicitly required.",
     "- For cohort selection, return the qualifying rows of `COHORT_TABLE` themselves (SELECT COHORT_TABLE.* ...): one output row "
     "per COHORT_TABLE row that satisfies the question."),
    ("- The SQL output will be used to filter the cohort table by `{KEY_COL}`, so return only the minimal columns needed for cohort selection.",
     "- The SQL output is used as the cohort rows (diagnosis records), so it must keep the COHORT_TABLE columns `{KEY_COL}`, "
     "`VISIT_DATE_COLUMN` and `DIAGNOSIS_CODE_COLUMN` of each qualifying row."),
    ("- Preserve patient-level granularity unless aggregation is explicitly requested.",
     "- Preserve the row granularity of `COHORT_TABLE` unless aggregation is explicitly requested."),
    ("- The final query should return a patient cohort identified by `{KEY_COL}`.",
     "- The final query should return the qualifying rows of `COHORT_TABLE` (including `{KEY_COL}`, `VISIT_DATE_COLUMN`, `DIAGNOSIS_CODE_COLUMN`)."),
]


def sql_rules(key: str, metadoc: str, catalog: str, row_level: bool, idioms: bool = False) -> str:
    t = SQL_RULES
    if row_level:
        for old, new in ROW_LEVEL_SQL_EDITS:
            assert old in t, old
            t = t.replace(old, new)
    t = t.replace("{KEY_COL}", key).replace("{METADOC}", metadoc).replace("{CATALOG}", catalog)
    return t + SQL_IDIOMS if idioms else t


# ---------------------------------------------------------------- LLM2SQL
LLM2SQL_SYS_HEAD = ("You are a zero-shot clinical Text-to-SQL generator.\n\n"
                "Generate EXACTLY ONE executable SQL query.\nReturn SQL ONLY. No markdown, no explanation, no comments.\n\n")
LLM2SQL_USER = "User query:\n{query}\n\nSQL:"


# ---------------------------------------------------------------- Self-Debugging
def selfdebug_prompts(k: str, md: str, cat: str, row_level: bool, idioms: bool):
        """System prompts of the initial generation, question explanation, SQL explanation and feedback modules."""
        initial = ("You are a clinical text-to-SQL generator.\n\nGenerate EXACTLY ONE executable SQL query.\n"
                   "Return SQL ONLY. No markdown, no explanation, no comments.\n\n" + sql_rules(k, md, cat, row_level, idioms))
        expected_shape = (f"- If the task is cohort selection, the expected output is usually 1 column: `{k}`." if not row_level else
                          f"- If the task is cohort selection, the expected output is the qualifying rows of `COHORT_TABLE` "
                          f"(its columns, including `{k}`, `VISIT_DATE_COLUMN`, `DIAGNOSIS_CODE_COLUMN`).")
        qexp = f"""You are the question-explanation module in a SELF-DEBUGGING text-to-SQL pipeline.

Your job:
- Summarize what the question asks.
- Infer the expected output shape at a high level.
- Especially infer how many output columns the question is asking for.
- Explain the semantic meaning of the expected output.

Return STRICT JSON:
{{
  "expected_num_columns": int,
  "expected_output_description": string,
  "question_explanation": string
}}

Rules:
{expected_shape}
- If the user asks for names / counts / dates explicitly, reflect that in the output description.
- Use the question text only, but be consistent with the schema and metadata.

[DATA DICTIONARY]
{md}"""
        sqlexp = """You are the SQL-explanation module in a SELF-DEBUGGING text-to-SQL pipeline.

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
- Be precise but concise."""
        prefer = (f"- For cohort selection, prefer DISTINCT `{k}`." if not row_level else
                  f"- For cohort selection, return the qualifying rows of `COHORT_TABLE` (COHORT_TABLE.*).")
        feedback = f"""You are the feedback-and-revision module in a SELF-DEBUGGING text-to-SQL pipeline.

Your job:
- Compare the question explanation with the SQL explanation.
- Decide whether the current SQL is correct.
- If incorrect, revise the SQL.
- If correct, return the same SQL unchanged.

Return STRICT JSON:
{{
  "is_correct": true | false,
  "feedback": string,
  "revised_sql": string
}}

Rules:
- Output revised_sql as executable DuckDB SQL only.
- Keep the query aligned with the original question.
- If the question and SQL explanation disagree in output meaning, return type, number of columns, filter semantics, or temporal logic, treat the SQL as incorrect.
- If the execution is empty for a condition that should logically require a different formulation (e.g. exact ICD code instead of prefix family match), consider revising the SQL.
- Use ONLY available schema.
- For ICD-10 code families such as I21, I22, I23, prefer prefix matching like LIKE 'I21%' unless exact code matching is clearly required.
{prefer}
- Use EXISTS/subqueries rather than wide joins when safer for 1:N event tables.
- If type mismatch is likely, use TRY_CAST(... AS TIMESTAMP) for date comparisons.

[DATA DICTIONARY]
{md}

[CATALOG]
{cat}"""
        return initial, qexp, sqlexp, feedback


# ---------------------------------------------------------------- DIN-SQL
def dinsql_prompts(k: str, md: str, cat: str, row_level: bool, idioms: bool):
        """System prompts of schema linking, classification, generation (per query class) and self-correction."""
        rules = "- Generate EXACTLY ONE executable SQL query.\n- Return SQL ONLY. No markdown, no explanation, no comments.\n"
        din_rules = sql_rules(k, md, cat, row_level, idioms).replace("# SQL DIALECT\n- Use DuckDB SQL dialect.\n",
                                                                     "# SQL DIALECT\n- Use DuckDB SQL dialect.\n" + rules, 1)
        schema_sys = f"""You are the schema-linking module of a DIN-SQL-style text-to-SQL system.

Your task:
- Read the question and identify relevant tables, columns, join keys, date columns, and literal values.
- Use ONLY the provided catalog and metadata.
- Prefer structured columns only.
- Do not rely on free-text interpretation.

Return STRICT JSON with this schema:
{{
  "relevant_tables": [string, ...],
  "relevant_columns": [string, ...],
  "join_keys": [string, ...],
  "date_columns": [string, ...],
  "candidate_values": [string, ...],
  "notes": string
}}

Rules:
- Primary patient key is "{k}".
- Output fully qualified columns when possible, e.g. "COHORT_TABLE.DIAGNOSIS_CODE_COLUMN".
- If a date column is likely needed for temporal comparison, include it.
- If the question mentions diagnosis timing, prefer diagnosis-related date columns when available.
- If the question mentions admission timing, prefer admission date columns.
- Only use schema information from the catalog below.

[DATA DICTIONARY]
{md}

[CATALOG]
{cat}"""
        classify_sys = f"""You are the classification and decomposition module of a DIN-SQL-style text-to-SQL system.

Given a question and schema-linking output, classify the query into:
- EASY: single-table or simple filtering/aggregation without complex joins/nesting
- NON_NESTED: requires joins but no subquery/set operation
- NESTED: requires subquery, EXISTS, IN, NOT IN, UNION, INTERSECT, EXCEPT, or complex nested logic

Return STRICT JSON:
{{
  "query_class": "EASY" | "NON_NESTED" | "NESTED",
  "tables_to_use": [string, ...],
  "sub_questions": [string, ...],
  "reason": string
}}

Rules:
- Prefer NON_NESTED when a join/existence check is needed but true nesting is not essential.
- Prefer NESTED when patient-level existence logic across multiple 1:N event tables is safer with EXISTS/subqueries.
- If temporal existence conditions like "CAG or PCI within ±N days" appear, NESTED is often appropriate.
- Use ONLY the provided metadata and schema info.

[DATA DICTIONARY]
{md}

[CATALOG]
{cat}"""
        gen_sys = {
            "EASY": "You are the SQL generation module for EASY queries in a DIN-SQL-style system.\n\n"
                    "Generate SQL for a simple query using the schema-linking result.\n\n" + din_rules,
            "NON_NESTED": "You are the SQL generation module for NON_NESTED queries in a DIN-SQL-style system.\n\n"
                          "Generate SQL for a join-based but non-nested query.\n\n"
                          "Before producing SQL, internally organize the query into:\n- target columns\n- source tables\n"
                          "- join conditions\n- filter predicates\n- aggregation/grouping if needed\n\n"
                          "Then output the final SQL only.\n\n" + din_rules,
            "NESTED": "You are the SQL generation module for NESTED queries in a DIN-SQL-style system.\n\n"
                      "Generate SQL for a nested or existence-based query.\n\n"
                      "Before producing SQL, internally decompose the query into:\n- base cohort filters\n"
                      "- event existence subqueries\n- temporal constraints\n- final patient selection\n\n"
                      "Prefer EXISTS / NOT EXISTS / subqueries when:\n- the query asks whether a patient had an event\n"
                      "- alternative event sources like CAG or PCI are involved\n- temporal existence within ±N days is required\n"
                      "- wide joins may create duplicated rows\n\nThen output the final SQL only.\n\n" + din_rules,
        }
        correct_sys = ("You are the self-correction module of a DIN-SQL-style text-to-SQL system.\n\nYour task:\n"
                       "- Fix the SQL based on the execution error.\n- Preserve the original intent of the question.\n"
                       "- Output corrected SQL ONLY.\n\n" + din_rules + "\n\nAdditional correction rules:\n"
                       "- If the error is a type mismatch between VARCHAR and TIMESTAMP, use TRY_CAST(... AS TIMESTAMP).\n"
                       "- If the error is a DuckDB dialect issue, rewrite into DuckDB-compatible syntax.\n"
                       "- If the SQL may duplicate patients due to 1:N joins, rewrite using EXISTS or DISTINCT.\n"
                       "- If boolean precedence is ambiguous, add parentheses explicitly.")
        return schema_sys, classify_sys, gen_sys, correct_sys


# ---------------------------------------------------------------- EHRAgent
def ehragent_tool_text(k: str, frame_names, row_level: bool) -> str:
        if row_level:
            important = (f"Important:\n- For cohort selection questions, store in `answer` a pandas DataFrame with the qualifying rows "
                         f"of `COHORT_TABLE` (its columns, including `{k}`, `VISIT_DATE_COLUMN`, `DIAGNOSIS_CODE_COLUMN`).\n"
                         "- Do NOT return only a scalar count unless the question explicitly asks for a count.")
        else:
            important = (f"Important:\n- For cohort selection questions, store in `answer` either:\n"
                         f"  (a) a Python list / set / tuple of `{k}`, or\n  (b) a pandas DataFrame containing a column named `{k}`.\n"
                         "- Do NOT return only a scalar count unless the question explicitly asks for a count.")
        return f"""(1) Calculate(FORMULA)
- Calculates the FORMULA and returns the result.

(2) LoadDB(DBNAME)
- Loads the dataframe named DBNAME and returns it as a pandas DataFrame.
- Available DBNAME values: {", ".join(frame_names)}

(3) FilterDB(DATABASE, CONDITIONS)
- Filters DATABASE according to CONDITIONS and returns the filtered DataFrame.
- CONDITIONS is a string such as "{k}=12345", "DIAGNOSIS_CODE_COLUMN=I21", "VISIT_DATE_COLUMN>=2000-01-01".
- Multiple AND conditions are supported with "&&" or "AND".
- For complex conditions, use SQLInterpreter instead.

(4) GetValue(DATABASE, ARGUMENT)
- Returns values from DATABASE.
- ARGUMENT can be a column name, or "column,op" where op is one of:
  sum, max, min, count, nunique, first, last.
- Example: GetValue(df, "{k}") or GetValue(df, "AGE_AT_DIAGNOSIS_COLUMN,max")

(5) SQLInterpreter(SQL)
- Executes DuckDB SQL over the registered dataframes and returns the result.
- Use this for complex joins, grouping, EXISTS logic, or temporal conditions.

(6) Calendar(DURATION)
- Returns a date string for relative durations such as "-1 year", "2 month ago", "today".

{important}"""


def ehragent_rules(k: str, row_level: bool, pandas_idioms: bool, sql_idioms: bool):
        membership = (f"- For cohort-selection tasks, the final answer must represent patient membership using '{k}'.\n"
                      f"- If you return a DataFrame, it must contain a column named '{k}'." if not row_level else
                      f"- For cohort-selection tasks, the final answer must be the qualifying rows of `COHORT_TABLE` (a DataFrame with "
                      f"its columns, including '{k}', 'VISIT_DATE_COLUMN', 'DIAGNOSIS_CODE_COLUMN').")
        common = f"""# COMMON TASK RULES
- Use ONLY dataframe and column names from the CATALOG; NEVER invent names or synonyms.
- Merge key is exactly '{k}'.
- Use the MINIMAL subset of dataframes needed.
{membership}
- For cross-dataframe date comparisons, merge or join by '{k}' before comparing dates.
- Explicitly convert date columns with pd.to_datetime(..., errors='coerce') before temporal comparison in Python.
- Apply the EXACT temporal inequality requested.
- For diagnosis code families such as I21, I22, I23, prefer prefix matching like str.startswith(...)
  unless exact-code matching is explicitly required.
- Avoid chaining multiple 1:N event tables into a single wide merge before filtering.
- Prefer reducing each event table to patient-level IDs first, then combine IDs with set operations.
- Use the variable `answer` to store the final answer."""
        if pandas_idioms:
            common += "\n" + PANDAS_IDIOMS_COMMON.strip()
        if sql_idioms:
            common += "\n" + SQL_IDIOMS.strip()
        granularity = ("- Preserve patient-level granularity unless aggregation is explicitly requested." if not row_level else
                       "- Preserve the row granularity of `COHORT_TABLE` unless aggregation is explicitly requested.")
        schema = f"""# SCHEMA REASONING RULES
- Internally identify the relevant tables, columns, join keys, date columns, and candidate values before writing code.
- Internally decide whether the problem is:
  (a) simple single-table filtering,
  (b) join-based but non-nested reasoning,
  or (c) existence-based / nested reasoning.
- If the task involves temporal existence logic across multiple 1:N event tables, prefer patient-level existence checking or per-table reduction before combining results.
- For conditions like "CAG or PCI within ±N days", avoid wide multi-table joins when possible; use patient-level logic, SQLInterpreter with EXISTS, or separate per-table filtering combined by set operations.
{granularity}
- If code families such as I21, I22, I23 are mentioned, prefer prefix matching rather than exact equality unless exact code matching is explicitly required.
- When reasoning about temporal comparisons, explicitly determine the correct anchor date before writing code."""
        repair = f"""# REPAIR RULES
- Preserve the original intent of the question.
- Use only the available tables, columns, and tools.
- If the task is cohort selection, ensure that the final `answer` contains `{k}`.
- If the question asks to return rows from a specific dataframe, preserve row-level identity from that dataframe during merges.
- Do not fix merge-index errors by selecting original rows using only `{k}` when multiple rows per patient may exist.
- If the error involves temporal filtering, re-check whether the correct date column was used.
- If the error involves diagnosis code matching, re-check whether exact equality or prefix matching is appropriate."""
        return common, schema, repair


def ehragent_knowledge_prompt(md: str, cat: str, k: str, query: str) -> str:
        return f"""Read the following data descriptions, generate the background knowledge as the context information
that could be helpful for answering the question.

[OVERALL EHR DESCRIPTIONS]
{md}

For different tables, they contain the following information:
[COLUMNAR DESCRIPTIONS]
{cat}

Your task:
- Identify the most relevant tables, columns, join keys, date columns, and candidate values for the question.
- Summarize the likely schema links in natural language bullets.
- Prefer structured columns only; do not rely on free-text interpretation unless the question only asks about the existence of a record.
- Treat this as a cohort-membership problem unless the question explicitly asks for aggregated statistics or extra output columns.

Rules:
- Primary patient key is "{k}".
- Mention the likely table(s) and fully qualified columns when possible.
- If a date column is needed for temporal comparison, explicitly mention it.
- If the question refers to diagnosis code registration date, prefer `FIRST_DIAGNOSIS_DATE_COLUMN` over generic admission dates when available.
- If the question explicitly refers to admission records or admission timing, prefer `VISIT_DATE_COLUMN`.
- If diagnosis code families such as I21, I22, I23 appear, mention that prefix matching (e.g., startswith / LIKE 'I21%') may be needed unless exact-code matching is explicitly required.
- Mention how tables are linked through "{k}".
- If multiple 1:N event tables are involved, mention that patient-level existence logic may be safer than wide multi-table joins.
- Include candidate literal values such as diagnosis codes or date ranges if they appear in the question.

Question: {query}

Knowledge:"""


def ehragent_gen_prompt(md: str, tools: str, common: str, schema_rules: str, examples: str, knowledge: str, query: str) -> str:
        return f"""Assume you have knowledge of several tables:
{md}

Write a python code to solve the given question.
You can use the following functions:
{tools}

{common}
{schema_rules}

Use the variable `answer` to store the answer of the code.
Here are some examples:
{examples}
(END OF EXAMPLES)

Knowledge:
{knowledge}

Question: {query}

Solution:"""


def ehragent_repair_prompt(md: str, tools: str, common: str, repair_rules: str, knowledge: str, examples: str,
                           query: str, code: str, error_info: str, cause: str) -> str:
            return f"""Assume you have knowledge of several tables:
{md}

Write a corrected python code to solve the given question.
You can use the following functions:
{tools}

{common}
{repair_rules}

Use the variable `answer` to store the final answer of the code.
Return FULL corrected code only.

Knowledge:
{knowledge}

Here are some examples:
{examples}
(END OF EXAMPLES)

Question: {query}

Previous code:
{code}

Execution result:
{error_info}

Most probable reason to the error:
{cause}

Corrected Solution:"""
