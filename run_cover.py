#!/usr/bin/env python
"""Run COVER or a baseline end to end and evaluate it.

  python run_cover.py --run-id glm_r1 --backend glm
  python run_cover.py --run-id gptoss_r1 --backend gptoss --model-profile gptoss20b
  python run_cover.py --run-id glm_dinsql_r1 --backend glm --method dinsql
  python run_cover.py --run-id glm_noL2_r1 --backend glm --ablation no_definition_verification

Re-running the same --run-id resumes: finished LLM calls are replayed from the run's log.
"""
import argparse
import json
import sys
from pathlib import Path

import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from baselines import BASELINES  # noqa: E402
from evaluation.metrics import evaluate_run, summarize_run  # noqa: E402
from cover.llm import LLMClient  # noqa: E402
from cover.notes import EmbeddingStore, NotesEngine  # noqa: E402
from cover.pipeline import ABLATIONS, KEY, run_exclusion, run_subgroup  # noqa: E402
from cover.runlog import RunLog  # noqa: E402

# Model adaptation (configs/model_profiles.yaml). GLM-5.3-Flash was run without a profile; gpt-oss-20b was run with
# "gptoss20b" for COVER and for every baseline (each method uses the switches that apply to it).
MODEL_PROFILES = yaml.safe_load((ROOT / "configs/model_profiles.yaml").read_text(encoding="utf-8"))


def run(cfg: dict, run_id: str, backend: str, ablation: str = "full", stages=("subgroup", "exclusion", "evaluate"),
        llm=None, embedder=None) -> dict:
    """llm / embedder: optional replacements for the LLM client and the embedding store (used by the tests)."""
    run_dir = Path(cfg["runs_root"]) / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "config.yaml").write_text(yaml.safe_dump({**cfg, "backend": backend, "ablation": ablation},
                                                        allow_unicode=True), encoding="utf-8")
    ev = run_dir / "events.jsonl"
    if ev.exists():   # resumed run: the summary counts only the complete pass
        ev.rename(run_dir / f"events_interrupted_{len(list(run_dir.glob('events_interrupted_*.jsonl')))}.jsonl")
    log = RunLog(run_dir)
    adapt = cfg.get("adapt") or {}
    if llm is None:
        llm = LLMClient(cfg["backends"][backend], run_dir)
    llm.harmony_clean = bool(adapt.get("harmony_clean", False))
    llm.reasoning_extra_tokens = int(adapt.get("reasoning_extra_tokens", 0))
    nc = cfg["notes"]
    emb = embedder or EmbeddingStore(Path(nc["embedding_cache"]), nc["embedding_model"], nc["embedding_device"],
                                     nc["embedding_batch_size"])

    def notes_factory(sources):
        # the baselines have no clinical-text path
        return NotesEngine(llm, log, sources, nc, KEY, emb, run_dir) if cfg.get("method", "cover") == "cover" else None

    entry = None
    if "subgroup" in stages:
        entry = run_subgroup(cfg, llm, log, notes_factory, run_dir, ablation)
    if "exclusion" in stages:
        if entry is None:
            entry = pd.read_csv(run_dir / "entry_subgroup.csv", dtype={KEY: str},
                                parse_dates=["ENTRY_DATE_COLUMN", "ENTRY_DISCHARGE_DATE_COLUMN"])
        run_exclusion(cfg, llm, log, run_dir, ablation, entry)
    summary = summarize_run(run_dir)
    if "evaluate" in stages and cfg["evaluation"].get("reference"):
        summary["evaluation"] = evaluate_run(run_dir, Path(cfg["evaluation"]["reference"]))
    (run_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=str),
                                          encoding="utf-8")
    return summary


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=str(ROOT / "configs/default.yaml"))
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--backend", default="glm", help="a key of `backends` in the configuration")
    ap.add_argument("--method", default="cover", choices=["cover", *BASELINES])
    ap.add_argument("--ablation", default="full", choices=list(ABLATIONS), help="COVER only")
    ap.add_argument("--model-profile", default=None, choices=list(MODEL_PROFILES))
    ap.add_argument("--stages", default="subgroup,exclusion,evaluate")
    ap.add_argument("--embedding-device", default=None, help="overrides notes.embedding_device (cuda / cpu)")
    args = ap.parse_args()
    cfg = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    cfg["method"] = args.method
    if args.model_profile:
        cfg["adapt"] = MODEL_PROFILES[args.model_profile]
    if args.embedding_device:
        cfg["notes"]["embedding_device"] = args.embedding_device
    summary = run(cfg, args.run_id, args.backend, args.ablation, args.stages.split(","))
    print(json.dumps({k: summary[k] for k in ("l2_verdicts", "l1_repairs_total", "llm_calls_total", "tokens_total")}))
    if "evaluation" in summary:
        print(json.dumps(summary["evaluation"]["final_cohort"], indent=2))


if __name__ == "__main__":
    main()
