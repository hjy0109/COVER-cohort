#!/usr/bin/env python
"""Mean and SD of the evaluation over repeated runs:  python evaluation/aggregate_runs.py runs/glm_r1 runs/glm_r2 runs/glm_r3"""
import json
import sys
from pathlib import Path

import numpy as np


def main(dirs):
    ev = [json.loads((Path(d) / "summary.json").read_text(encoding="utf-8"))["evaluation"] for d in dirs]
    groups = [("subgroup", k, [e["subgroups"][k] for e in ev]) for k in ev[0]["subgroups"]]
    groups += [("exclusion", k, [e["exclusion_criteria"][k] for e in ev]) for k in ev[0]["exclusion_criteria"]]
    groups += [("final", "final_cohort", [e["final_cohort"] for e in ev])]
    print(f"{'group':<10} {'target':<18} " + " ".join(f"{m:>15}" for m in ("precision", "recall", "F1", "accuracy")))
    for g, k, runs in groups:
        cells = []
        for m in ("precision", "recall", "F1", "accuracy"):
            v = np.array([r[m] for r in runs])
            cells.append(f"{v.mean():.3f} ± {v.std(ddof=1) if len(v) > 1 else 0:.3f}")
        print(f"{g:<10} {k:<18} " + " ".join(f"{c:>15}" for c in cells))


if __name__ == "__main__":
    main(sys.argv[1:] or sys.exit(__doc__))
