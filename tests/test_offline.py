"""Offline tests on synthetic data: no model, no network, no patient data."""
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import run_cover  # noqa: E402
from cover.agent import AgentSettings, CoverAgent  # noqa: E402
from cover.executor import run_code  # noqa: E402
from cover.llm import extract_code, parse_json, parse_json_robust  # noqa: E402
from cover.notes import parse_judgment  # noqa: E402

K = "PATIENT_ID_COLUMN"
COHORT = pd.DataFrame({K: ["A", "A", "B", "C"], "DIAGNOSIS_CODE_COLUMN": ["I214", "I251", "I251", "I200"]})
STEP1 = "result_df = COHORT_TABLE[COHORT_TABLE['DIAGNOSIS_CODE_COLUMN'].str.startswith('I2')]"
MATCH = "result_df = COHORT_TABLE[COHORT_TABLE['DIAGNOSIS_CODE_COLUMN'].str.contains('I21')]"
KEEP = "result_df = COHORT_TABLE[~COHORT_TABLE['PATIENT_ID_COLUMN'].isin(COHORT_TABLE.loc[COHORT_TABLE['DIAGNOSIS_CODE_COLUMN'].str.contains('I21'), 'PATIENT_ID_COLUMN'])]"


def test_parsers():
    assert parse_judgment('<JSON>{"answer":"1","reason":"LAD 70%"}') == ("1", "LAD 70%")
    assert parse_judgment("no structured reply")[0] == "X"
    assert parse_json('Sure. {"route":"text"} done')["route"] == "text"
    assert parse_json_robust('```json\n{"a": "```python\\nx\\n```",}\n```')["a"].startswith("```python")
    assert extract_code("```python\nresult_df = COHORT_TABLE\n```") == "result_df = COHORT_TABLE"


def test_executor_and_alignment_guard():
    f = {"COHORT_TABLE": pd.DataFrame({K: ["A", "B", "C"], "x": [1, 1, 0]})}
    assert "Runtime Error" in run_code("result_df = COHORT_TABLE['nope']", f, K).error
    assert "did not assign" in run_code("y = 1", f, K).error
    bad = ("s = pd.Series({'A': 10, 'B': 30}).reindex(COHORT_TABLE['PATIENT_ID_COLUMN'], fill_value=0)\n"
           "result_df = COHORT_TABLE.loc[(COHORT_TABLE['x'] == 1) & (s > 0) & (s <= 14)]")
    assert len(run_code(bad, f, K).df) == 0                                # silently wrong without the guard
    assert "Index alignment error" in run_code(bad, f, K, align_guard=True).error
    good = bad.replace("pd.Series({'A': 10, 'B': 30}).reindex(COHORT_TABLE['PATIENT_ID_COLUMN'], fill_value=0)",
                       "COHORT_TABLE['PATIENT_ID_COLUMN'].map({'A': 10, 'B': 30}).fillna(0)")
    assert list(run_code(good, f, K, align_guard=True).df[K]) == ["A"]


def test_output_contract():
    assert CoverAgent._contract_error(COHORT.iloc[:2], COHORT) is None
    assert "helper columns" in CoverAgent._contract_error(COHORT.assign(flag=True), COHORT)
    assert "dropped cohort columns" in CoverAgent._contract_error(COHORT[[K]], COHORT)
    one = COHORT.drop_duplicates(K)
    assert "ROW GRANULARITY" in CoverAgent._collapse_error("COHORT_TABLE.drop_duplicates('PATIENT_ID_COLUMN')", one, COHORT, K)


class Log:
    def event(self, *a, **k):
        pass


class Stub:
    """Scripted LLM: replies by call type."""
    def __init__(self, steps, critic, code):
        self.steps, self.critic, self.code, self.tags = steps, list(critic), code, []

    def chat(self, messages, tag="", **kw):
        self.tags.append(tag)
        user = messages[-1]["content"]
        reply = {"decompose": lambda: json.dumps({"steps": self.steps}), "atom": lambda: "{}",
                 "plan": lambda: json.dumps({"system_prompt": "", "nl_query": ""}),
                 "critic": lambda: json.dumps(self.critic.pop(0)),
                 "codegen": lambda: f"```python\n{self.code(user)}\n```"}[tag]()
        return SimpleNamespace(content=reply)


def agent(llm, **kw):
    return CoverAgent(llm, Log(), {"COHORT_TABLE": COHORT}, "", "date", AgentSettings(key_col=K, **kw))


def test_exclude_step_removes_whole_patients():
    llm = Stub(["Keep I2 rows", "Exclude patients who have a code containing I21"], [{"is_valid": True}],
               lambda u: MATCH if "to be removed" in u else STEP1)
    r = agent(llm, exclude_op=True).answer("q", "t")
    assert r.status == "verified" and sorted(set(r.df[K])) == ["B", "C"]


def test_step_scoped_repair():
    llm = Stub(["Keep I2 rows", "Keep patients without an I21 code"],
               [{"is_valid": False, "scope": "step", "step": 2, "suggestion": "inverted"}, {"is_valid": True}],
               lambda u: KEEP if "CORRECTION FROM" in u else MATCH if "I21" in u else STEP1)
    r = agent(llm).answer("q", "t")
    assert r.status == "verified" and sorted(set(r.df[K])) == ["B", "C"]
    assert llm.tags.count("decompose") == 1 and llm.tags.count("codegen") == 3


def test_first_attempt_is_kept_when_every_attempt_is_rejected():
    llm = Stub(["Keep I2 rows"], [{"is_valid": False, "scope": "global", "suggestion": "x"}] * 3, lambda u: STEP1)
    r = agent(llm).answer("q", "t")
    assert r.status == "max_retries_unverified_first" and len(r.attempts) == 3


class PipelineLLM:
    """Minimal scripted replies for an end-to-end run; the code it returns does not implement the criteria."""
    def chat(self, messages, tag="", meta=None, **kw):
        t, q = tag.split(":"), (meta or {}).get("qid")
        sub = (meta or {}).get("stage") == "subgroup"
        sql = "SELECT * FROM COHORT_TABLE WHERE DIAGNOSIS_CODE_COLUMN LIKE 'I2%'" if sub else "SELECT DISTINCT PATIENT_ID_COLUMN FROM STATIN_TABLE"
        if t[0] == "decompose":
            return SimpleNamespace(content=json.dumps(
                {"steps": ["Keep I2 rows"] + (["Keep rows whose report shows stenosis"] if q == "SUBGROUP_4" else [])}))
        reply = {"route": json.dumps({"route": "text" if "stenosis" in messages[-1]["content"] else "table"}),
                 "atom": "{}", "plan": '{"system_prompt": "", "nl_query": "x"}', "critic": '{"is_valid": true}',
                 "note_plan": json.dumps({"criterion": "c", "rubric": "", "retrieval_query": "stenosis",
                                          "sources": ["CAG_TABLE"], "anchor_column": "VISIT_DATE_COLUMN", "days_before": 0, "days_after": 0}),
                 "note_judge": '<JSON>{"answer": "1", "reason": "r"}',
                 "codegen": "```python\n" + (STEP1 if sub else "result_df = COHORT_TABLE.iloc[::9]") + "\n```",
                 "dinsql": {"schema_linking": "{}", "classify": '{"query_class": "EASY"}'}.get(t[-1], sql),
                 "llm2sql": sql,
                 "selfdebug": {"initial": sql, "feedback": json.dumps({"is_correct": True, "revised_sql": sql})}.get(t[-1], "{}"),
                 "ehragent": f"```python\nanswer = SQLInterpreter({sql!r})\n```"}[t[0]]
        return SimpleNamespace(content=reply)


class StubEmbeddings:
    def __init__(self):
        self.vecs = {}

    key = staticmethod(lambda t: t)

    def ensure(self, texts, log=None):
        self.vecs.update({t: np.ones(4) for t in texts})

    def query(self, text):
        return np.ones(4)


@pytest.fixture(scope="module")
def data_dir(tmp_path_factory):
    d = tmp_path_factory.mktemp("synthetic")
    subprocess.run([sys.executable, str(ROOT / "examples/make_synthetic_data.py"), "--out", str(d), "--patients", "80"], check=True)
    return d


@pytest.mark.parametrize("method,ablation,profile", [
    ("cover", "full", None), ("cover", "full", "gptoss20b"), ("cover", "no_routing", None), ("cover", "no_verification", None),
    ("llm2sql", "full", None), ("selfdebug", "full", None), ("dinsql", "full", "gptoss20b"), ("ehragent", "full", None)])
def test_end_to_end(data_dir, tmp_path, method, ablation, profile):
    cfg = yaml.safe_load((ROOT / "configs/default.yaml").read_text())
    cfg.update(runs_root=str(tmp_path), method=method, adapt=run_cover.MODEL_PROFILES.get(profile))
    cfg["data"]["root"], cfg["evaluation"]["reference"] = str(data_dir), str(data_dir / "reference_cohort.csv")
    s = run_cover.run(cfg, "t", "glm", ablation, llm=PipelineLLM(), embedder=StubEmbeddings())
    assert 0 <= s["evaluation"]["final_cohort"]["F1"] <= 1
    assert len(pd.read_csv(tmp_path / "t" / "cohort_final.csv")) > 0
    assert (s["text_steps"] > 0) == (method == "cover" and ablation != "no_routing")
