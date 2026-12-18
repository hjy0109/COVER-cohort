"""Run directory and structured event log.

Each run writes to <runs_root>/<run_id>/:
  config.yaml      resolved configuration
  llm_calls.jsonl  every LLM call with messages and response
  events.jsonl     decomposition, routing, L1 attempts, L2 verdicts, clinical-text statistics
  *.csv            stage outputs
  summary.json     verification events, timings, token usage, evaluation

With real EHR data these files contain patient identifiers and report text. Never publish a run directory.
"""
from __future__ import annotations

import datetime as _dt
import json
import threading
import time
from pathlib import Path


class RunLog:
    def __init__(self, run_dir: Path):
        self.dir = Path(run_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / "events.jsonl"
        self.lock = threading.Lock()
        self.t0 = time.time()

    def event(self, kind: str, **fields):
        rec = {"utc": _dt.datetime.utcnow().isoformat(timespec="seconds"),
               "elapsed_s": round(time.time() - self.t0, 1), "kind": kind, **fields}
        with self.lock, self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
        if kind in ("stage_start", "stage_end", "query_start", "query_end", "l2_verdict",
                    "l1_attempt", "step_route", "notes_progress", "warning"):
            short = {k: v for k, v in fields.items() if k not in ("code", "trace", "messages")}
            print(f"[{kind}] {json.dumps(short, ensure_ascii=False, default=str)[:400]}", flush=True)

    def events(self):
        if not self.path.exists():
            return []
        return [json.loads(l) for l in self.path.open(encoding="utf-8")]
