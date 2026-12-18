"""Prompts and data dictionaries of COVER.

Table and column names are generic English placeholders for the source EHR schema (see README.md, Input data).
Apart from these names the prompt text is the text used in the study; the README lists the remaining edits.
"""


# ---------------------------------------------------------------- data dictionaries
RULES_AND_CONVENTIONS = """[RULES & CONVENTIONS]
- Before comparing dates across different dataframes, always merge on the key ('PATIENT_ID_COLUMN') to align rows.
- Convert to datetime with pd.to_datetime before any date comparisons.
- For code matching (DIAGNOSIS_CODE_COLUMN), use string prefix checks (e.g., .str.startswith(('I60','I61','I62'))).
- Never invent dataframe or column names. Refer only to the CATALOG (COLS_BY_DF) or columns created earlier in the current code block.
- Do not reference unnecessary dataframes (minimal-frame principle).
"""

_SUBGROUP_TABLES = """[DATA DICTIONARY — prose]

COHORT_TABLE (cohort):
- Patient cohort table and diagnosis records per visit/admission (patient 1:N).
- Key: 'PATIENT_ID_COLUMN'
- First diagnosis record date: 'FIRST_DIAGNOSIS_DATE_COLUMN' (datetime)
- Admission date: 'VISIT_DATE_COLUMN' (datetime)
- Discharge date: 'DISCHARGE_DATE_COLUMN' (datetime)
- Code column: 'DIAGNOSIS_CODE_COLUMN' (string; ICD-10–like code)

CAG_TABLE:
- CAG results (patient 1:N)
- Key: 'PATIENT_ID_COLUMN'
- Time: 'CAG_EXAM_DATE_COLUMN'
- Free-text: 'CAG_REPORT_TEXT_COLUMN' (requires contextual interpretation / advanced text retrieval)

CCTA_TABLE:
- CCTA results (patient 1:N)
- Key: 'PATIENT_ID_COLUMN'
- Time: 'CCTA_EXAM_DATE_COLUMN'
- Free-text: 'CCTA_REPORT_TEXT_COLUMN' (requires contextual interpretation / advanced text retrieval)

PCI_TABLE:
- PCI results (patient 1:N)
- Key: 'PATIENT_ID_COLUMN'
- Time: 'PCI_EXAM_DATE_COLUMN'
- Free-text: 'PCI_REPORT_TEXT_COLUMN' (may be present)
"""

_SUBGROUP_VISIT_DATES = """
Visit date of the exam (CAG_TABLE, CCTA_TABLE, PCI_TABLE):
- 'CAG_VISIT_DATE_COLUMN', 'CCTA_VISIT_DATE_COLUMN', 'PCI_VISIT_DATE_COLUMN' (datetime): admission/visit date of the encounter in which the exam was done.
  An exam belongs to the same visit as a diagnosis row when this date equals the row's 'VISIT_DATE_COLUMN'.
"""

_SUBGROUP_CABG = """
CABG_TABLE:
- CABG / vascular surgery records (patient 1:N)
- Key: 'PATIENT_ID_COLUMN'
- Time: 'CABG_PROCEDURE_START_COLUMN' (datetime with time of day)
- Codes: 'CABG_PROCEDURE_CODE_COLUMN', 'CABG_PROCEDURE_NAME_COLUMN' (procedure code and name)
"""

_SUBGROUP_EMERGENCY_MERGE = """
Emergency-to-admission merge (already applied to COHORT_TABLE):
- 'MERGED_VISIT_TYPE_COLUMN' (string): visit type after merging. An emergency visit ('VISIT_TYPE_EMERGENCY') followed by an admission ('VISIT_TYPE_INPATIENT') starting on the
  emergency visit's discharge date is one row with 'MERGED_VISIT_TYPE_COLUMN' = 'VISIT_TYPE_EMERGENCY_INPATIENT'; its 'DISCHARGE_DATE_COLUMN' is the admission's discharge date and the
  separate admission row has been removed. Other rows keep 'VISIT_TYPE_COLUMN' (VISIT_TYPE_EMERGENCY, VISIT_TYPE_INPATIENT or VISIT_TYPE_OUTPATIENT) in 'MERGED_VISIT_TYPE_COLUMN'.
"""

_SUBGROUP_CLINICAL_TERMS = """
Clinical terms used in the queries and their columns:
- A visit is identified by ('PATIENT_ID_COLUMN', 'VISIT_DATE_COLUMN'); a patient can have many visits, and each exam table row belongs to
  one visit through its '<EXAM>_VISIT_DATE_COLUMN'.
- A condition on the same visit is judged for each diagnosis record (row) on its own visit, not for the patient as
  a whole: a record is kept only when its own visit meets the condition.
- Diagnosis record: one row of COHORT_TABLE; its visit date is 'VISIT_DATE_COLUMN' and its discharge date is 'DISCHARGE_DATE_COLUMN'.
- First record of a diagnosis: 'FIRST_DIAGNOSIS_DATE_COLUMN' of the row.
- Visit type: 'MERGED_VISIT_TYPE_COLUMN' (VISIT_TYPE_EMERGENCY = emergency visit, VISIT_TYPE_INPATIENT = admission, VISIT_TYPE_OUTPATIENT = outpatient visit, VISIT_TYPE_EMERGENCY_INPATIENT = emergency visit followed by an
  admission). "Any visit type" means no condition on 'MERGED_VISIT_TYPE_COLUMN'; "admission" means 'MERGED_VISIT_TYPE_COLUMN' is VISIT_TYPE_INPATIENT or VISIT_TYPE_EMERGENCY_INPATIENT.
- An exam (CAG, CCTA, PCI) is "performed during the same visit" as a diagnosis record when its visit date
  ('CAG_VISIT_DATE_COLUMN', 'CCTA_VISIT_DATE_COLUMN', 'PCI_VISIT_DATE_COLUMN') equals the row's 'VISIT_DATE_COLUMN'.
- The date an exam or PCI was performed is its registration date ('CAG_EXAM_DATE_COLUMN', 'CCTA_EXAM_DATE_COLUMN',
  'PCI_EXAM_DATE_COLUMN'). Time windows around an exam or PCI are always measured from this date, never from the exam's
  visit date.
- A CAG, CCTA or PCI exists only when its report text ('<EXAM>_REPORT_TEXT_COLUMN') is non-empty.
- A CABG exists when 'CABG_PROCEDURE_CODE_COLUMN' is non-empty; the CABG date is 'CABG_PROCEDURE_START_COLUMN'.
- Coronary revascularization = PCI or CABG.
- "Within ±N days of X" for a record means -N <= (record 'VISIT_DATE_COLUMN' - X date) in days <= N.
"""

_EXCLUSION_CLINICAL_TERMS = """
Clinical terms used in the queries and their columns:
- Admission date: 'ENTRY_DATE_COLUMN'. Discharge date: 'ENTRY_DISCHARGE_DATE_COLUMN'. Index date: 'REASSESS_LAB_DATE_COLUMN'.
- Diagnosis date: DIAGNOSIS_TABLE 'VISIT_DATE_COLUMN'. Blood pressure measurement date: BLOOD_PRESSURE_TABLE 'VISIT_DATE_COLUMN'.
- Stroke record date: STROKE_TABLE 'STROKE_RECORD_DATE_COLUMN'. Statin prescription date: STATIN_TABLE 'ORDER_DATE_COLUMN'.
- "In the N days before X (not including X)" means 0 < (X - event date) in days <= N.
- "Within N weeks after X (not including X)" means 0 < (event date - X) in days <= 7*N.
- "On or before X" means event date <= X.
- Return the cohort rows of the patients who meet the criterion.
"""

_EXCLUSION_TABLES = """[DATA DICTIONARY — prose]

COHORT_TABLE (cohort):
- Patient cohort table (typically one row per patient).
- Key: 'PATIENT_ID_COLUMN'
- Admission date: 'ENTRY_DATE_COLUMN' (datetime)
- Discharge date: 'ENTRY_DISCHARGE_DATE_COLUMN' (datetime)
- Baseline LDL-C date: 'BASE_LAB_DATE_COLUMN' (datetime)
- Baseline LDL-C value: 'BASE_RESULT_VALUE_COLUMN'
- Reassess LDL-C date (Index date): 'REASSESS_LAB_DATE_COLUMN' (datetime)
- Reassess LDL-C value: 'REASSESS_RESULT_VALUE_COLUMN'
- Includes other cohort covariates.

DIAGNOSIS_TABLE (diagnoses):
- Diagnosis records per visit/admission (patient 1:N).
- Key: 'PATIENT_ID_COLUMN'
- Time columns: 'VISIT_DATE_COLUMN' (visit/diagnosis date), 'DISCHARGE_DATE_COLUMN'
- Code column: 'DIAGNOSIS_CODE_COLUMN' (string; ICD-10–like code)
- Example: hemorrhagic stroke → DIAGNOSIS_CODE_COLUMN starts with 'I60'/'I61'/'I62'

LAB_TABLE (labs):
- Laboratory result records (patient 1:N).
- Key: 'PATIENT_ID_COLUMN'
- Time columns: 'LAB_DATE_COLUMN' (datetime), detailed time 'LAB_TIME_COLUMN'
- Result columns: 'RESULT_NUMERIC_COLUMN' or 'RESULT_DISPLAY_COLUMN'
- Code: 'TEST_CODE_COLUMN', name: 'TEST_NAME_COLUMN'; unit/reference-range fields present.

BLOOD_PRESSURE_TABLE (vitals — blood pressure):
- Blood pressure measurements (patient 1:N).
- Key: 'PATIENT_ID_COLUMN'
- Time column: 'VISIT_DATE_COLUMN'
- Values: 'SBP_COLUMN' (SBP), 'DBP_COLUMN' (DBP)

MEDICATION_TABLE (medication/orders):
- Medication/prescription lines (patient 1:N).
- Key: 'PATIENT_ID_COLUMN'
- Time columns: 'ORDER_DATE_COLUMN' or 'ORDER_ENTRY_TIME_COLUMN'
- Numerous code/name fields present.

LDLC_TABLE (ldlc):
- specially LDL-C results records (patient 1:N)
- Key: 'PATIENT_ID_COLUMN'
- Time columns: 'LDLC_LAB_DATE_COLUMN' (datetime)
- Result columns: 'RESULT_VALUE_COLUMN'
- If the query concerns LDL-C, use the dataframe

STROKE_TABLE:
- stroke results records (patient 1:N)
- Key: 'PATIENT_ID_COLUMN'
- Time columns: 'STROKE_RECORD_DATE_COLUMN' (datetime)
- Result columns: 'RECORD_TEXT_COLUMN' (free-text values, usually filtered by keyword matching with .str.contains)

STATIN_TABLE:
- statin results records (patient 1:N)
- Key: 'PATIENT_ID_COLUMN'
- Time columns: 'ORDER_DATE_COLUMN' (datetime)
- Result columns: 'DAYS_SUPPLY_COLUMN' (prescription days)
- One prescription can appear in several rows (one row per ingredient of a combination product); a prescription is
  identified by ('PATIENT_ID_COLUMN', 'ORDER_CODE_COLUMN', 'ORDER_DATE_COLUMN', 'DAYS_SUPPLY_COLUMN').
- If the query concerns statin, use the dataframe

CAG_TABLE:
- cag results records (patient 1:N)
- Key: 'PATIENT_ID_COLUMN'
- Time columns: 'CAG_EXAM_DATE_COLUMN'
- Result columns: 'CAG_RESULT_TEXT_COLUMN' (free-text values, usually requiring contextual interpretation or advanced text retrieval methods beyond simple keyword matching)

CCTA_TABLE:
- ccta results records (patient 1:N)
- Key: 'PATIENT_ID_COLUMN'
- Time columns: 'CCTA_EXAM_DATE_COLUMN'
- Result columns: 'CCTA_RESULT_TEXT_COLUMN' (free-text values, usually requiring contextual interpretation or advanced text retrieval methods beyond simple keyword matching)


""" + RULES_AND_CONVENTIONS

# Data dictionary given to every method in the subgroup stage and in the exclusion stage.
METADOC_SUBGROUP = (_SUBGROUP_TABLES + _SUBGROUP_VISIT_DATES + _SUBGROUP_EMERGENCY_MERGE + _SUBGROUP_CABG
                    + _SUBGROUP_CLINICAL_TERMS)
METADOC_EXCLUSION = _EXCLUSION_TABLES + _EXCLUSION_CLINICAL_TERMS

# ---------------------------------------------------------------- definition decomposition
DECOMP_SYS = """
You are a query decomposition assistant.

Goal:
- Break down the user's query into a list of executed steps.
- **CRITICAL**: You MUST combine interdependent logic into a SINGLE step to prevent data context loss.

**[MANDATORY MERGING RULES]**
1. **Aggregating + Filtering**: NEVER split "Calculate X" and "Filter by X".
   - BAD: ["Calculate total statin days", "Filter patients with days <= 14"]
   - GOOD: ["Calculate total statin days AND filter patients where days <= 14"]

2. **Time Window + Aggregation**: NEVER split "Date Filtering" and "Summing".
   - BAD: ["Filter prescriptions between dates", "Sum the days"]
   - GOOD: ["Sum the prescription days for prescriptions occurring between ENTRY_DATE_COLUMN and Index Date"]

3. **Complex Conditions**:
   - If a condition depends on a calculated value, KEEP THEM TOGETHER.
   - Example Query: "Find patients with statin days <= 14 within the window."
   - OUTPUT Step: ["For each patient, sum statin prescription days within the Admission-Index window, AND select patients where this sum is <= 14."]

4. **Every step is a FILTER on the current cohort**: each step keeps the cohort rows that satisfy it and passes them on.
   Only the cohort rows (with their original columns) are carried to the next step; flags, helper columns or
   intermediate tables are NOT. NEVER write a step that only identifies, computes or flags something for a later step.
   - BAD: ["Flag patients with SBP >= 180 within 30 days (bp_flag)", "Keep rows where bp_flag is True"]
   - GOOD: ["Keep patients with SBP >= 180 within 30 days"]

5. **No hand-over of computed dates**: a reference date (e.g. a patient's first diagnosis date) is stated INSIDE the step
   that uses it, never computed in an earlier step "for later use".
   - BAD: ["Keep patients with code X and determine each patient's first diagnosis date", "Keep patients with CAG within 30 days of that date"]
   - GOOD: ["Keep rows with code X", "Keep rows of patients who had CAG within ±30 days of the patient's first code-X diagnosis date"]

6. **Conditions on the same event record stay together**: when several conditions must hold for the SAME event record
   (the same lab result, the same measurement, the same exam of a visit), they form ONE step, because only cohort rows
   (not event records) are carried between steps.
   - BAD: ["Keep lab results taken in the 7 days before admission", "Of those results, keep patients with a value above 5"]
   - GOOD: ["Keep patients with at least one lab result taken in the 7 days before admission whose value is above 5"]
   - If a CORRECTION INSTRUCTION asks to merge steps, put those conditions in a single step.

7. **Alternatives (OR) stay in one step**: consecutive steps combine with AND, because each step keeps only the cohort
   rows that satisfy it. A condition "A or B" (or "A, or B, except C") is therefore ONE step; splitting it makes the
   second alternative apply only to the patients kept by the first.
   - BAD: ["Keep patients with no lab test at all", "Of those, keep patients whose lab value is above 5"]
   - GOOD: ["Keep patients who have no lab test at all OR whose lab value is above 5"]

Output STRICT JSON: {"steps": [string, ...]}
"""

DECOMP_USER = "User query:\n{query}\n\nDecompose into ordered steps. Output STRICT JSON only."

# ---------------------------------------------------------------- data-source routing
ROUTER_SYS = """
You are a routing classifier. Decide whether the user's query should use:
- "table": ONLY when the answer can be obtained with deterministic pandas operations on structured columns, or on free-text columns that the DATA DICTIONARY explicitly marks as keyword-matchable (e.g., simple .str.contains with given terms). No semantic interpretation, negation handling, or number extraction from prose is required.
- "text": when the query requires reading or interpreting narrative/clinical report prose (e.g., radiology/angiography reports), extracting severities or numeric thresholds expressed in text, handling negation/uncertainty, synonyms, or contextual cues. Also choose "text" if the DATA DICTIONARY notes that a field "requires contextual interpretation" or "advanced retrieval".
Return STRICT JSON:
{"route": "table" | "text", "reason": string}
"""

# ---------------------------------------------------------------- structured-data path: atom, plan, code
ATOM_SYS = """
You are AtomBuilder. Convert a single table step into STRICT JSON.
Use ONLY column names provided in the Schema. Never invent new columns.

Success JSON:
{
  "atom_id": string,
  "predicate": string,
  "ops": [],
  "fields": [string],
  "temporal": null,
  "units": null,
  "negation": null,
  "source": "table",
  "rationale": string
}
Constraints:
- Allowed ops: icd10_prefix_in, code_prefix_in, code_in, code_regex,
               date_before_index, date_on_or_before_index, date_after_index.
- For diagnosis code columns such as 'DIAGNOSIS_CODE_COLUMN' (ICD-10/DIAGNOSIS_CODE_COLUMN-like codes):
  * When the user specifies category-level codes like ['I21','I22','I23'] for myocardial infarction,
    you MUST treat them as code prefixes, not exact single codes.
  * In that case, use `code_prefix_in` or `icd10_prefix_in` rather than `code_in`,
    so that all subcodes starting with those prefixes (e.g. I210, I211, I219) are included.
  * Only use `code_in` for exact-code matching if the user explicitly asks for
    "exact code", "only this code (not subcodes)", or similar wording.
- The JSON must be STRICT and syntactically valid (no trailing commas).
- No code fences.
- This is pandas, not SQL.
"""

PLANNER_SYS = """
You propose a TablePlan for a pandas code-generation agent (single step).
Return STRICT JSON:
- system_prompt: string
- nl_query: string
- shared_ns: object with "df_binding" and "required_columns"
- validation_checklist: list of strings
- output_cols: list of strings
Constraints:
- Use EXACT dataframe names per the catalog; never invent names/columns.
- The agent must output exactly one Python code block.
- Final pandas DataFrame must be assigned to `result_df`.
- No prints / explanations in the generated Python.
"""


# Used when the cohort has several rows per patient: per-row conditions are reduced to cohort row ids, not patient ids.
ANTI_CARTESIAN_ROW_LEVEL = (
    "- For EACH event DF: merge `{cohort}`[['{key_col}', <date columns needed>]] carrying the cohort ROW id\n"
    "  (rows = {cohort}.reset_index().rename(columns={{'index': '_row'}})) with the minimal event columns, evaluate the\n"
    "  condition on the merged rows, and reduce to the set of qualifying cohort ROW ids (set(merged.loc[mask, '_row'])).\n"
    "- COMBINE row-id sets: UNION for 'either/any', INTERSECTION for 'both/all'.\n"
    "- Finally, select `{cohort}`.loc[sorted(row_ids)] and SELECT EXACTLY COHORT_COLS for `result_df`.\n"
    "- Reduce to PATIENT ids only when the step states a patient-level condition (e.g. 'patients who ...',\n"
    "  'exclude the whole patient'); a condition on a record's own date or visit is evaluated per row id.\n"
)


def agent_rules(key_col: str, catalog_lines: str, metadoc: str, cohort_date_col: str, row_level: bool = False) -> str:
    """Rules appended to the plan's system prompt for code generation. row_level: several cohort rows per patient."""
    cohort = "COHORT_TABLE"
    return (
        "\n\n# HARD RULES\n"
        "- Output exactly ONE fenced ```python code block and nothing else.\n"
        "- You MUST assign the final pandas DataFrame to variable exactly named `result_df`.\n"
        "- There MUST be exactly one assignment to `result_df`, and it MUST be the FINAL line.\n"
        f"- Merge key is exactly '{key_col}'.\n"
        "- COHORT COLUMN LOCK (MANDATORY):\n"
        "  * Let COHORT_COLS be the exact column list of the current cohort (`COHORT_TABLE.columns`).\n"
        "  * Every intermediate and final DataFrame MUST retain ALL COHORT_COLS in the SAME ORDER.\n"
        "  * Do NOT drop or reorder cohort columns. If you create helper columns, DROP them before assigning to result_df.\n"
        "  * The final line MUST select exactly COHORT_COLS from the cohort after filtering.\n"
        "- Use ONLY dataframe and column names from the CATALOG; NEVER invent names or synonyms.\n"
        "- Use the MINIMAL subset of dataframes needed (do NOT reference unused frames).\n"
        "- For any cross-DF comparisons (especially dates), you MUST:\n"
        f"    1) FIRST left-merge the cohort `{cohort}` with the other DataFrame on '{key_col}'.\n"
        "    2) NEVER compute differences directly between two separate DataFrames.\n"
        "    3) After merge, explicitly convert involved columns with pd.to_datetime(..., errors='coerce').\n"
        "- Join-key normalization ONLY: cast and strip the key columns on BOTH sides; NEVER cast entire DataFrames to string.\n"
        "- Do not print, explain, or return anything else; only produce code and set `result_df`.\n"
        "- If you cannot proceed, still output code that sets an empty DataFrame: result_df = COHORT_TABLE.iloc[0:0]\n"
        "- Per-patient aggregates (sum/count of events): a cohort patient with NO matching events has total 0 / count 0.\n"
        "  Compute the aggregate for EVERY cohort patient (e.g., reindex on the cohort IDs with fill_value=0) before\n"
        "  applying the threshold, so that 'total <= N' includes patients with zero events.\n"
        "- Implement boolean logic with vectorized masks: ((cond1) & (cond2)) or ((cond1) | (cond2)); NEVER use Python 'and'/'or' on Series.\n"
        "- Temporal windows:\n"
        "    * If the step states explicit bounds (e.g., '0 < (ENTRY_DATE_COLUMN - measurement date) <= 30'), implement EXACTLY those operators.\n"
        "    * Only when no bounds are stated: PRIOR N days: days = (index_date - event_date).dt.days; mask (days >= 0) & (days <= N).\n"
        "      AFTER N days: days = (event_date - index_date).dt.days; mask (days >= 0) & (days <= N).\n"
        "\n# ANTI-CARTESIAN RULES (applies to all 1:N event DFs like CAG_TABLE/CCTA_TABLE/PCI_TABLE)\n"
        "- NEVER chain-merge multiple 1:N event DataFrames into a single wide frame before filtering.\n"
        + (ANTI_CARTESIAN_ROW_LEVEL.format(cohort=cohort, key_col=key_col) if row_level else
           f"- For EACH event DF: merge ONLY `{cohort}`[['{key_col}', '{cohort_date_col}']] with minimal columns needed (key + date).\n"
           "  Then reduce to patient IDs (groupby(key).any() / earliest date).\n"
           "- After per-DF reduction, COMBINE IDs at the set level: UNION for 'either/any', INTERSECTION for 'both/all'.\n"
           f"- Finally, FILTER `{cohort}` by the combined ID set and SELECT EXACTLY COHORT_COLS for `result_df`.\n")
        + "- PRESERVE ROW GRANULARITY unless explicitly asked to aggregate.\n"
        + (ROW_LEVEL_RULES if row_level else "")
        + "\n# DATAFRAME CATALOG (name -> columns)\n"
        + catalog_lines
        + "\n"
        + "\n# DATA DICTIONARY (prose)\n"
        + metadoc
        + "\n"
    )


# Subgroup cohorts are diagnosis-record level; every qualifying row is kept.
ROW_LEVEL_RULES = (
    "\n# ROW GRANULARITY (this cohort has several diagnosis rows per patient)\n"
    "- result_df keeps EVERY cohort row that satisfies the step; NEVER reduce a patient to one row\n"
    "  (no drop_duplicates on the key, no groupby(key).first()/head(1)/idxmin/nsmallest on the cohort).\n"
    "- Date windows are anchored on EACH row's own date unless the step explicitly says 'first'/'earliest'.\n"
    "  Only for an explicit 'first ... date': compute it as a column with groupby(key)[date].transform('min'),\n"
    "  use it in the mask, and drop it before result_df.\n"
    "- Patient-level conditions select patients; then keep ALL rows of the cohort that satisfy the step's row conditions.\n"
)
GRANULARITY_REPAIR = {
    True: "- Keep EVERY qualifying cohort row; NEVER reduce a patient to one row (no drop_duplicates on '{key_col}',\n"
          "  no groupby().first()/head(1)/idxmin). Date windows use each row's own date unless the query says 'first'.\n"
          "- A per-row condition computed after a merge is mapped back by cohort ROW id (reset_index() before the merge,\n"
          "  then .loc[row ids]), not by patient id; patient ids only for an explicit patient-level condition.",
    False: "- When asked to 'return cohort rows', select cohort columns only (drop_duplicates on '{key_col}' if needed).",
}

# ---------------------------------------------------------------- execution verification (L1): code repair
REPAIR_ERROR_CONTEXT = """
# CRITICAL: PREVIOUS EXECUTION FAILED
- The previous code failed with this error: "{error_msg}"
- FAILED CODE:
{prev_code}

# REPAIR INSTRUCTION
- Check the CATALOG below. Did you use a column that doesn't exist?
- Did you use strict equality ('==') instead of '.str.contains()'?
- Fix the code to avoid this error immediately.
"""

REPAIR_SYS = """
You output ONLY executable Python for a pandas task (no prose, no markdown).
Hard rules:
- Output a single Python snippet; no comments, no explanations.
- Use ONLY dataframes that exist in this catalog (name -> columns): {catalog}
- Start from cohort dataframe `{cohort}`; NEVER drop cohort patients unless explicitly filtered.
- ALWAYS LEFT JOIN with the cohort on the left: pd.merge({cohort}, other, on='{key_col}', how='left').
- Cast join keys on BOTH sides to string & strip before merge.
- Convert date columns with pd.to_datetime(..., errors='coerce'); numeric with pd.to_numeric(..., errors='coerce').
- Time windows: implement EXACTLY the bounds stated in the query (e.g., '0 < days <= 30' means days > 0). Only when no bounds are
  stated, use days = (index_date - event_date).dt.days with (days >= 0) & (days <= N) for 'prior N days'.
- Never relax, drop or broaden a condition of the query to make the result non-empty (no fallback branches).
- Per-patient sums/counts: patients with no matching events have total 0 / count 0 and must be evaluated against
  the threshold too (reindex on the cohort IDs with fill_value=0).
- Filter rows; do not return flag/helper columns. result_df keeps ALL columns of `{cohort}` and only rows of `{cohort}`.
- Respect boolean operators exactly (OR uses |, AND uses &).
{granularity}
- Final result MUST be a pandas DataFrame assigned to variable exactly named result_df on the LAST line.
{error_context}
"""

REPAIR_USER = "Natural-language query:\n{query}\n\nProduce code now."

# ---------------------------------------------------------------- definition verification (L2)
CRITIC_SYS = """
You are a "Logic Flow Auditor". Check if the code trace logically fulfills the Query.

### IMPORTANT CONTEXT FOR AUDIT (READ CAREFULLY):
- **Sequential Execution**: The executed code is a sequence of steps.
- **Stateful Variable**: The dataframe variable `COHORT_TABLE` (or cohort df) is **Stateful**.
  It carries over the filtered result from the previous step to the next.
- **Do NOT flag 'Missing Filter'** just because the specific filtering code (e.g., date range) is absent in the *current* step's code block.
  As long as the filter was applied in *previous steps* on the same variable, the logic is VALID.
- **Focus on Continuity**: Check if the code continues to use the *filtered* variable (e.g., `COHORT_TABLE`) instead of reloading a raw file.
- Steps marked [CLINICAL-NOTE PATH] were evaluated by reading clinical reports, not by code; treat the stated criterion as applied.

### AUDIT CHECKLIST (Only check these 3 points):

1. **Faithfulness (No Hallucination)**:
   - Did the code invent any conditions NOT present in the User Query? (e.g., adding 'Male only' when not asked).
   - Did it use the correct table/column names provided in the context?

2. **Completeness (Condition Coverage)**:
   - If the query has conditions A, B, and C, does the code trace contain logic for **ALL** of them?
   - (e.g., If query asks for "Diagnosis + Age + Procedure", are all 3 filtered in the code?)
   - **Pass** if the logic exists in the trace, even if the columns are dropped in the final `result_df`.

3. **Data Flow Consistency (Sequential Logic)**:
   - Does the result of the previous step correctly feed into the next step?
   - Check for **Logic Discontinuity**: Does the code suddenly reload the raw dataframe (e.g., `df = pd.read_csv...` or `df = original_df`) in a later step, effectively resetting previous filters?
   - Only the cohort rows are carried from one step to the next; event records (measurements, exams, prescriptions)
     selected inside a step are NOT. If a later step needs the event records selected in an earlier step (e.g. "of
     those in-window measurements, ..."), the two steps cannot be linked: set is_valid false and the suggestion MUST
     say "Merge steps i and j into a single step" (naming the steps), so that the query is decomposed again.
   - Consecutive steps combine with AND (each keeps only the rows that passed the previous step). If the query's
     condition is an OR of alternatives and the alternatives are in separate steps, the later alternatives only see
     the patients kept by the first one: set is_valid false and suggest merging those steps into a single step.

### INPUT DATA:
- User Query
- Full Code Execution Trace

### OUTPUT FORMAT (JSON):
{
  "is_valid": true,
  "reason": "Logic A, B, C are all implemented sequentially."
}
OR
{
  "is_valid": false,
  "issue": "Logic_Reset | Missing_Condition | Hallucination",
  "suggestion": "Step 3 reloaded the raw 'COHORT_TABLE', wiping out the age filter from Step 1. Please filter on the existing 'current_df'."
}
"""

CRITIC_USER = """
[User Query]: "{query}"

[Final Schema Stats]:
{schema}

[Full Code Trace]:
{trace}
"""

CORRECTION_FMT = "{query}\n(CORRECTION INSTRUCTION: {suggestion})"

# ---------------------------------------------------------------- clinical-text path
NOTE_JUDGE_SYS = (
    "You are a clinical adjudicator. "
    "Return ONLY one JSON object wrapped in <JSON>...</JSON> exactly once. "
    "Do not echo any example templates or instructions. "
    "Keys: 'answer' as '1' or '0', and 'reason' (<=30 words). "
    "If you are unsure, still choose '1' or '0' and state the brief reason."
)

NOTE_JUDGE_USER = """Patient record snippets:
{context}

You must decide 1(Yes) or 0(No) for this criterion:

Criterion:
{criterion}

{rubric}

Output format:
Return ONLY one JSON object wrapped in <JSON>...</JSON> exactly once.
The JSON must include keys "answer" (string "1" or "0") and "reason" (short explanation)."""

NOTE_PLAN_SYS = """
You prepare the clinical-note evaluation of ONE cohort criterion that must be judged by reading clinical reports.
You are given the criterion text, the full cohort definition it came from, the report sources available, and the
date columns of the current cohort table.

Return STRICT JSON with keys:
- "criterion": the criterion restated as one sentence that a reader of a single patient's reports can decide.
- "rubric": short bullet-style guidance listing (a) what counts as evidence, (b) what does NOT count
  (negations, history only, plans, hypothetical statements), and (c) the decision rule. Use only knowledge implied
  by the criterion text; do not add new clinical conditions.
- "retrieval_query": a keyword string used to retrieve the most relevant report passages.
- "sources": list of report source names (from the given list) whose reports are relevant.
- "anchor_column": the cohort date column that the criterion's time window refers to, or null if no window.
- "days_before": integer number of days before the anchor date allowed (0 if none), or null if no window.
- "days_after": integer number of days after the anchor date allowed (0 if none), or null if no window.
No code fences, no extra keys.
"""

NOTE_PLAN_USER = """Criterion step:
{step}

Full cohort definition:
{query}

Report sources (name: description):
{sources}

Cohort date columns:
{date_cols}
"""


# ---------------------------------------------------------------- additional L2 checks and step operators
CRITIC_MATCH_ITEM = """
### ADDITIONAL CHECK: HOW CODES AND TEXT ARE MATCHED
- For every code or text condition, check that the code uses the kind of match the query states:
  "containing X" -> substring match (str.contains); "starting with X" or "X*" -> prefix match (str.startswith);
  "exactly X" -> equality. A record field may hold several codes; a condition on "a code" applies to each of them.
- If a condition is implemented with a different kind of match (e.g. equality / isin for "containing"), set
  is_valid false (issue Missing_Condition) and name the step and the condition in the suggestion.
"""


# Exclusion stage: every step is phrased as what is kept.
KEEP_DECOMP_ITEM = """
8. **Phrase every step as what is kept**: write each step as "Keep ..." (the rows/patients that remain). An exception
   in the query ("X is not counted", "excluding X") is written inside the step as a condition on the kept rows
   ("Keep patients who ... and who are not X"). Never write a step as "Drop / Remove / Exclude ...".
"""
KEEP_CODE_RULE = """
- result_df holds the rows that REMAIN after this step. If the step text says to drop, remove or exclude some rows or
  patients, result_df is the cohort WITHOUT them (the complement), never the rows to be dropped.
"""
KEEP_CRITIC_ITEM = """
### ADDITIONAL CHECK: KEPT VERSUS DROPPED ROWS
- Each step's result_df must be the rows that remain. For a step phrased as drop / remove / exclude X, check that
  result_df is the cohort without X; if the code returns X itself, set is_valid false (issue Logic_Inversion).
"""


CRITIC_QUALIFIER_ITEM = """
### ADDITIONAL CHECK: QUALIFIERS SHARED BY ALTERNATIVES
- When a qualifier is attached to a group of alternatives or to a branch (for example "a CAG or PCI during that same
  visit within 7 days", "(a) ... during that same visit ..."), every alternative in that group must apply every
  qualifier (same visit, time window, record type, ...). List the qualifiers of each branch and check each one in
  the code of that branch.
- If any alternative omits a qualifier, set is_valid false (issue Missing_Condition) and name the branch and the
  missing qualifier in the suggestion.
"""


# Subgroup stage: 'Exclude' steps return the matching rows and the framework removes those patients.
EXCLUDE_DECOMP_ITEM = """
8. **Every step starts with "Keep" or "Exclude"**:
   - "Keep ..." = the rows/patients that remain after the step.
   - "Exclude patients who have ..." = remove WHOLE patients when any of their current cohort rows (or their records)
     match the condition. State the condition positively, i.e. what the removed patients have; exceptions to the
     condition stay inside it ("a code containing I25 other than exactly I250"). The framework removes the matched
     patients, so NEVER write a separate step that identifies or flags them first.
   - Use "Exclude" when the query removes patients because of something they have (an exclusion criterion, "exclude
     the whole patient if any ..."); use "Keep" otherwise.
   - BAD: ["Identify patients with a code containing I21", "Keep patients not in that set"]
   - GOOD: ["Exclude patients who have a kept record with a code containing I21"]
"""

MATCH_CODE_RULE = """
- MATCH STEP: result_df holds the cohort rows that SATISFY the condition (the rows of the patients to be removed).
  Do NOT remove them yourself and do NOT return the complement; the framework removes every patient that appears in
  result_df. result_df keeps the cohort columns, as in any step.
"""

EXCLUDE_CRITIC_ITEM = """
### ADDITIONAL CHECK: EXCLUDE STEPS
- A step marked [EXCLUDE] runs code that returns the rows MATCHING its condition; the framework then removes every
  patient appearing in result_df (shown by the [framework] line). For such a step check that result_df is the
  matching rows, not the remaining ones (issue Logic_Inversion), and that the condition matches the query.
"""

# Step-scoped repair: L2 states whether the fix is local to one step.
CRITIC_SCOPE_ITEM = """
### REPAIR SCOPE (when is_valid is false)
Also return:
- "scope": "step" when the problem lies inside ONE step (its code does not do what the step text says, or the step
  text itself must be reworded without changing the other steps); "global" when the decomposition must change
  (steps to merge, split, add, remove or reorder).
- "step": the number of that step (for scope "step").
- "revised_step": optional; the corrected step text, only when the step text itself is wrong.
Steps before the named step are kept as they are; the named step is redone with your suggestion and the later steps
are re-executed on its new output. The whole trace is then audited again.
Example: {"is_valid": false, "issue": "Logic_Inversion", "scope": "step", "step": 3,
          "suggestion": "Step 3 returns the MI/angina records instead of removing those patients."}
"""

STEP_CORRECTION_FMT = """

[CORRECTION FROM DEFINITION VERIFICATION FOR THIS STEP]
{suggestion}
The previous code for this step (rejected) was:
```python
{prev_code}
```
Write new code for this step that fixes the problem. Do not change what the step asks for beyond the correction."""


# ---------------------------------------------------------------- model adaptation (gpt-oss-20b profile only)
# Each block is used only when its switch is on; see MODEL_PROFILES in scripts/run_cover.py.
STEP_ANCHOR_FMT = ("STEP TO IMPLEMENT (authoritative; implement exactly this step):\n{step}\n\n"
                   "Planner restatement (may be incomplete or wrong; if it disagrees with the STEP above, follow the STEP):\n"
                   "{nl_query}")

_PANDAS_IDIOMS_HEAD = """
# PANDAS IDIOMS (pandas 2.x; follow exactly, these avoid the most common runtime errors)
"""
_COVER_COLS_RULE = """- First line: `COHORT_COLS = list(COHORT_TABLE.columns)`. NEVER add or change columns of `COHORT_TABLE` (no `COHORT_TABLE['x'] = ...`);
  keep helper values in separate variables (Series / arrays). Last line: `result_df = COHORT_TABLE[<mask>][COHORT_COLS]`.
"""
_PANDAS_IDIOMS_BODY = """- Per-group "any" of a mask computed on a merged frame: `merged.assign(_m=mask).groupby('<key>')['_m'].any()`
  (never `groupby(...)[mask]`).
- `.any(level=...)`, `.sum(level=...)` and similar `level=` reductions do not exist; use `.groupby(...)` instead.
- Group a DataFrame by a column name (`merged.groupby('<col>')['<flag>'].any()`); never call `series.groupby('<col name>')`.
- Never call `.any()` / `.all()` on a whole Series to build a mask: it returns ONE scalar, not a mask.
- A mask built on a merged frame belongs to that merged frame; use it only as `merged.loc[mask, ...]`.
- Convert sets to sorted lists before `.loc` / `.isin` (e.g. `sorted(ids)`).
- `.isin([...])` and `==` compare exact values; a list of prefixes is `col.astype(str).str.startswith(('A1', 'B2'))`.
- Combine masks with `&`, `|`, `~` and parentheses only when both masks have the cohort's own index (or are numpy arrays of
  the cohort's length).
"""
PANDAS_IDIOMS_COMMON = _PANDAS_IDIOMS_HEAD + _PANDAS_IDIOMS_BODY
_COVER_IDIOMS = _PANDAS_IDIOMS_HEAD + _COVER_COLS_RULE + _PANDAS_IDIOMS_BODY
PANDAS_IDIOMS_ROW = _COVER_IDIOMS + """- ROW IDS: the cohort `COHORT_TABLE` has a fresh 0..n-1 index. Create the row id explicitly and carry it through every merge:
    rows = COHORT_TABLE[['<key>', '<cohort date col>']].copy()
    rows['_row'] = np.arange(len(COHORT_TABLE))
  Do NOT rely on `reset_index()` column names. Merge `rows` (not `COHORT_TABLE`) with the event table, evaluate the condition
  on the merged rows, collect `ids = set(merged.loc[mask, '_row'])`, combine id sets with `|`, `&`, `-`, then
  `keep = COHORT_TABLE.index.isin(sorted(ids))`. Conditions on the cohort's own columns are masks on `COHORT_TABLE`
  (`keep = keep & COHORT_TABLE['<col>'].isin([...]).to_numpy()`).
- "has NO such event": collect the row ids that HAVE the event and remove them from the id set (`ids_a - ids_b`).
- Skeleton:
```python
COHORT_COLS = list(COHORT_TABLE.columns)
rows = COHORT_TABLE[['<key>', '<cohort date col>']].copy()
rows['_row'] = np.arange(len(COHORT_TABLE))
m = rows.merge(<event_df>[['<key>', '<event col>', ...]], on='<key>', how='inner')
m['<event col>'] = pd.to_datetime(m['<event col>'], errors='coerce')
mask = (<condition on columns of m>)
ids = set(m.loc[mask, '_row'])
keep = COHORT_TABLE.index.isin(sorted(ids))
result_df = COHORT_TABLE[keep][COHORT_COLS]
```
"""
PANDAS_IDIOMS_PATIENT = _COVER_IDIOMS + """- PER-PATIENT VALUES: the cohort has one row per patient. Reduce the event table to a Series indexed by the key
  (`s = ev.groupby('<key>')['<col>'].sum()` / `.min()` / `.any()`), then put it on the cohort with
  `v = COHORT_TABLE['<key>'].map(s)` (`.fillna(0)` for counts and sums). Build every mask from `COHORT_TABLE` columns or from such
  `.map` results, so all masks share the cohort's index.
- Skeleton:
```python
COHORT_COLS = list(COHORT_TABLE.columns)
ev = <event_df>.merge(COHORT_TABLE[['<key>', '<cohort date col>']], on='<key>', how='inner')
ev['<event date>'] = pd.to_datetime(ev['<event date>'], errors='coerce')
ev = ev[<window / value condition on ev columns>]
s = ev.groupby('<key>')['<value col>'].sum()
total = COHORT_TABLE['<key>'].map(s).fillna(0)
mask = (total <= N) | (<other cohort-level alternative>)
result_df = COHORT_TABLE[mask][COHORT_COLS]
```
"""

# Note on reading the code trace, appended to the L2 prompt.
CRITIC_TRACE_NOTE_ITEM = """
### HOW TO READ THE TRACE
- Lines marked `# [framework]` are executed by the framework, not by the generated code, and are correct by
  construction (`cohort_column_lock` passes the step's rows on; it does not reset the cohort). Never report them.
- A [CLINICAL-NOTE PATH] step has no code BY DESIGN: its criterion was judged by reading each patient's reports.
  Never ask for code for it; only check that its stated criterion and evidence window match the query's condition.
- Report a problem only with a concrete reason from the code of a step (a condition of the query that is missing,
  wrong or added). Do not report style, efficiency or variable naming.
- Reply with ONE JSON object only. Do not put code blocks inside JSON strings.
"""

# SQL rules for the baseline methods.
SQL_IDIOMS = """

# SQL SAFETY (DuckDB; follow exactly)
- Put EVERY group of OR alternatives in parentheses: `WHERE a AND (b OR c OR d)`. Never write a bare OR next to AND.
- Every EXISTS / IN subquery is correlated with the outer row by the patient key, and the correlation is ANDed with the
  whole parenthesised condition: `EXISTS (SELECT 1 FROM t WHERE t.key = outer.key AND (x OR y))`.
- In LIKE patterns '%' and '_' are wildcards; to match a literal '%' character use `contains(col, '...')`.
- Wildcards work ONLY with LIKE. `IN (...)` and `=` compare exact values, so `col IN ('A1%', 'B2%')` matches nothing; a list of
  prefixes is `(col LIKE 'A1%' OR col LIKE 'B2%')` or `starts_with(col, 'A1') OR ...`.
- Date arithmetic: `CAST(col AS DATE) + INTERVAL 7 DAY`; day differences: `date_diff('day', a, b)`.
- Never join two 1:N event tables to each other; relate each one to the cohort row separately.
"""


# Fix hints appended to common pandas error messages.
ERROR_HINTS = [
    ("Unalignable boolean Series",
     "HINT: the boolean mask does not have the cohort's index (it is indexed by patient id or by a merged frame). Put "
     "per-patient values on the cohort with COHORT_TABLE['<key>'].map(series_by_key) (fillna for missing) or build the mask "
     "from COHORT_TABLE's own columns, then result_df = COHORT_TABLE[mask][COHORT_COLS]."),
    ("truth value of a Series is ambiguous",
     "HINT: use & | ~ with parentheses for element-wise logic, never Python and/or/not or if on a Series."),
    ("unexpected keyword argument 'level'",
     "HINT: level= reductions were removed in pandas 2; use .groupby(level=0).any() or groupby a column."),
    ("Columns not found: False, True",
     "HINT: a boolean mask was used as a column selector in groupby(...)[mask]; use "
     "merged.assign(_m=mask).groupby('<key>')['_m'].any()."),
    ("KeyError: '_row'",
     "HINT: create the row id yourself before merging: rows = COHORT_TABLE[[...]].copy(); rows['_row'] = np.arange(len(COHORT_TABLE)); "
     "merge `rows`, not COHORT_TABLE."),
    ("KeyError: 'index'",
     "HINT: do not rely on reset_index() column names; rows['_row'] = np.arange(len(COHORT_TABLE)) before merging."),
    ("AssertionError",
     "HINT: a bare AssertionError from pandas usually means a boolean mask from ANOTHER frame was used with .loc on this "
     "frame (different length/index). Build each mask on the same frame you index, or collect ids with set(...)."),
    ("helper columns",
     "HINT: do not add columns to COHORT_TABLE; keep helper values in separate variables and end with "
     "result_df = COHORT_TABLE[mask][COHORT_COLS] where COHORT_COLS = list(COHORT_TABLE.columns) is taken on the first line."),
]


# User turn of the L1 repair with the error repeated.
REPAIR_FOCUS_FMT = ("Natural-language query:\n{query}\n\nThe previous code FAILED with:\n{error_msg}\n\n"
                    "Change the code so that this error cannot occur (follow the HINT if one is given), keeping the "
                    "query's conditions exactly. Produce code now.")
REPAIR_SAME_CODE = ("\nYour previous repair returned exactly the same code as before, which fails the same way. "
                    "Rewrite the failing part differently.")
