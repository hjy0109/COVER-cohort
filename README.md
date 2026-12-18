# COVER

COVER builds a study cohort from electronic health records (EHR) given eligibility criteria written in natural language.
An LLM decomposes each criterion into steps and routes every step to structured data or clinical text. Results are then
checked twice: execution verification (L1) repairs code that fails, and definition verification (L2) compares the
executed logic with the original criterion.

This repository contains the code and prompts of COVER and of the four baseline methods it was compared with: LLM2SQL,
Self-Debugging, DIN-SQL and EHRAgent.

**No patient data are included.** Institution-specific table names, column names, coded values, and cohort labels have
been replaced with generic placeholders (`PATIENT_ID_COLUMN`, `DIAGNOSIS_TABLE`, `SUBGROUP_1`, ...). Clinical definitions
and publicly available diagnostic codes have been retained.

## Contents

```
COVER/
├── README.md
├── requirements.txt
├── run_cover.py        run COVER, a baseline or an ablation end to end
├── cover/              COVER: pipeline, decomposition, routing, code generation, L1 and L2, clinical-text path, data
├── baselines/          LLM2SQL, Self-Debugging, DIN-SQL, EHRAgent
├── prompts/            all prompt templates, data dictionaries and cohort definitions used in the study
├── docs/               every prompt as sent to the LLM, with its variable slots (COVER and baselines)
├── configs/            settings, model profiles and the gpt-oss-20b server script
├── evaluation/         patient-level agreement with a reference cohort, mean and SD over runs
├── examples/           generator of a fully synthetic input dataset
└── tests/              offline tests without a model
```

| Path | Content |
|---|---|
| `cover/pipeline.py` | Subgroup stage, exclusion stage, final cohort |
| `cover/agent.py` | Decomposition, routing, code generation, L1 and L2 verification |
| `cover/notes.py` | Clinical-text path: evidence window, chunking, embedding, retrieval, judging |
| `cover/executor.py` | Execution of generated code and the index-alignment check |
| `cover/data.py` | Data loading, emergency-to-admission merge, entry visit, LDL-C windows |
| `cover/llm.py`, `cover/runlog.py` | LLM client with call log and resume, event log |
| `prompts/cover_prompts.py` | COVER prompts, data dictionaries and model-adaptation text |
| `prompts/baseline_prompts.py` | Prompts of the four baselines |
| `prompts/cohort_definitions.py` | Natural-language cohort definitions given to every method |
| `docs/PROMPTS_COVER.md` | COVER prompts by component (decomposition, routing, code generation, clinical text, L1, L2), system and user parts, model-specific additions |
| `docs/PROMPTS_BASELINES.md` | Prompts of LLM2SQL, Self-Debugging, DIN-SQL and EHRAgent |
| `configs/default.yaml` | Settings used in the study, with placeholder paths, endpoints and codes |
| `configs/model_profiles.yaml` | Model-adaptation switches used for gpt-oss-20b |
| `evaluation/metrics.py` | Precision, recall and F1 per subgroup, exclusion criterion and final cohort |
| `evaluation/aggregate_runs.py` | Mean and SD over repeated runs |

## Installation

Python 3.12 was used.

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python -m pytest tests          # runs offline on synthetic data
```

## Usage

1. Prepare the input tables (see Input data below), or write synthetic ones:
   `python examples/make_synthetic_data.py --out data`
2. Start an OpenAI-compatible LLM endpoint and set its address:

   ```bash
   export COVER_LLM_BASE_URL=http://localhost:8000/v1
   export COVER_LLM_API_KEY=...        # if the endpoint needs one
   ```
3. Run:

   ```bash
   # GLM-5.3-Flash
   python run_cover.py --run-id glm_r1 --backend glm
   # gpt-oss-20b (configs/serve_gptoss_vllm.sh)
   python run_cover.py --run-id gptoss_r1 --backend gptoss --model-profile gptoss20b
   # baseline: llm2sql, selfdebug, dinsql, ehragent
   python run_cover.py --run-id glm_dinsql_r1 --backend glm --method dinsql
   # ablation: no_decomposition, no_routing, no_verification, no_execution_verification, no_definition_verification
   python run_cover.py --run-id glm_noL2_r1 --backend glm --ablation no_definition_verification
   # mean and SD over runs
   python evaluation/aggregate_runs.py runs/glm_r1 runs/glm_r2 runs/glm_r3
   ```

LLM output varied between runs even at temperature 0, so each configuration was run several times. GLM-5.3-Flash used the
default reasoning effort of its server. gpt-oss-20b used medium reasoning effort and the `gptoss20b` profile, which was
applied to COVER and to all baselines.

## Input data

COVER reads one CSV file per table. File names are set under `data:` in `configs/default.yaml`. Map your own data to the
placeholder names below, or change the names consistently in `cover/data.py` and in the data dictionaries of
`prompts/cover_prompts.py`. Additional columns are allowed; they appear in the table catalog sent to the LLM, so remove
anything the LLM should not see.

| File (config key) | Columns | Notes |
|---|---|---|
| `diagnosis_records` | `PATIENT_ID_COLUMN`, `FIRST_DIAGNOSIS_DATE_COLUMN`, `VISIT_DATE_COLUMN`, `DISCHARGE_DATE_COLUMN`, `VISIT_TYPE_COLUMN`, `DIAGNOSIS_CODE_COLUMN` | One row per diagnosis and visit. `DIAGNOSIS_CODE_COLUMN`: ICD-10 without the dot (`I214`). Keep all codes of a patient. |
| `diagnosis_records_full` | same columns | Diagnosis table used by the exclusion stage. May be the same file. |
| `reports.cag`, `reports.ccta`, `reports.pci` | `PATIENT_ID_COLUMN`, `VISIT_DATE_COLUMN`, `EXAM_DATE_COLUMN`, `REPORT_TEXT_COLUMN` | `VISIT_DATE_COLUMN` is the visit in which the exam was done, `EXAM_DATE_COLUMN` the date of the exam. |
| `cabg` | `PATIENT_ID_COLUMN`, `PROCEDURE_START_COLUMN`, `PROCEDURE_CODE_COLUMN`, `PROCEDURE_NAME_COLUMN` | |
| `lab` | `PATIENT_ID_COLUMN`, `LAB_DATE_COLUMN`, `LAB_TIME_COLUMN`, `TEST_CODE_COLUMN`, `TEST_NAME_COLUMN`, `RESULT_NUMERIC_COLUMN`, `RESULT_DISPLAY_COLUMN`, `UNIT_COLUMN` | `LAB_DATE_COLUMN` as integer `YYYYMMDD`. Measured LDL-C: `TEST_CODE_COLUMN` equal to `data.ldlc_test_code` and unit `mg/dL`. Total cholesterol, HDL-cholesterol and triglyceride: `TEST_NAME_COLUMN` containing the names in `data.test_names`. |
| `medication` | `PATIENT_ID_COLUMN`, `ORDER_DATE_COLUMN`, `ORDER_ENTRY_TIME_COLUMN`, `ORDER_CODE_COLUMN`, `DAYS_SUPPLY_COLUMN` | |
| `statin` | same columns as `medication` | Statin prescriptions only, one row per ingredient. |
| `blood_pressure` | `PATIENT_ID_COLUMN`, `VISIT_DATE_COLUMN`, `SBP_COLUMN`, `DBP_COLUMN` | `VISIT_DATE_COLUMN` as integer `YYYYMMDD`. |
| `stroke` | `PATIENT_ID_COLUMN`, `STROKE_RECORD_DATE_COLUMN`, `RECORD_TEXT_COLUMN` | |
| `evaluation.reference` | `PATIENT_ID_COLUMN`, `SUBGROUP_1`, `SUBGROUP_2`, `COMBINED_SUBGROUP_1`, `SUBGROUP_3`, `SUBGROUP_4`, `INCLUSION_1`, `INCLUSION_2`, `EXCLUSION_1` ... `EXCLUSION_6` | Reference labels, 0/1. Only needed for evaluation. |

Values of `VISIT_TYPE_COLUMN`: `VISIT_TYPE_EMERGENCY`, `VISIT_TYPE_INPATIENT`, `VISIT_TYPE_OUTPATIENT`. COVER adds
`MERGED_VISIT_TYPE_COLUMN`, in which an emergency visit followed by an admission becomes
`VISIT_TYPE_EMERGENCY_INPATIENT`. When two records of a patient share the visit and discharge dates, the entry visit is
the first of them in the alphabetical order of these values, so keep that order if you replace them with your own codes.

Dates are `YYYY-MM-DD` unless stated otherwise. All files are UTF-8.

Dataframes seen by the LLM:

| Stage | Dataframes |
|---|---|
| Subgroup | `COHORT_TABLE` (diagnosis records), `CAG_TABLE`, `CCTA_TABLE`, `PCI_TABLE`, `CABG_TABLE` |
| Exclusion | `COHORT_TABLE` (one row per patient), `DIAGNOSIS_TABLE`, `LAB_TABLE`, `BLOOD_PRESSURE_TABLE`, `MEDICATION_TABLE`, `LDLC_TABLE`, `STROKE_TABLE`, `STATIN_TABLE`, `CAG_TABLE`, `CCTA_TABLE` |

The cohort labels (`SUBGROUP_n`, `COMBINED_SUBGROUP_1`, `INCLUSION_n`, `EXCLUSION_n`) refer to the definitions in
`prompts/cohort_definitions.py` and to the LDL-C windows in `cover/data.py`.

## Safety

- **Generated code is executed without a sandbox.** Run COVER in an isolated environment with read-only access to data
  and with a memory limit, since generated code can join tables into very large intermediate results.
- `runs/` and `cache/` contain patient identifiers, report text and LLM messages when real data are used. They are
  listed in `.gitignore` and must not be shared.
- Clinical text is sent to the configured endpoint. Use only an endpoint approved for your data.

## Differences from the code used in the study

- Names of tables and columns, visit-type values, laboratory test codes and names, and cohort labels were replaced by
  placeholders, in code and prompts alike. The LLM therefore receives different names than in the study, and its output
  may differ.
- The label of the exam date placed before each report excerpt was translated into English.
- Four development notes in parentheses were removed from the decomposition prompt.
- Site-specific file handling and settings of the computing environment were removed.
- Settings that were not part of the reported experiments were removed.

Apart from these points, the requests sent to the LLM and the resulting cohorts were identical to those of the study code
when both were run on the same synthetic data with scripted LLM replies.

The reference cohort, the study-level outcome analysis and all results are outside the scope of this repository.
