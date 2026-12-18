"""EHRAgent, zero-shot: empty memory bank, no memory update, at most 10 steps."""
import ast
import math
import re
import traceback
from datetime import datetime

import numpy as np
import pandas as pd
from dateutil.relativedelta import relativedelta

from cover.executor import _Alarm
from prompts import baseline_prompts as BP
from prompts.cover_prompts import ERROR_HINTS

from .base import BaselineBase


class EHRAgent(BaselineBase):
    """EHRAgent, zero-shot: empty memory bank, no memory update."""
    method = "ehragent"
    max_steps = 10
    def _tool_text(self) -> str:
        return BP.ehragent_tool_text(self.key, self.frames.keys(), self.row_level)

    def _rules(self):
        return BP.ehragent_rules(self.key, self.row_level, bool(self.adapt.get("pandas_idioms")), bool(self.adapt.get("sql_idioms")))

    def _tools(self):
        frames = self.frames

        def LoadDB(DBNAME):
            if DBNAME not in frames:
                raise KeyError(f"Unknown DBNAME: {DBNAME}. Available: {list(frames.keys())}")
            return frames[DBNAME].copy()

        def _coerce(series, value):
            s_dt = pd.to_datetime(series, errors="coerce")
            try:
                v_dt = pd.to_datetime(value)
                if s_dt.notna().sum() > 0:
                    return s_dt, v_dt
            except Exception:
                pass
            s_num = pd.to_numeric(series, errors="coerce")
            try:
                v_num = float(value)
                if s_num.notna().sum() > 0:
                    return s_num, v_num
            except Exception:
                pass
            return series.astype(str), str(value)

        def _cond(df, cond):
            cond = cond.strip()
            if "," in cond:
                left, right = cond.split(",", 1)
                if left.strip() in frames:
                    cond = right.strip()
            m = re.match(r"^\s*([^\s<>!=]+)\s*(<=|>=|!=|=|<|>)\s*(.+?)\s*$", cond)
            if not m:
                raise ValueError(f"Unsupported condition: {cond}")
            col, op, raw = m.group(1), m.group(2), m.group(3).strip().strip('"').strip("'")
            if col not in df.columns:
                raise KeyError(f"Column '{col}' not found in DataFrame columns: {list(df.columns)}")
            s, v = _coerce(df[col], raw)
            return {"=": s == v, "!=": s != v, "<": s < v, ">": s > v, "<=": s <= v, ">=": s >= v}[op]

        def FilterDB(DATABASE, CONDITIONS):
            if not isinstance(DATABASE, pd.DataFrame):
                raise TypeError("DATABASE must be a pandas DataFrame")
            conds = [c.strip() for c in re.split(r"\s*(?:&&|\bAND\b)\s*", CONDITIONS, flags=re.I) if c.strip()]
            mask = pd.Series(True, index=DATABASE.index)
            for c in conds:
                mask = mask & _cond(DATABASE, c)
            return DATABASE.loc[mask].copy()

        def GetValue(DATABASE, ARGUMENT):
            if not isinstance(DATABASE, pd.DataFrame):
                raise TypeError("DATABASE must be a pandas DataFrame")
            col, op = ([x.strip() for x in ARGUMENT.split(",", 1)] if "," in ARGUMENT else (ARGUMENT.strip(), None))
            if col not in DATABASE.columns:
                raise KeyError(f"Column '{col}' not found in DataFrame columns: {list(DATABASE.columns)}")
            s = DATABASE[col]
            if op is None:
                vals = s.dropna().tolist()
                return [] if not vals else (vals[0] if len(vals) == 1 else vals)
            op = op.lower()
            if op == "sum":
                return pd.to_numeric(s, errors="coerce").sum()
            if op in ("max", "min"):
                return getattr(s, op)()
            if op == "count":
                return int(s.count())
            if op == "nunique":
                return int(s.nunique(dropna=True))
            if op in ("first", "last"):
                vals = s.dropna().tolist()
                return (vals[0] if op == "first" else vals[-1]) if vals else None
            raise ValueError(f"Unsupported GetValue operation: {op}")

        def SQLInterpreter(SQL):
            out = self._sql(SQL)
            if out.shape == (1, 1):
                return out.iloc[0, 0]
            if out.shape[1] == 1:
                return out.iloc[:, 0].tolist()
            return out

        def Calendar(DURATION):
            s = DURATION.strip().lower()
            today = pd.Timestamp.today().normalize()
            if s in {"today", "0 day", "0 days"}:
                return today.strftime("%Y-%m-%d")
            sign = -1 if ("ago" in s or s.startswith("-")) else 1
            s = s.replace("ago", "").strip().lstrip("+-").strip()
            m = re.match(r"(\d+)\s*(year|years|month|months|day|days|week|weeks)", s)
            if not m:
                raise ValueError(f"Unsupported duration: {DURATION}")
            n, unit = int(m.group(1)), m.group(2)
            kw = "years" if "year" in unit else "months" if "month" in unit else "weeks" if "week" in unit else "days"
            return (today + relativedelta(**{kw: sign * n})).strftime("%Y-%m-%d")

        def Calculate(FORMULA):
            return eval(FORMULA, {"__builtins__": {}, "abs": abs, "min": min, "max": max, "sum": sum, "len": len,
                                  "round": round, "math": math, "np": np}, {})

        return {"LoadDB": LoadDB, "FilterDB": FilterDB, "GetValue": GetValue, "SQLInterpreter": SQLInterpreter,
                "Calendar": Calendar, "Calculate": Calculate}

    def _execute(self, code):
        g = {"__builtins__": __builtins__, "pd": pd, "np": np, "datetime": datetime, "answer": None, **self._tools()}
        try:
            with _Alarm(self.adapt.get("exec_timeout_s", 0)):
                exec(code, g)
            if g.get("answer") is None:
                return {"ok": False, "error_type": "AnswerError",
                        "error_message": "Please save the final answer in the variable `answer`.",
                        "error_line": "", "traceback": "", "answer": None}
            return {"ok": True, "answer": g["answer"]}
        except Exception as e:
            tb = traceback.TracebackException.from_exception(e)
            stack = list(tb.stack)
            msg = str(e)
            if self.adapt.get("error_hints"):
                hints = [h for pat, h in ERROR_HINTS if pat in f"{e.__class__.__name__}: {msg}"]
                msg = " ".join([msg] + hints)
            return {"ok": False, "error_type": e.__class__.__name__, "error_message": msg,
                    "error_line": (stack[-1].line or "") if stack else "", "traceback": "".join(tb.format()), "answer": None}

    @staticmethod
    def _code(text):
        m = re.search(r"```python\s*(.*?)```", text, flags=re.S | re.I) or re.search(r"```\s*(.*?)```", text, flags=re.S)
        return (m.group(1) if m else text).strip()

    def _normalize(self, answer):
        if isinstance(answer, pd.DataFrame):
            if self.key in answer.columns:
                return answer
            raise ValueError(f"Returned DataFrame must contain column `{self.key}`.")
        if isinstance(answer, pd.Series):
            return answer.dropna().tolist()
        if isinstance(answer, (set, tuple, list, np.ndarray)):
            return [x for x in list(answer) if pd.notna(x)]
        if isinstance(answer, str):
            s = answer.strip()
            try:
                v = ast.literal_eval(s)
                if isinstance(v, (list, tuple, set)):
                    return [x for x in list(v) if pd.notna(x)]
            except Exception:
                pass
            return [x.strip() for x in s.split(",") if x.strip()] if "," in s else ([s] if s else [])
        raise ValueError("Unrecognized `answer` format for cohort selection.")
    def run(self, query):
        md, cat, tools = self.metadoc, self._catalog(), self._tool_text()
        common, schema_rules, repair_rules = self._rules()
        k = self.key
        knowledge_prompt = BP.ehragent_knowledge_prompt(md, cat, k, query)
        knowledge = self._text("You are a clinical database reasoning assistant.", knowledge_prompt, "knowledge")
        examples = ""
        gen_prompt = BP.ehragent_gen_prompt(md, tools, common, schema_rules, examples, knowledge, query)
        code = self._code(self._text("You are EHRAgent, a clinical coding agent that writes executable Python code.",
                                     gen_prompt, "code"))
        history = []
        for step in range(self.max_steps):
            ex = self._execute(code)
            history.append({"step": step + 1, "ok": ex["ok"], "error": None if ex["ok"] else
                            f"{ex['error_type']}: {ex['error_message']}"[:800]})
            if ex["ok"]:
                try:
                    return self._normalize(ex["answer"]), {"code": code, "history": history}
                except ValueError as e:
                    return None, {"code": code, "history": history, "error": str(e)}
            error_info = (f"Error Type: {ex.get('error_type', '')}\nError Message: {ex.get('error_message', '')}\n"
                          f"Error Line: {ex.get('error_line', '')}\nTraceback:\n{ex.get('traceback', '')}").strip()
            cause = self._text("You are a debugging assistant that identifies the most probable root cause of code execution errors.",
                               f"Given a question:\n{query}\n\nThe user has written code with the following functions:\n{tools}\n\n"
                               f"The code is as follows:\n{code}\n\nThe execution result is:\n{error_info}\n\n"
                               "Please check the code and point out the most possible reason to the error.", "rubber_duck", step=step)
            repair_prompt = BP.ehragent_repair_prompt(md, tools, common, repair_rules, knowledge, examples, query, code,
                                                      error_info, cause)
            new_code = self._code(self._text("You are EHRAgent, a clinical coding agent that must repair code using error tracing.",
                                             repair_prompt, "repair", step=step))
            if new_code.strip() == code.strip():
                break
            code = new_code
        return None, {"code": code, "history": history}
