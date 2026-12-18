"""COVER pipeline: subgroup classification -> six exclusion criteria -> final cohort.

The cohort definitions below are the natural-language inputs given to COVER and to every baseline method.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import pandas as pd

from . import data as D
from prompts import cover_prompts as P
from prompts.cohort_definitions import EXCLUSION_QUERIES, SUBGROUP_QUERIES
from .agent import AgentSettings, CoverAgent
from baselines import BASELINES

KEY = D.KEY

INCLUSION_COLS = ["INCLUSION_1", "INCLUSION_2"]
EXCLUSION_COLS = [c for c, _ in EXCLUSION_QUERIES]

ABLATIONS = {
    "full": {},
    "no_decomposition": {"use_decomposition": False},
    "no_routing": {"use_routing": False},
    "no_verification": {"use_l1": False, "use_l2": False},
    "no_execution_verification": {"use_l1": False},
    "no_definition_verification": {"use_l2": False},
}
ADAPT_SWITCHES = ("json_robust", "step_anchor", "pandas_idioms", "critic_trace_note", "error_hints", "repair_focus")


def _settings(cfg: dict, stage: str, ablation: str) -> AgentSettings:
    a, ad = cfg["agent"], cfg.get("adapt") or {}
    s = AgentSettings(key_col=KEY, retry_limit=a["l1_retry_limit"], max_l2_retry=a["l2_max_retry"],
                      patient_level=(stage == "exclusion"),
                      # An exclusion query names the patients to flag, so "Exclude" steps are used in the subgroup stage only.
                      exclude_op=(stage == "subgroup"),
                      max_tokens_json=a["max_tokens_json"], max_tokens_code=a["max_tokens_code"],
                      exec_timeout_s=int(ad.get("exec_timeout_s", 0)), **{k: bool(ad.get(k, False)) for k in ADAPT_SWITCHES})
    for k, v in ABLATIONS[ablation].items():
        setattr(s, k, v)
    if stage == "exclusion":   # all exclusion criteria use structured data; the clinical-text path is not offered
        s.use_routing = False
    return s


def _make_agent(cfg, llm, log, frames, metadoc, date_col, settings, notes, stage):
    """Baselines get the same frames, data dictionary and queries. They return cohort rows in the subgroup stage and
    patient ids in the exclusion stage."""
    method = cfg.get("method", "cover")
    if method == "cover":
        return CoverAgent(llm, log, frames, metadoc, date_col, settings, notes=notes, stage=stage)
    return BASELINES[method](llm, log, frames, metadoc, key_col=KEY, stage=stage, row_level=(stage == "subgroup"),
                             max_tokens_json=settings.max_tokens_json, max_tokens_text=settings.max_tokens_code,
                             adapt=cfg.get("adapt") or {})


def _save_summary(run_dir: Path, name: str, obj):
    with (run_dir / f"{name}.json").open("w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, default=str)


def run_subgroup(cfg, llm, log, notes_factory, run_dir: Path, ablation: str) -> pd.DataFrame:
    """Run the subgroup queries and derive each patient's entry visit and subgroup."""
    t0 = time.time()
    log.event("stage_start", stage="subgroup")
    frames = D.load_subgroup_frames(Path(cfg["data"]["root"]), cfg["data"])
    settings = _settings(cfg, "subgroup", ablation)
    notes = notes_factory(D.report_sources(frames)) if settings.use_routing else None
    agent = _make_agent(cfg, llm, log, frames, P.METADOC_SUBGROUP, "FIRST_DIAGNOSIS_DATE_COLUMN", settings, notes, "subgroup")
    base_frames = agent.frames
    outputs, results, diag_by_family = {}, {}, {}
    for qid, q in SUBGROUP_QUERIES.items():
        fam = D.CODE_FAMILY_OF_QUERY[qid]
        if fam not in diag_by_family:
            diag_by_family[fam] = (D.cr_family_table(base_frames["COHORT_TABLE"], base_frames["PCI_TABLE"], base_frames["CABG_TABLE"])
                                   if fam == D.REVASCULARIZATION_FAMILY else D.diagnosis_table_for(base_frames["COHORT_TABLE"], fam))
        agent.frames = {**base_frames, "COHORT_TABLE": diag_by_family[fam]}
        r = agent.answer(q, qid)
        outputs[qid] = r.df
        results[qid] = {"status": r.status, "n_patients": int(r.df[KEY].nunique()), "attempts": r.attempts}
        keep = [KEY, "FIRST_DIAGNOSIS_DATE_COLUMN", "VISIT_DATE_COLUMN", "DISCHARGE_DATE_COLUMN", "VISIT_TYPE_COLUMN", "DIAGNOSIS_CODE_COLUMN", "MERGED_VISIT_TYPE_COLUMN"]
        r.df[keep].to_csv(run_dir / f"subgroup_{qid}_rows.csv", index=False)
        log.event("query_end", stage="subgroup", qid=qid, status=r.status, n_patients=results[qid]["n_patients"])
    codes = {k: list(outputs[k]["DIAGNOSIS_CODE_COLUMN"].astype(str).unique()) for k in ("SUBGROUP_1", "SUBGROUP_4")}
    entry = D.build_entry_cohort(pd.concat(list(outputs.values()), axis=0), codes, cfg["data"])
    entry.to_csv(run_dir / "entry_subgroup.csv", index=False)
    _save_summary(run_dir, "subgroup_queries", results)
    log.event("stage_end", stage="subgroup", n_entry=len(entry), seconds=round(time.time() - t0))
    return entry


def run_exclusion(cfg, llm, log, run_dir: Path, ablation: str, entry: pd.DataFrame) -> pd.DataFrame:
    """Run the exclusion queries on the entry cohort and derive the final cohort."""
    t0 = time.time()
    log.event("stage_start", stage="exclusion")
    frames, ldlc = D.load_exclusion_frames(Path(cfg["data"]["root"]), cfg["data"], entry)
    agent = _make_agent(cfg, llm, log, frames, P.METADOC_EXCLUSION, "ENTRY_DATE_COLUMN", _settings(cfg, "exclusion", ablation),
                        None, "exclusion")
    out = entry.copy()
    out[KEY] = out[KEY].astype(str)
    results = {}
    for col, q in EXCLUSION_QUERIES:
        r = agent.answer(q, col)
        ids = set(r.df[KEY].astype(str))
        out[col] = out[KEY].isin(ids).map({True: "1", False: "0"})
        results[col] = {"status": r.status, "n_flagged": len(ids), "attempts": r.attempts}
        log.event("query_end", stage="exclusion", qid=col, status=r.status, n_flagged=len(ids))
    for c in ("COMBINED_SUBGROUP_1", "SUBGROUP_3", "SUBGROUP_4"):
        out[c] = out[c].fillna("0").astype(str)
    out = out.merge(ldlc.drop(columns=["ENTRY_DATE_COLUMN", "ENTRY_DISCHARGE_DATE_COLUMN"]), on=KEY, how="left")
    for c in INCLUSION_COLS:
        out[c] = out[c].fillna("0")
    inc = (out[INCLUSION_COLS] == "1").all(axis=1)
    exc = (out[EXCLUSION_COLS] == "1").any(axis=1)
    out["final_cohort"] = (inc & ~exc).astype(int)
    out.to_csv(run_dir / "cohort_final.csv", index=False)
    _save_summary(run_dir, "exclusion_queries", results)
    log.event("stage_end", stage="exclusion", n_final=int(out["final_cohort"].sum()), seconds=round(time.time() - t0))
    return out
