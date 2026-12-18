"""Shared part of the baseline methods: SQL execution, output contract and logging.

The baselines receive the same queries, data dictionary, dataframes, LLM client and post-processing as COVER, so the
comparison differs only in the method.

Output: in the subgroup stage a method returns the qualifying diagnosis rows, matched back on (PATIENT_ID_COLUMN,
VISIT_DATE_COLUMN, DIAGNOSIS_CODE_COLUMN); if it returns only patient ids, all rows of those patients are kept and the
status is 'patient_level_output'. In the exclusion stage it returns distinct patient ids. A failed query gives an empty
cohort.

WARNING: generated SQL and Python run without a sandbox.
"""
from __future__ import annotations

import json
import re
import threading

import duckdb
import pandas as pd

from cover.agent import QueryResult, _fresh_index
from cover.llm import LLMClient, parse_json_robust
from cover.runlog import RunLog

SQL_TIMEOUT_S = 1800   # a longer query is interrupted and handled like any SQL error
ROW_KEYS = ("PATIENT_ID_COLUMN", "VISIT_DATE_COLUMN", "DIAGNOSIS_CODE_COLUMN")


def strip_fence(s: str, lang: str) -> str:
    return re.sub(rf"^```{lang}\s*|\s*```$", "", s.strip(), flags=re.I | re.S).strip()


class BaselineBase:
    method = ""

    def __init__(self, llm: LLMClient, log: RunLog, frames: dict[str, pd.DataFrame], metadoc: str,
                 key_col: str = "PATIENT_ID_COLUMN", stage: str = "", row_level: bool = False,
                 max_tokens_json: int = 2048, max_tokens_text: int = 4096, adapt: dict | None = None):
        self.llm, self.log, self.frames, self.metadoc = llm, log, frames, metadoc.strip()
        self.adapt = adapt or {}
        self.key, self.stage, self.row_level = key_col, stage, row_level
        self.max_tokens_json, self.max_tokens_text = max_tokens_json, max_tokens_text
        self._meta = {}

    def _catalog(self) -> str:
        return json.dumps({k: list(v.columns) for k, v in self.frames.items()}, ensure_ascii=False, indent=2)

    def _text(self, system: str, user: str, tag: str, **extra) -> str:
        res = self.llm.chat([{"role": "system", "content": system}, {"role": "user", "content": user}],
                            max_tokens=self.max_tokens_text, tag=f"{self.method}:{tag}", meta={**self._meta, **extra})
        return (res.content or "").strip()

    def _json(self, system: str, user: str, default: dict, tag: str, **extra) -> dict:
        try:
            res = self.llm.chat([{"role": "system", "content": system}, {"role": "user", "content": user}],
                                max_tokens=self.max_tokens_json, tag=f"{self.method}:{tag}", meta={**self._meta, **extra})
            if self.adapt.get("json_robust"):
                return parse_json_robust(res.content or "")
            return json.loads(strip_fence(res.content or "", "json"))
        except Exception as e:
            self.log.event("baseline_json_fallback", tag=tag, error=str(e)[:300], **{**self._meta, "method": self.method})
            return default

    def _sql(self, sql: str) -> pd.DataFrame:
        con = duckdb.connect(database=":memory:")
        timer = threading.Timer(SQL_TIMEOUT_S, con.interrupt)
        try:
            for name, df in self.frames.items():
                con.register(name, df)
            timer.start()
            return con.execute(sql).df()
        finally:
            timer.cancel()
            con.close()

    def _to_cohort(self, out) -> tuple[pd.DataFrame, str]:
        base = self.frames["COHORT_TABLE"]
        empty = base.iloc[0:0].copy()
        if out is None:
            return empty, "failed"
        if isinstance(out, pd.DataFrame):
            if self.key not in out.columns:
                return empty, "missing_key"
            if self.row_level and all(c in out.columns for c in ROW_KEYS):
                def norm(d):
                    return pd.MultiIndex.from_arrays([d[self.key].astype(str),
                                                      pd.to_datetime(d["VISIT_DATE_COLUMN"], errors="coerce").dt.normalize(),
                                                      d["DIAGNOSIS_CODE_COLUMN"].astype(str)])
                return base[norm(base).isin(norm(out))].copy(), "ok"
            ids = set(out[self.key].dropna().astype(str))
        else:
            ids = set(pd.Series(list(out)).dropna().astype(str))
        res = base[base[self.key].astype(str).isin(ids)].copy()
        return res, ("patient_level_output" if self.row_level else "ok")

    def answer(self, query: str, qid: str) -> QueryResult:
        self._meta = {"stage": self.stage, "qid": qid, "method": self.method}
        self.frames = {**self.frames, "COHORT_TABLE": _fresh_index(self.frames["COHORT_TABLE"])}
        self.log.event("query_start", **self._meta)
        try:
            out, trace = self.run(query)
        except Exception as e:
            self.log.event("baseline_error", error=f"{type(e).__name__}: {e}"[:1000], **self._meta)
            out, trace = None, {"error": f"{type(e).__name__}: {e}"[:1000]}
        df, status = self._to_cohort(out)
        self.log.event("baseline_result", status=status, n_rows=len(df), n_patients=int(df[self.key].nunique()),
                       trace=json.dumps(trace, ensure_ascii=False, default=str)[:20000], **self._meta)
        return QueryResult(df=df, attempts=[trace], status=status)

    def run(self, query: str):
        raise NotImplementedError
