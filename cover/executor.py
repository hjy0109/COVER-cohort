"""Execute LLM-generated pandas code for one step.

- every execution gets a fresh namespace, so no variable leaks between steps or queries;
- runtime exceptions are returned as an error message for execution verification;
- `result_df` must be assigned; otherwise the execution has failed.

WARNING: the code runs in-process without a sandbox. Run COVER only in an isolated environment.
"""
from __future__ import annotations

import traceback

import numpy as np
import pandas as pd


class ExecResult:
    def __init__(self, df=None, error: str | None = None):
        self.df = df
        self.error = error

    @property
    def ok(self):
        return self.error is None


# Index-alignment guard. Combining two Series with different indexes makes pandas align them by label: unmatched
# rows become NaN/False and a condition silently disappears. The guard turns this into an error that L1 repairs.
ALIGN_MSG = ("Index alignment error: a logical operation (&, |, ^) combined two pandas Series with different indexes, "
             "which pandas aligns by label (non-matching rows become NaN/False and a condition is silently lost). "
             "Put per-patient values onto the cohort rows with .map() (e.g. cohort[key].map(series_by_key)) or use "
             ".to_numpy() so that every mask has the cohort's own index.")
_OPS = ("__and__", "__or__", "__xor__", "__rand__", "__ror__", "__rxor__")


class _AlignGuard:
    def __enter__(self):
        self.saved = {op: getattr(pd.Series, op) for op in _OPS}
        for op, f in self.saved.items():
            def guarded(a, b, _f=f):
                if isinstance(b, pd.Series) and not a.index.equals(b.index):
                    raise ValueError(ALIGN_MSG)
                return _f(a, b)
            setattr(pd.Series, op, guarded)
        return self

    def __exit__(self, *exc):
        for op, f in self.saved.items():
            setattr(pd.Series, op, f)
        return False


class ExecTimeout(Exception):
    pass


class _Alarm:
    """Raise ExecTimeout when the generated code runs longer than `seconds` (0 = no limit; main thread only)."""
    def __init__(self, seconds: int):
        import threading
        self.s = int(seconds or 0) if threading.current_thread() is threading.main_thread() else 0

    def __enter__(self):
        if self.s > 0:
            import signal
            def _h(signum, frame):
                raise ExecTimeout(f"generated code ran longer than {self.s} s (likely a row explosion from a join); "
                                  "reduce each event table to the needed rows/ids before combining")
            self.prev = signal.signal(signal.SIGALRM, _h)
            signal.alarm(self.s)
        return self

    def __exit__(self, *exc):
        if self.s > 0:
            import signal
            signal.alarm(0)
            signal.signal(signal.SIGALRM, self.prev)
        return False


def _generated_line(e: BaseException, code: str) -> str:
    """Line of the generated code where the exception was raised (deepest '<generated>' frame)."""
    tb, line = e.__traceback__, None
    while tb is not None:
        if tb.tb_frame.f_code.co_filename == "<generated>":
            line = tb.tb_lineno
        tb = tb.tb_next
    if line is None:
        return ""
    src = code.splitlines()
    return f" [raised at line {line} of the generated code: {src[line - 1].strip()[:300] if 0 < line <= len(src) else '?'}]"


def run_code(code: str, frames: dict[str, pd.DataFrame], key_col: str, align_guard: bool = False,
             timeout_s: int = 0, error_line: bool = False) -> ExecResult:
    ns = {"pd": pd, "np": np, **frames,
          "COLS_BY_DF": {k: list(v.columns) for k, v in frames.items()}}
    try:
        with _Alarm(timeout_s):
            if align_guard:
                with _AlignGuard():
                    exec(compile(code, "<generated>", "exec"), ns, ns)
            else:
                exec(compile(code, "<generated>", "exec"), ns, ns)
    except Exception as e:
        tb = traceback.format_exception_only(type(e), e)
        msg = "Runtime Error during execution: " + "".join(tb).strip()[:1500]
        if error_line:
            msg += _generated_line(e, code)
        return ExecResult(None, msg)
    res = ns.get("result_df")
    if res is None:
        return ExecResult(None, "Result is not a DataFrame. The code did not assign `result_df`.")
    if isinstance(res, pd.Series):
        res = res.to_frame()
    if not isinstance(res, pd.DataFrame):
        return ExecResult(None, f"Result is not a DataFrame (got {type(res).__name__}).")
    if key_col not in res.columns:
        return ExecResult(res, f"CRITICAL: The final `result_df` is missing the key column '{key_col}'. "
                               f"You MUST include '{key_col}' in the result.")
    return ExecResult(res, None)
