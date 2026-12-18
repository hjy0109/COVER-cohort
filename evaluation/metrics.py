"""Patient-level evaluation against a reference cohort, and a run summary.

Population: reference patients in one of the three subgroups (COMBINED_SUBGROUP_1, SUBGROUP_3, SUBGROUP_4). Predictions are
left-merged on PATIENT_ID_COLUMN.
  - subgroups: a patient missing from the prediction counts as 0;
  - exclusion criteria: patients missing from the prediction are not counted for that criterion;
  - final cohort: both LDL-C inclusion flags are 1 and all six exclusion flags are 0; a missing patient counts as 0.
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

KEY = "PATIENT_ID_COLUMN"
SUBGROUPS = ["SUBGROUP_1", "SUBGROUP_2", "COMBINED_SUBGROUP_1", "SUBGROUP_3", "SUBGROUP_4"]
INC = ["INCLUSION_2", "INCLUSION_1"]
EXC = ["EXCLUSION_1", "EXCLUSION_2", "EXCLUSION_3", "EXCLUSION_4", "EXCLUSION_5", "EXCLUSION_6"]


def metrics(y_true, y_pred) -> dict:
    t, p = np.asarray(y_true), np.asarray(y_pred)
    tp = int(((t == 1) & (p == 1)).sum()); tn = int(((t == 0) & (p == 0)).sum())
    fp = int(((t == 0) & (p == 1)).sum()); fn = int(((t == 1) & (p == 0)).sum())
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    return {"precision": prec, "recall": rec, "F1": 2 * prec * rec / (prec + rec) if prec + rec else 0.0,
            "accuracy": (tp + tn) / max(1, tp + tn + fp + fn), "TP": tp, "TN": tn, "FP": fp, "FN": fn}


def load_reference(path: Path) -> pd.DataFrame:
    r = pd.read_csv(path, low_memory=False, dtype={KEY: str})
    return r[(r["COMBINED_SUBGROUP_1"] == 1) | (r["SUBGROUP_3"] == 1) | (r["SUBGROUP_4"] == 1)]


def _subgroup_flags(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df[KEY] = df[KEY].astype(str).str.strip()
    for c in SUBGROUPS:
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0).clip(0, 1).astype(int)
    return df[[KEY] + SUBGROUPS].groupby(KEY, as_index=False).max()


def evaluate_run(run_dir: Path, reference_path: Path) -> dict:
    """Metrics per subgroup, per exclusion criterion and for the final cohort."""
    run_dir, ref, out = Path(run_dir), load_reference(reference_path), {}
    entry = pd.read_csv(run_dir / "entry_subgroup.csv", low_memory=False, dtype={KEY: str})
    m = _subgroup_flags(ref).merge(_subgroup_flags(entry), on=KEY, how="left", suffixes=("_t", "_p")).fillna(0)
    out["subgroups"] = {c: metrics(m[c + "_t"].astype(int), m[c + "_p"].astype(int)) for c in SUBGROUPS}
    pred = pd.read_csv(run_dir / "cohort_final.csv", low_memory=False, dtype={KEY: str})
    cols = INC + EXC
    f = ref[[KEY] + cols].merge(pred[[KEY] + cols].drop_duplicates(), on=KEY, how="left", suffixes=("_t", "_p"))
    for s in ("_t", "_p"):
        for c in cols:
            f[c + s] = pd.to_numeric(f[c + s], errors="coerce").astype("Int64")
        f["final" + s] = ((f[[c + s for c in INC]].sum(axis=1) == len(INC))
                          & (f[[c + s for c in EXC]].sum(axis=1) == 0)).astype(int)
    out["exclusion_criteria"] = {}
    for c in EXC:
        mm = f[[c + "_t", c + "_p"]].dropna()
        out["exclusion_criteria"][c] = metrics(mm[c + "_t"].astype(int), mm[c + "_p"].astype(int))
    out["final_cohort"] = metrics(f["final_t"], f["final_p"])
    return out


def summarize_run(run_dir: Path) -> dict:
    """Verification events, timing and token usage of one run."""
    run_dir = Path(run_dir)
    ev = [json.loads(l) for l in (run_dir / "events.jsonl").open(encoding="utf-8")]
    calls = [json.loads(l) for l in (run_dir / "llm_calls.jsonl").open(encoding="utf-8")] \
        if (run_dir / "llm_calls.jsonl").exists() else []
    s = {}
    l1 = [e for e in ev if e["kind"] == "l1_attempt"]
    steps = [e for e in ev if e["kind"] == "step_done"]
    s["table_steps"] = sum(1 for e in steps if e.get("route") == "table")
    s["text_steps"] = sum(1 for e in steps if e.get("route") == "text")
    s["table_step_status"] = dict(Counter(e.get("status") for e in steps if e.get("route") == "table"))
    s["l1_repairs_total"] = sum(1 for e in l1 if e["attempt"] > 0)
    s["steps_needing_l1"] = sum(1 for e in steps if e.get("n_repairs", 0) > 0)
    s["l1_first_error_types"] = dict(Counter((e.get("error") or "").split(":")[0][:60] for e in l1
                                             if e["attempt"] == 0 and not e["ok"]))
    v = [e for e in ev if e["kind"] == "l2_verdict"]
    s["l2_verdicts"] = dict(Counter(e["verdict"] for e in v))
    qe = [e for e in ev if e["kind"] == "query_end"]
    s["query_status"] = {f"{e['stage']}:{e['qid']}": e["status"] for e in qe}
    s["queries_needing_l2_rerun"] = sum(1 for e in v if e["verdict"] == "invalid")
    nr = [e for e in ev if e["kind"] == "notes_result"]
    s["notes"] = [{k: e.get(k) for k in ("stage", "qid", "l2_attempt", "step", "counts", "n_units",
                                         "n_no_evidence", "n_retried")} for e in nr]
    st = [e for e in ev if e["kind"] == "stage_end"]
    s["stage_seconds"] = {e["stage"]: e.get("seconds") for e in st}
    by_tag = {}
    for c in calls:
        if c.get("error") is not None:
            continue
        t = (c.get("tag") or "").split(":")[0]
        u = c.get("usage") or {}
        d = by_tag.setdefault(t, {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "latency_s": 0.0})
        d["calls"] += 1
        d["prompt_tokens"] += u.get("prompt_tokens") or 0
        d["completion_tokens"] += u.get("completion_tokens") or 0
        d["latency_s"] += c.get("latency") or 0.0
    s["llm_usage_by_step_type"] = by_tag
    s["llm_calls_total"] = sum(d["calls"] for d in by_tag.values())
    s["tokens_total"] = sum(d["prompt_tokens"] + d["completion_tokens"] for d in by_tag.values())
    return s
