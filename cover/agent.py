"""COVER agent: definition decomposition -> data-source routing -> structured-data path or clinical-text path
-> execution verification (L1) -> definition verification (L2).

Failures are recorded as statuses; no step passes silently.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

import pandas as pd

from prompts import cover_prompts as P
from .executor import run_code
from .llm import LLMClient, extract_code, parse_json, parse_json_robust
from .runlog import RunLog


@dataclass
class AgentSettings:
    key_col: str = "PATIENT_ID_COLUMN"
    retry_limit: int = 3            # L1: repairs per step
    max_l2_retry: int = 2           # L2: reruns, i.e. at most 3 attempts in total
    patient_level: bool = False     # cohort has one row per patient (exclusion stage)
    exclude_op: bool = False        # "Exclude ..." steps: code returns the matching rows, the framework removes the patients
    use_decomposition: bool = True  # ablation switches
    use_routing: bool = True
    use_l1: bool = True
    use_l2: bool = True
    max_tokens_json: int = 2048
    max_tokens_code: int = 4096
    # model adaptation (all off for GLM-5.3-Flash, on for gpt-oss-20b)
    json_robust: bool = False         # fallback JSON parser
    step_anchor: bool = False         # code generation sees the step text itself, planner restatement second
    pandas_idioms: bool = False       # pandas 2.x rules and skeleton in code generation and repair
    critic_trace_note: bool = False   # L2: how to read framework lines and clinical-text steps
    exec_timeout_s: int = 0           # L1: time limit for generated code (0 = none)
    error_hints: bool = False         # L1: fix hint appended to common pandas errors
    repair_focus: bool = False        # L1: error repeated in the user turn; identical repairs are pointed out


@dataclass
class QueryResult:
    df: pd.DataFrame
    attempts: list = field(default_factory=list)
    status: str = "ok"


# Appended to the 0-row L1 message.
L1_INDEX_HINT = (" Also check index alignment: a boolean mask or Series built with a different index (e.g. indexed by"
                 " patient id after groupby/reindex) and applied with .loc or [] to a frame with another index is aligned"
                 " by label and can silently select nothing; map values by key (e.g. .map / .isin / merge) or use"
                 " .to_numpy() when the order is the same.")


class StepFailure(Exception):
    pass


# Row-collapsing idioms (see CoverAgent._collapse_error).
_COLLAPSE_RE = re.compile(r"drop_duplicates\(|\.first\(\)|\.head\(\s*1\s*\)|\.nth\(\s*0\s*\)|idxmin\(|idxmax\(|nsmallest\(")


_EXCLUDE_RE = re.compile(r"^\s*exclude\b[\s:,-]*", re.I)


def _fresh_index(df: pd.DataFrame) -> pd.DataFrame:
    """Every step receives its cohort with a fresh 0..n-1 index, so positional row ids in generated code are valid."""
    if isinstance(df.index, pd.RangeIndex) and df.index.start == 0 and df.index.step == 1:
        return df
    return df.reset_index(drop=True)


class CoverAgent:
    def __init__(self, llm: LLMClient, log: RunLog, frames: dict[str, pd.DataFrame], metadoc: str,
                 cohort_date_col: str, settings: AgentSettings, notes=None, stage: str = ""):
        self.llm = llm
        self.log = log
        self.frames = frames
        self.metadoc = metadoc
        self.cohort_date_col = cohort_date_col
        self.s = settings
        self.notes = notes
        self.stage = stage
        self.cols_by_df = {k: list(v.columns) for k, v in frames.items()}
        self.allowed_all = sorted(set().union(*[set(c) for c in self.cols_by_df.values()]) | {settings.key_col})

    def _catalog_json(self):
        return json.dumps(self.cols_by_df, ensure_ascii=False, indent=2)

    def _call_json(self, messages, tag, meta, required=()):
        res = self.llm.chat(messages, max_tokens=self.s.max_tokens_json, tag=tag, meta=meta)
        parse = parse_json_robust if self.s.json_robust else parse_json
        try:
            obj = parse(res.content)
            missing = [k for k in required if k not in obj]
            if missing:
                raise ValueError(f"missing keys {missing}")
            return obj
        except ValueError as e:
            retry = messages + [{"role": "assistant", "content": res.content},
                                {"role": "user", "content": f"Your reply could not be used ({e}). "
                                                            "Return STRICT JSON only, with the required keys."}]
            res2 = self.llm.chat(retry, max_tokens=self.s.max_tokens_json, tag=tag + ":retry", meta=meta)
            try:
                obj = parse(res2.content)
            except ValueError as e2:
                raise StepFailure(f"{tag}: invalid JSON after retry ({e2})") from e2
            missing = [k for k in required if k not in obj]
            if missing:
                raise StepFailure(f"{tag}: missing keys {missing} after retry")
            return obj

    def decompose(self, query: str, meta) -> list[str]:
        item = P.EXCLUDE_DECOMP_ITEM if self.s.exclude_op else P.KEEP_DECOMP_ITEM
        msgs = [{"role": "system", "content": P.DECOMP_SYS + item},
                {"role": "user", "content": P.DECOMP_USER.format(query=query)}]
        try:
            obj = self._call_json(msgs, "decompose", meta, required=("steps",))
            steps = [s.strip() for s in obj.get("steps", []) if isinstance(s, str) and s.strip()]
            if steps:
                return steps
            raise StepFailure("empty steps")
        except StepFailure as e:
            self.log.event("warning", where="decompose", msg=str(e), **meta)
            steps = [s.strip() for s in re.split(r"\s*;\s*|\s+(?:then)\s+", query, flags=re.I) if s.strip()]
            return steps or [query]

    def is_exclude(self, step: str) -> bool:
        return self.s.exclude_op and bool(_EXCLUDE_RE.match(step))

    @staticmethod
    def match_text(step: str) -> str:
        """Positive condition of an 'Exclude ...' step, given to code generation / the note path."""
        cond = _EXCLUDE_RE.sub("", step, count=1).strip()
        return "Keep the cohort rows of the patients to be removed, i.e. those matching: " + cond

    def route(self, step: str, meta) -> dict:
        if not self.s.use_routing or self.notes is None:
            return {"route": "table", "reason": "routing disabled"}
        msgs = [{"role": "system", "content": P.ROUTER_SYS},
                {"role": "system", "content": "DATA DICTIONARY (prose):\n" + self.metadoc},
                {"role": "system", "content": "DATAFRAME CATALOG:\n" + self._catalog_json()},
                {"role": "user", "content": "Step:\n" + step + "\nDecide route."}]
        try:
            out = self._call_json(msgs, "route", meta, required=("route",))
        except StepFailure as e:
            self.log.event("warning", where="route", msg=str(e), **meta)
            out = {"route": "table", "reason": "router reply unusable; defaulted to table"}
        if out.get("route") not in ("table", "text"):
            out = {"route": "table", "reason": f"unknown route {out.get('route')!r}; defaulted to table"}
        return out

    def build_atom(self, step: str, meta) -> dict | None:
        msgs = [{"role": "system", "content": P.ATOM_SYS},
                {"role": "system", "content": "DATA DICTIONARY (prose):\n" + self.metadoc},
                {"role": "system", "content": "Schema:\n" + json.dumps({"allowed_columns": self.cols_by_df},
                                                                      ensure_ascii=False, indent=2)},
                {"role": "user", "content": "Build an atom for:\n" + step}]
        try:
            atom = self._call_json(msgs, "atom", meta)
        except StepFailure as e:
            self.log.event("warning", where="atom", msg=str(e), **meta)
            return None
        atom.setdefault("temporal", None)
        atom.setdefault("units", None)
        atom.setdefault("negation", None)
        atom["source"] = "table"
        used = set(atom.get("fields", []) or [])
        for op in atom.get("ops", []) or []:
            if isinstance(op, dict):
                for k in ("code_col", "date_col", "index_col", "field"):
                    if isinstance(op.get(k), str):
                        used.add(op[k])
        unknown = sorted(c for c in used if c not in self.allowed_all)
        if unknown:
            self.log.event("warning", where="atom", msg="atom references unknown columns", unknown=unknown, **meta)
        return atom

    def make_plan(self, atom: dict | None, step: str, meta) -> dict:
        if atom is None:
            return {"system_prompt": "", "nl_query": step}
        context = {"key_col": self.s.key_col, "LABEL_MODE": False, "LABEL_COL": "label",
                   "AllowedColumns": self.allowed_all,
                   "notes": "Use the DATA DICTIONARY to pick frames, but only reference columns that actually exist.",
                   "COLS_BY_DF": self.cols_by_df}
        msgs = [{"role": "system", "content": P.PLANNER_SYS},
                {"role": "system", "content": "DATA DICTIONARY (prose):\n" + self.metadoc},
                {"role": "system", "content": "CATALOG:\n" + self._catalog_json()},
                {"role": "system", "content": "Context:\n" + json.dumps(context, ensure_ascii=False, indent=2)},
                {"role": "user", "content": "Build a TablePlan JSON for this atom:\n"
                                            + json.dumps(atom, ensure_ascii=False, indent=2)}]
        try:
            plan = self._call_json(msgs, "plan", meta, required=("system_prompt", "nl_query"))
        except StepFailure as e:
            self.log.event("warning", where="plan", msg=str(e), **meta)
            return {"system_prompt": "", "nl_query": step}
        return plan

    def _code_rule(self, match: bool) -> str:
        rule = P.MATCH_CODE_RULE if match else P.KEEP_CODE_RULE
        if self.s.pandas_idioms:
            rule += P.PANDAS_IDIOMS_PATIENT if self.s.patient_level else P.PANDAS_IDIOMS_ROW
        return rule

    def generate_code(self, plan: dict, step: str, meta, match: bool = False, correction: str | None = None,
                      prev_code: str | None = None) -> str:
        catalog_lines = "\n".join(f"- {n}: {c}" for n, c in self.cols_by_df.items())
        system = str(plan.get("system_prompt") or "") + P.agent_rules(
            self.s.key_col, catalog_lines, self.metadoc, self.cohort_date_col, row_level=not self.s.patient_level)
        system += self._code_rule(match)
        user = str(plan.get("nl_query") or step)
        if self.s.step_anchor:
            user = P.STEP_ANCHOR_FMT.format(step=step, nl_query=user)
        if correction:
            user += P.STEP_CORRECTION_FMT.format(suggestion=correction, prev_code=prev_code or "(none)")
        res = self.llm.chat([{"role": "system", "content": system}, {"role": "user", "content": user}],
                            max_tokens=self.s.max_tokens_code, tag="codegen", meta=meta)
        return extract_code(res.content)

    def repair_code(self, step: str, prev_code: str, error_msg: str, cohort: pd.DataFrame, meta,
                    match: bool = False, same_as_before: bool = False) -> str:
        catalog = {n: list(df.columns) for n, df in self._frames_for(cohort).items()}
        system = P.REPAIR_SYS.format(
            catalog=json.dumps(catalog, ensure_ascii=False), cohort="COHORT_TABLE", key_col=self.s.key_col,
            granularity=P.GRANULARITY_REPAIR[not self.s.patient_level].format(key_col=self.s.key_col),
            error_context=P.REPAIR_ERROR_CONTEXT.format(error_msg=error_msg, prev_code=prev_code)).strip()
        system += self._code_rule(match)
        user = P.REPAIR_USER.format(query=step)
        if self.s.repair_focus:
            user = P.REPAIR_FOCUS_FMT.format(query=step, error_msg=error_msg) + (P.REPAIR_SAME_CODE if same_as_before else "")
        res = self.llm.chat([{"role": "system", "content": system},
                             {"role": "user", "content": user}],
                            max_tokens=self.s.max_tokens_code, tag="repair", meta=meta)
        return extract_code(res.content)

    def _frames_for(self, cohort: pd.DataFrame) -> dict:
        frames = dict(self.frames)
        frames["COHORT_TABLE"] = cohort.copy(deep=False)
        return frames

    def _check(self, code: str, cohort: pd.DataFrame):
        r = run_code(code, self._frames_for(cohort), self.s.key_col, align_guard=self.s.use_l1,
                     timeout_s=self.s.exec_timeout_s, error_line=self.s.error_hints)
        if r.ok:
            r.error = self._contract_error(r.df, cohort)
        if r.ok and not self.s.patient_level:
            r.error = self._collapse_error(code, r.df, cohort, self.s.key_col)
        if r.ok and len(r.df) == 0:
            r.error = ("Code executed but resulted in 0 rows (Empty DataFrame). Re-check joins, key/date types and "
                       "date arithmetic. Do NOT relax, drop or broaden any condition stated in the step to obtain rows "
                       "(no fallback branches); if the exact conditions give no rows, keep the exact logic.") + L1_INDEX_HINT
        if r.error and self.s.error_hints:
            hints = [h for pat, h in P.ERROR_HINTS if pat in r.error]
            if hints:
                r.error += " " + " ".join(hints)
        return r

    @staticmethod
    def _contract_error(df: pd.DataFrame, cohort: pd.DataFrame) -> str | None:
        """A step output must keep all cohort columns, add none, and never have more rows than its input."""
        cols = list(cohort.columns)
        missing = [c for c in cols if c not in df.columns]
        extra = [c for c in df.columns if c not in cols]
        if missing or extra:
            msg = "Output format violation (COHORT COLUMN LOCK):"
            if missing:
                msg += f" result_df dropped cohort columns {missing}."
            if extra:
                msg += (f" result_df contains helper columns {extra} that are not cohort columns."
                        " A step must FILTER the cohort rows (keep only the rows that satisfy the step),"
                        " not add a flag column; drop helper columns.")
            msg += " The final line must be result_df = <filtered COHORT_TABLE>[COHORT_COLS] with ALL rows' original granularity."
            return msg
        if len(df) > len(cohort):
            return (f"Output format violation: result_df has {len(df)} rows but the input cohort has {len(cohort)}. "
                    "A step can only keep or remove cohort rows; a merge duplicated rows. Reduce the other table to "
                    "patient IDs first, then filter COHORT_TABLE by them.")
        return None

    @staticmethod
    def _collapse_error(code: str, df: pd.DataFrame, cohort: pd.DataFrame, key: str) -> str | None:
        """Row-level cohorts: flag outputs that reduced patients to a single row.
        
        Flagged only when (i) the code uses a row-collapsing idiom, (ii) the output has exactly one row per patient and
        (iii) at least one of those patients has several rows in the input cohort."""
        if len(df) == 0 or df[key].duplicated().any():
            return None
        if not _COLLAPSE_RE.search(code or ""):
            return None
        k = cohort[key].astype(str)
        sizes = k[k.isin(set(df[key].astype(str)))].value_counts()
        n_multi = int((sizes > 1).sum())
        if n_multi == 0:
            return None
        return (f"Output format violation (ROW GRANULARITY): the code reduces the cohort to one row per patient, but "
                f"{n_multi} of the {len(sizes)} kept patients have several rows in the input cohort. Keep EVERY "
                "cohort row that satisfies the step; do not drop_duplicates on the key or take the first/min row. "
                "If the step names a 'first' date, compute it with groupby(key)[date].transform('min') and use it only in the mask.")

    def _lock_columns(self, out: pd.DataFrame, base: pd.DataFrame, meta) -> pd.DataFrame:
        key = self.s.key_col
        cols = list(base.columns)
        out = out.copy()
        out[key] = out[key].astype(str).str.strip()
        base_keys = set(base[key].astype(str))
        n_before = out[key].nunique()
        out = out[out[key].isin(base_keys)]
        if out[key].nunique() < n_before:
            self.log.event("warning", where="column_lock", msg="dropped patients not in the current cohort",
                           n_dropped=n_before - out[key].nunique(), **meta)
        out = out.loc[:, cols]
        if self.s.patient_level:
            out = out.drop_duplicates(subset=[key])
        return out

    def run_table_step(self, step: str, cohort: pd.DataFrame, meta, correction: str | None = None,
                       prev_code: str | None = None, reuse_code: str | None = None) -> tuple[pd.DataFrame, dict]:
        """One structured-data step. correction / prev_code: step-scoped L2 repair; reuse_code: a later step re-executed on
        the repaired cohort with its previous code."""
        match = self.is_exclude(step)
        text = self.match_text(step) if match else step
        if reuse_code is not None:
            code = reuse_code
        else:
            atom = self.build_atom(text, meta)
            plan = self.make_plan(atom, text, meta)
            code = self.generate_code(plan, text, meta, match=match, correction=correction, prev_code=prev_code)
        step = text
        r = self._check(code, cohort)
        codes_tried = [code]
        attempts = [{"attempt": 0, "error": r.error}]
        self.log.event("l1_attempt", attempt=0, ok=r.ok, error=(r.error or "")[:300], **meta)
        n_repair = 0
        while not r.ok and self.s.use_l1 and n_repair < self.s.retry_limit:
            n_repair += 1
            same = self.s.repair_focus and len(codes_tried) >= 2 and codes_tried[-1] == codes_tried[-2]
            code = self.repair_code(step, code, r.error, cohort, meta, match=match, same_as_before=same)
            codes_tried.append(code)
            r = self._check(code, cohort)
            attempts.append({"attempt": n_repair, "error": r.error})
            self.log.event("l1_attempt", attempt=n_repair, ok=r.ok, error=(r.error or "")[:300], **meta)
        if r.ok:
            status = "ok" if n_repair == 0 else "repaired"
            out = self._lock_columns(r.df, cohort, meta)
        elif r.df is not None and self.s.key_col in r.df.columns and len(r.df) == 0:
            status = "empty_after_retries"
            out = cohort.iloc[0:0].copy()
        else:
            status = "exec_failed" if self.s.use_l1 else "exec_failed_no_l1"
            out = cohort.iloc[0:0].copy()
        rec = {"route": "table", "status": status, "n_repairs": n_repair, "code": code, "attempts": attempts,
               "reused_code": reuse_code is not None, "step_corrected": bool(correction)}
        if match:
            out, rec = self._apply_exclude(out, cohort, rec, ok=status in ("ok", "repaired"))
        rec.update({"n_in": int(cohort[self.s.key_col].nunique()), "n_out": int(out[self.s.key_col].nunique()),
                    "n_rows_in": len(cohort), "n_rows_out": len(out)})
        return out, rec

    def _apply_exclude(self, matched: pd.DataFrame, cohort: pd.DataFrame, rec: dict, ok: bool):
        """Remove every patient of the matched rows. A failed match step removes nobody (status shows the failure)."""
        key = self.s.key_col
        ids = set(matched[key].astype(str)) if ok else set()
        rec["op"] = "exclude"
        rec["n_matched"] = len(ids)
        return cohort[~cohort[key].astype(str).str.strip().isin(ids)].copy(), rec

    def critic(self, query: str, trace: str, final_df: pd.DataFrame, meta) -> dict:
        schema = {"rows_count": len(final_df), "columns": list(final_df.columns),
                  "dtypes": str(final_df.dtypes.to_dict())}
        sys_prompt = (P.CRITIC_SYS + P.CRITIC_MATCH_ITEM + P.KEEP_CRITIC_ITEM + P.CRITIC_QUALIFIER_ITEM
                      + (P.EXCLUDE_CRITIC_ITEM if self.s.exclude_op else "") + P.CRITIC_SCOPE_ITEM
                      + (P.CRITIC_TRACE_NOTE_ITEM if self.s.critic_trace_note else ""))
        msgs = [{"role": "system", "content": sys_prompt},
                {"role": "system", "content": "DATA DICTIONARY (definitions the query relies on; a condition "
                                              "stated here is part of the query, not an invented one):\n" + self.metadoc},
                {"role": "user", "content": P.CRITIC_USER.format(query=query, schema=json.dumps(schema, indent=2),
                                                                 trace=trace)}]
        try:
            obj = self._call_json(msgs, "critic", meta, required=("is_valid",))
        except StepFailure as e:
            return {"verdict": "critic_error", "suggestion": "", "detail": str(e)}
        valid = obj.get("is_valid")
        if isinstance(valid, str):
            valid = valid.strip().lower() == "true"
        if valid:
            return {"verdict": "valid", "suggestion": "", "detail": obj.get("reason", "")}
        out = {"verdict": "invalid", "suggestion": obj.get("suggestion") or "Logic verification failed.",
               "detail": obj.get("issue", "")}
        scope = str(obj.get("scope", "global")).strip().lower()
        try:
            step = int(obj.get("step")) if obj.get("step") is not None else None
        except (TypeError, ValueError):
            step = None
        out["scope"] = "step" if scope == "step" and step is not None else "global"
        out["step"] = step
        if isinstance(obj.get("revised_step"), str) and obj["revised_step"].strip():
            out["revised_step"] = obj["revised_step"].strip()
        return out

    def _trace_part(self, i: int, step: str, rec: dict) -> str:
        excl = rec.get("op") == "exclude"
        if rec["route"] == "text":
            part = (f"# --- Step {i} [CLINICAL-NOTE PATH]{' [EXCLUDE]' if excl else ''} ---\n# criterion: {rec.get('criterion')}\n"
                    f"# evidence window: {rec.get('window')}\n# patients in: {rec['n_in']}, satisfied: "
                    f"{rec.get('n_matched', rec['n_out'])}\n")
            part += ("COHORT_TABLE = COHORT_TABLE[~patient_has_matching_report]  # [framework] patients whose reports satisfy "
                     "the criterion are removed" if excl else
                     "COHORT_TABLE = COHORT_TABLE[criterion_satisfied]  # [framework] rows whose reports satisfy the criterion")
            return part
        head = f"# --- Step {i}{' [EXCLUDE]' if excl else ''}: {step}\n# (input: current cohort bound as `COHORT_TABLE`; status: {rec['status']})\n"
        tail = ("COHORT_TABLE = COHORT_TABLE[~COHORT_TABLE[key].isin(result_df[key])]  # [framework] EXCLUDE: every patient that "
                "appears in result_df (the matching rows) is removed from the cohort" if excl else
                "COHORT_TABLE = cohort_column_lock(result_df, COHORT_TABLE)  # [framework] the next step's cohort = "
                "rows of result_df restricted to patients already in COHORT_TABLE (cohort columns only)")
        part = head + rec["code"] + "\n" + tail
        return part

    def _run_text_step(self, step: str, query: str, cohort: pd.DataFrame, meta):
        if not self.is_exclude(step):
            return self.notes.run_step(step, query, cohort, meta)
        matched, rec = self.notes.run_step(self.match_text(step), query, cohort, meta)
        return self._apply_exclude(matched, cohort, rec, ok=True)

    def _execute(self, steps, start, snaps, prev_recs, prev_routes, fix, meta):
        """Run steps[start:] on snaps[start]; steps before `start` keep prev_recs. fix = step-scoped L2 repair of
        steps[start] (suggestion + previous code); later table steps are re-executed with their previous code."""
        snaps = snaps[:start + 1]
        step_recs = list(prev_recs[:start])
        routes = list(prev_routes[:start])
        current = snaps[start]
        for i in range(start, len(steps)):
            step = steps[i]
            smeta = {**meta, "step": i + 1}
            old = prev_recs[i] if fix is not None and i < len(prev_recs) else None
            same_text = old is not None and old.get("text") == step
            if same_text:
                rt = {"route": prev_routes[i], "reason": "kept from the previous attempt (step-scoped repair)"}
            else:
                rt = self.route(step, smeta)
            self.log.event("step_route", route=rt["route"], reason=str(rt.get("reason", ""))[:200], **smeta)
            if rt["route"] == "text":
                current, rec = self._run_text_step(step, fix.get("query") if fix else self._query, current, smeta)
            elif fix is not None and i == start:
                current, rec = self.run_table_step(step, current, smeta, correction=fix["suggestion"],
                                                   prev_code=(old or {}).get("code") if old and old.get("route") == "table" else None)
            elif same_text and old.get("route") == "table" and old.get("code"):
                current, rec = self.run_table_step(step, current, smeta, reuse_code=old["code"])
            else:
                current, rec = self.run_table_step(step, current, smeta)
            current = _fresh_index(current)
            rec["step"] = i + 1
            rec["text"] = step
            step_recs.append(rec)
            routes.append(rt["route"])
            snaps.append(current)
            self.log.event("step_done", **{k: v for k, v in rec.items() if k not in ("code", "attempts", "step")}, **smeta)
        trace = "\n\n".join(self._trace_part(r["step"], r["text"], r) for r in step_recs)
        return current, step_recs, routes, snaps, trace

    def answer(self, query: str, qid: str) -> QueryResult:
        base = self.frames["COHORT_TABLE"]
        self._query = query
        context = query
        attempts = []
        final_df = base.iloc[0:0]
        n_attempts = self.s.max_l2_retry + 1 if self.s.use_l2 else 1
        steps, snaps, step_recs, routes, start, fix = None, None, [], [], 0, None
        for attempt in range(n_attempts):
            meta = {"stage": self.stage, "qid": qid, "l2_attempt": attempt}
            self.log.event("query_start", **meta)
            if fix is None:
                steps = self.decompose(context, meta) if self.s.use_decomposition else [context]
                snaps, step_recs, routes, start = [_fresh_index(base)], [], [], 0
            self.log.event("decomposition", steps=steps, start_step=start + 1,
                           mode="step_repair" if fix is not None else "full", **meta)
            final_df, step_recs, routes, snaps, trace = self._execute(steps, start, snaps, step_recs, routes, fix, meta)
            att = {"attempt": attempt, "steps": step_recs, "mode": "step_repair" if fix is not None else "full"}
            if not self.s.use_l2:
                att["verdict"] = "l2_disabled"
                attempts.append(att)
                return QueryResult(final_df, attempts, "l2_disabled")
            if attempt == 0:
                first_df = final_df
            v = self.critic(query, trace, final_df, meta)
            att.update(v)
            attempts.append(att)
            self.log.event("l2_verdict", verdict=v["verdict"], suggestion=v["suggestion"][:300],
                           scope=v.get("scope"), scope_step=v.get("step"), **meta)
            if v["verdict"] == "valid":
                return QueryResult(final_df, attempts, "verified")
            if v["verdict"] == "critic_error":
                return QueryResult(final_df, attempts, "critic_error")
            fix = None
            if attempt < n_attempts - 1:
                k = v.get("step")
                if (v.get("scope") == "step" and isinstance(k, int)
                        and 1 <= k <= len(steps) and routes[k - 1] == "table"):
                    if v.get("revised_step"):
                        steps = steps[:k - 1] + [v["revised_step"]] + steps[k:]
                    start = k - 1
                    fix = {"suggestion": v["suggestion"], "query": query}
                    self.log.event("l2_step_repair", step=k, revised=bool(v.get("revised_step")), **meta)
                else:
                    context = P.CORRECTION_FMT.format(query=query, suggestion=v["suggestion"])
        # every attempt was rejected: keep the result of the first attempt
        return QueryResult(first_df, attempts, "max_retries_unverified_first")
