#!/usr/bin/env python
"""Write a small, fully synthetic dataset in the input format of COVER.

  python examples/make_synthetic_data.py --out data --patients 200

Every value is drawn from a random number generator or a fixed template written for this example. Nothing is sampled,
copied or estimated from real patients, and the reference flags are random, so metrics on this dataset have no meaning.
It only serves to check the installation and the input format.
"""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd

CODES = ["I210", "I214", "I200", "I209", "I2088", "I251", "I250", "I252", "I639", "I610", "E119", "J189"]
CAG = ["Coronary anatomy: pLAD {a}% stenosis, mLCX {b}% stenosis, RCA {c}% stenosis."]
CCTA = ["Coronary CT angiography: {a} stenosis in proximal LAD. {b} stenosis in RCA. LM patent."]
GRADE = ["no", "minimal", "mild", "moderate", "severe"]
EMERGENCY, INPATIENT, OUTPATIENT = "VISIT_TYPE_EMERGENCY", "VISIT_TYPE_INPATIENT", "VISIT_TYPE_OUTPATIENT"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default="data")
    ap.add_argument("--patients", type=int, default=200)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()
    rng, out = np.random.default_rng(a.seed), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    day = lambda d: d.strftime("%Y-%m-%d")      # noqa: E731
    num = lambda d: int(d.strftime("%Y%m%d"))   # noqa: E731
    T = {k: [] for k in ("dx", "lab", "med", "bp", "stroke", "statin", "cag", "ccta", "pci", "cabg", "ref")}
    for i in range(a.patients):
        pid = f"SYN{i:05d}"
        first = pd.Timestamp("2005-01-01") + pd.Timedelta(days=int(rng.integers(0, 4000)))
        code = str(rng.choice(CODES[:8]))
        visit, kind = first, str(rng.choice([EMERGENCY, INPATIENT, OUTPATIENT], p=[.3, .5, .2]))
        for v in range(int(rng.integers(1, 4))):
            leave = visit + pd.Timedelta(days=int(rng.integers(1, 8)) if kind == INPATIENT else 0)
            for c in dict.fromkeys([code, str(rng.choice(CODES))]):   # ordered, duplicates removed
                T["dx"].append((pid, day(first), day(visit), day(leave), kind, c))
            exam = visit + pd.Timedelta(days=int(rng.integers(0, 4)))
            if rng.random() < .6:
                T["cag"].append((pid, day(visit), day(exam), CAG[0].format(**dict(zip("abc", rng.integers(0, 10, 3) * 10)))))
            if rng.random() < .3:
                T["ccta"].append((pid, day(visit), day(exam), CCTA[0].format(a=rng.choice(GRADE), b=rng.choice(GRADE))))
            if rng.random() < .3:
                T["pci"].append((pid, day(visit), day(exam), "PCI performed. Stent implanted in LAD."))
            if rng.random() < .05:
                T["cabg"].append((pid, f"{day(exam)} 09:00:00", "CABG_PROCEDURE_CODE", "Coronary artery bypass grafting"))
            if kind == EMERGENCY and rng.random() < .7:
                visit, kind = leave, INPATIENT
            else:
                visit, kind = leave + pd.Timedelta(days=int(rng.integers(20, 400))), str(rng.choice([EMERGENCY, INPATIENT, OUTPATIENT]))
        for d in (int(rng.integers(-60, 3)), int(rng.integers(20, 100))):
            t = first + pd.Timedelta(days=d)
            for tc, name, lo, hi in (("LDLC_TEST_CODE", "LDLC_TEST_NAME", 40, 200),
                                     ("TOTAL_CHOLESTEROL_TEST_CODE", "TOTAL_CHOLESTEROL_TEST_NAME", 100, 300),
                                     ("HDL_TEST_CODE", "HDL_TEST_NAME", 25, 90),
                                     ("TRIGLYCERIDE_TEST_CODE", "TRIGLYCERIDE_TEST_NAME", 40, 300)):
                if rng.random() < .8:
                    x = float(rng.integers(lo, hi))
                    T["lab"].append((pid, num(t), "09:00", tc, name, x, str(x), "mg/dL"))
        for _ in range(3):
            t = first + pd.Timedelta(days=int(rng.integers(-40, 80)))
            T["bp"].append((pid, num(t), int(rng.integers(90, 200)), int(rng.integers(50, 120))))
        if rng.random() < .75:
            for _ in range(int(rng.integers(1, 4))):
                t = first + pd.Timedelta(days=int(rng.integers(-90, 120)))
                row = (pid, day(t), f"{day(t)} 10:00:00", "STATIN_ORDER_CODE", int(rng.choice([7, 14, 28, 56])))
                T["statin"].append(row); T["med"].append(row)
        if rng.random() < .15:
            T["stroke"].append((pid, day(first - pd.Timedelta(days=int(rng.integers(-30, 400)))),
                                str(rng.choice(["old lacunar stroke", "small vessel disease", "embolic infarction"]))))
        g = int(rng.integers(0, 3))
        T["ref"].append((pid, int(g == 0), 0, int(g == 0), int(g == 1), int(g == 2), *rng.integers(0, 2, 2),
                         *(rng.random(6) < .1).astype(int)))
    P = "PATIENT_ID_COLUMN"
    exam = [P, "VISIT_DATE_COLUMN", "EXAM_DATE_COLUMN", "REPORT_TEXT_COLUMN"]
    dx = [P, "FIRST_DIAGNOSIS_DATE_COLUMN", "VISIT_DATE_COLUMN", "DISCHARGE_DATE_COLUMN", "VISIT_TYPE_COLUMN", "DIAGNOSIS_CODE_COLUMN"]
    med = [P, "ORDER_DATE_COLUMN", "ORDER_ENTRY_TIME_COLUMN", "ORDER_CODE_COLUMN", "DAYS_SUPPLY_COLUMN"]
    files = {
        "diagnosis_records": ("dx", dx), "diagnosis_records_full": ("dx", dx),
        "laboratory": ("lab", [P, "LAB_DATE_COLUMN", "LAB_TIME_COLUMN", "TEST_CODE_COLUMN", "TEST_NAME_COLUMN", "RESULT_NUMERIC_COLUMN", "RESULT_DISPLAY_COLUMN", "UNIT_COLUMN"]),
        "medication": ("med", med), "statin_prescriptions": ("statin", med),
        "blood_pressure": ("bp", [P, "VISIT_DATE_COLUMN", "SBP_COLUMN", "DBP_COLUMN"]),
        "stroke_records": ("stroke", [P, "STROKE_RECORD_DATE_COLUMN", "RECORD_TEXT_COLUMN"]),
        "cag_reports": ("cag", exam), "ccta_reports": ("ccta", exam), "pci_reports": ("pci", exam),
        "cabg_records": ("cabg", [P, "PROCEDURE_START_COLUMN", "PROCEDURE_CODE_COLUMN", "PROCEDURE_NAME_COLUMN"]),
        "reference_cohort": ("ref", [P, "SUBGROUP_1", "SUBGROUP_2", "COMBINED_SUBGROUP_1", "SUBGROUP_3", "SUBGROUP_4",
                                     "INCLUSION_1", "INCLUSION_2", "EXCLUSION_1", "EXCLUSION_2",
                                     "EXCLUSION_3", "EXCLUSION_4", "EXCLUSION_5", "EXCLUSION_6"]),
    }
    for name, (k, cols) in files.items():
        pd.DataFrame(T[k], columns=cols).to_csv(out / f"{name}.csv", index=False)
    print(f"wrote {len(files)} synthetic tables for {a.patients} patients to {out}/")


if __name__ == "__main__":
    main()
