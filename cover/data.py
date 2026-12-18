"""Data loading and deterministic preprocessing.

Input files and columns are described in README.md (Input data). Every table and column name is a placeholder, and so
are the visit-type values and the laboratory test names. Source files are only read. Two parts of the study's
operational definition are implemented here and not by the LLM: the emergency-to-admission merge of diagnosis records
and the baseline / follow-up LDL-C windows.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

KEY = "PATIENT_ID_COLUMN"

# Values of VISIT_TYPE_COLUMN, and the value given to a merged emergency visit plus admission. Their alphabetical order
# (emergency < merged < inpatient < outpatient) is used: when two records of a patient share the visit and discharge
# dates, the entry visit is the first in this order (build_entry_cohort). Keep this order when mapping your own codes.
VISIT_EMERGENCY = "VISIT_TYPE_EMERGENCY"
VISIT_INPATIENT = "VISIT_TYPE_INPATIENT"
VISIT_EMERGENCY_INPATIENT = "VISIT_TYPE_EMERGENCY_INPATIENT"


def _p(root: Path, rel: str) -> Path:
    return (Path(root) / rel).resolve()


def table_name(source: str) -> str:
    """Dataframe name of a report source given in the configuration (cag -> CAG_TABLE)."""
    return f"{source.upper()}_TABLE"


def load_reports(root: Path, files: dict, keep_visit_date: bool = False) -> dict[str, pd.DataFrame]:
    """CAG / CCTA / PCI report tables -> {<SOURCE>_TABLE: DataFrame[PATIENT_ID_COLUMN, <SOURCE>_EXAM_DATE_COLUMN,
    <SOURCE>_REPORT_TEXT_COLUMN]}. keep_visit_date: also keep the visit date of the encounter in which the exam was done
    (<SOURCE>_VISIT_DATE_COLUMN)."""
    out = {}
    for name, rel in files.items():
        df = pd.read_csv(_p(root, rel), low_memory=False)
        df[KEY] = df[KEY].astype(str)
        cols = [KEY, "EXAM_DATE_COLUMN", "REPORT_TEXT_COLUMN"] + (["VISIT_DATE_COLUMN"] if keep_visit_date else [])
        df = df[cols].drop_duplicates()
        df["EXAM_DATE_COLUMN"] = pd.to_datetime(df["EXAM_DATE_COLUMN"], errors="coerce")
        p = name.upper()
        ren = {"EXAM_DATE_COLUMN": f"{p}_EXAM_DATE_COLUMN", "REPORT_TEXT_COLUMN": f"{p}_REPORT_TEXT_COLUMN"}
        if keep_visit_date:
            df["VISIT_DATE_COLUMN"] = pd.to_datetime(df["VISIT_DATE_COLUMN"].astype(str).str.replace("-", "", regex=False),
                                                     format="%Y%m%d", errors="coerce")
            ren["VISIT_DATE_COLUMN"] = f"{p}_VISIT_DATE_COLUMN"
        out[table_name(name)] = df.rename(columns=ren)
    return out


def load_subgroup_frames(root: Path, cfg: dict) -> dict[str, pd.DataFrame]:
    diagnosis = pd.read_csv(_p(root, cfg["diagnosis_records"]), low_memory=False)
    diagnosis[KEY] = diagnosis[KEY].astype(str)
    for c in ("FIRST_DIAGNOSIS_DATE_COLUMN", "VISIT_DATE_COLUMN", "DISCHARGE_DATE_COLUMN"):
        diagnosis[c] = pd.to_datetime(diagnosis[c], errors="coerce")
    diagnosis["VISIT_TYPE_COLUMN"] = diagnosis["VISIT_TYPE_COLUMN"].astype(str)
    frames = {"COHORT_TABLE": diagnosis}
    frames.update(load_reports(root, cfg["reports"], keep_visit_date=True))
    frames["CABG_TABLE"] = load_cabg(root, cfg["cabg"])
    return frames


# Emergency-to-admission merge. Within one diagnosis-code family and one patient, an emergency visit followed by an
# admission that starts on its discharge date becomes one record with the admission's discharge date.
CODE_FAMILIES = {
    "CODE_FAMILY_1": {"pattern": r"I21|I22|I23", "sort": False},
    "CODE_FAMILY_2": {"pattern": r"I200|I208|I209|I24|I25", "sort": True, "not_exact": ["I250", "I251", "I256", "I257"],
                      "drop_duplicates": True},
    "CODE_FAMILY_3": {"pattern": r"I250|I251|I256", "sort": False},
}
REVASCULARIZATION_FAMILY = "CODE_FAMILY_4"   # candidate rows from PCI and CABG, see cr_family_rows
CODE_FAMILY_OF_QUERY = {"SUBGROUP_1": "CODE_FAMILY_1", "SUBGROUP_2": "CODE_FAMILY_2", "SUBGROUP_3": "CODE_FAMILY_2",
                        "SUBGROUP_4": "CODE_FAMILY_3", "SUBGROUP_5": REVASCULARIZATION_FAMILY}


def merge_emergency_admission(df: pd.DataFrame, sort: bool = False) -> pd.DataFrame:
    """Rows of one code family with the emergency-to-admission merge applied (MERGED_VISIT_TYPE_COLUMN)."""
    d = df.sort_values([KEY, "FIRST_DIAGNOSIS_DATE_COLUMN", "VISIT_DATE_COLUMN", "DISCHARGE_DATE_COLUMN"], kind="stable") if sort else df
    d = d.copy()
    g = d.groupby(KEY, sort=False)
    nxt_in, nxt_out, nxt_type = g["VISIT_DATE_COLUMN"].shift(-1), g["DISCHARGE_DATE_COLUMN"].shift(-1), g["VISIT_TYPE_COLUMN"].shift(-1)
    hit = (d["DISCHARGE_DATE_COLUMN"] == nxt_in) & (d["VISIT_TYPE_COLUMN"] == VISIT_EMERGENCY) & (nxt_type == VISIT_INPATIENT)
    drop = hit.groupby(d[KEY], sort=False).shift(1, fill_value=False).astype(bool)
    d["MERGED_VISIT_TYPE_COLUMN"] = d["VISIT_TYPE_COLUMN"].where(~hit, VISIT_EMERGENCY_INPATIENT)
    d.loc[hit, "DISCHARGE_DATE_COLUMN"] = nxt_out[hit]
    return d[~drop]


def diagnosis_table_for(diagnosis: pd.DataFrame, family: str) -> pd.DataFrame:
    """Diagnosis table seen by one subgroup query: the family's rows replaced by their merged version."""
    f = CODE_FAMILIES[family]
    code = diagnosis["DIAGNOSIS_CODE_COLUMN"].astype(str)
    inf = code.str.contains(f["pattern"], regex=True) & ~code.isin(f.get("not_exact", []))
    fam = diagnosis[inf].drop_duplicates() if f.get("drop_duplicates") else diagnosis[inf]
    merged = merge_emergency_admission(fam, sort=f["sort"])
    rest = diagnosis[~inf].assign(MERGED_VISIT_TYPE_COLUMN=diagnosis.loc[~inf, "VISIT_TYPE_COLUMN"])
    return pd.concat([merged, rest], axis=0)


def load_cabg(root: Path, rel: str) -> pd.DataFrame:
    c = pd.read_csv(_p(root, rel), low_memory=False)
    c[KEY] = c[KEY].astype(str)
    c = c[[KEY, "PROCEDURE_START_COLUMN", "PROCEDURE_CODE_COLUMN", "PROCEDURE_NAME_COLUMN"]].drop_duplicates()
    c["PROCEDURE_START_COLUMN"] = pd.to_datetime(c["PROCEDURE_START_COLUMN"], errors="coerce")
    return c.rename(columns={"PROCEDURE_START_COLUMN": "CABG_PROCEDURE_START_COLUMN",
                             "PROCEDURE_CODE_COLUMN": "CABG_PROCEDURE_CODE_COLUMN",
                             "PROCEDURE_NAME_COLUMN": "CABG_PROCEDURE_NAME_COLUMN"})


def cr_family_rows(diagnosis: pd.DataFrame, pci: pd.DataFrame, cabg: pd.DataFrame) -> pd.DataFrame:
    """Candidate rows of the coronary revascularization query: every row with a PCI report from the same visit, and
    every row of a patient with a CABG record. Rows are repeated once per (same-visit PCI, CABG) pair before the
    emergency-to-admission merge, as in the reference procedure."""
    p = pci[pci["PCI_REPORT_TEXT_COLUMN"].notna()][[KEY, "PCI_VISIT_DATE_COLUMN", "PCI_EXAM_DATE_COLUMN", "PCI_REPORT_TEXT_COLUMN"]]
    c = cabg[cabg["CABG_PROCEDURE_CODE_COLUMN"].notna()]
    base = diagnosis.drop_duplicates()
    m = base.merge(p.rename(columns={"PCI_VISIT_DATE_COLUMN": "VISIT_DATE_COLUMN"}), on=[KEY, "VISIT_DATE_COLUMN"], how="left").drop_duplicates()
    m = m[m["PCI_EXAM_DATE_COLUMN"].notna() | m[KEY].isin(set(c[KEY]))]
    m = m.merge(c, on=KEY, how="left").drop_duplicates()
    m = m[m["PCI_EXAM_DATE_COLUMN"].notna() | m["CABG_PROCEDURE_START_COLUMN"].notna()]
    return m[[KEY, "FIRST_DIAGNOSIS_DATE_COLUMN", "VISIT_DATE_COLUMN", "DISCHARGE_DATE_COLUMN", "VISIT_TYPE_COLUMN", "DIAGNOSIS_CODE_COLUMN"]]


def cr_family_table(diagnosis: pd.DataFrame, pci: pd.DataFrame, cabg: pd.DataFrame) -> pd.DataFrame:
    """Diagnosis table for the coronary revascularization query: merged candidate rows plus all other rows."""
    fam = merge_emergency_admission(cr_family_rows(diagnosis, pci, cabg), sort=True).drop_duplicates()
    cols = [KEY, "FIRST_DIAGNOSIS_DATE_COLUMN", "VISIT_DATE_COLUMN", "DISCHARGE_DATE_COLUMN", "VISIT_TYPE_COLUMN", "DIAGNOSIS_CODE_COLUMN"]
    rest = diagnosis[cols].drop_duplicates()
    rest = rest.merge(fam[cols].drop_duplicates(), on=cols, how="left", indicator=True)
    rest = rest[rest["_merge"] == "left_only"].drop(columns="_merge")
    return pd.concat([fam, rest.assign(MERGED_VISIT_TYPE_COLUMN=rest["VISIT_TYPE_COLUMN"])], axis=0, ignore_index=True)


def report_sources(frames: dict) -> dict:
    """Reports available to the clinical-text path. The evidence window is matched on the exam's visit date."""
    desc = {"CAG": "coronary angiography reports", "CCTA": "coronary CT angiography reports"}
    return {f"{p}_TABLE": {"df": frames[f"{p}_TABLE"], "date_col": f"{p}_EXAM_DATE_COLUMN",
                           "window_col": f"{p}_VISIT_DATE_COLUMN", "text_col": f"{p}_REPORT_TEXT_COLUMN", "label": p,
                           "desc": d + " (time window matched on the visit date of the exam)"}
            for p, d in desc.items()}


# Codes that define the flags of SUBGROUP_2 and SUBGROUP_3 at the entry visit.
SUBGROUP_3_CODES = ["I208", "I2080", "I2088", "I209", "I240", "I241", "I248", "I249", "I252", "I253", "I254", "I255",
                    "I258", "I259"]
SUBGROUP_2_CODES = ["I200"]


def build_entry_cohort(allrows: pd.DataFrame, codes: dict, cfg: dict) -> pd.DataFrame:
    """Entry visit and subgroup flags per patient.

    allrows: rows returned by all subgroup queries. codes: diagnosis codes found by the SUBGROUP_1 and SUBGROUP_4
    queries. The first visit per patient is the entry visit; a flag is set when the entry visit's joined code string
    contains one of the subgroup's codes. COMBINED_SUBGROUP_1 = SUBGROUP_1 or SUBGROUP_2. The final flags are exclusive:
    COMBINED_SUBGROUP_1 > SUBGROUP_3 > SUBGROUP_4."""
    ev = allrows[[KEY, "FIRST_DIAGNOSIS_DATE_COLUMN", "DISCHARGE_DATE_COLUMN", "VISIT_DATE_COLUMN", "MERGED_VISIT_TYPE_COLUMN", "DIAGNOSIS_CODE_COLUMN"]].drop_duplicates()
    for c in ("FIRST_DIAGNOSIS_DATE_COLUMN", "DISCHARGE_DATE_COLUMN", "VISIT_DATE_COLUMN"):
        ev[c] = pd.to_datetime(ev[c], errors="coerce")
    ev = ev[(ev["VISIT_DATE_COLUMN"] <= cfg["entry_visit_max"]) & (ev["DISCHARGE_DATE_COLUMN"] <= cfg["entry_discharge_max"])]
    ev["DIAGNOSIS_CODE_COLUMN"] = ev["DIAGNOSIS_CODE_COLUMN"].astype(str)
    ev["MERGED_VISIT_TYPE_COLUMN"] = ev["MERGED_VISIT_TYPE_COLUMN"].astype(str)
    adm = ev.groupby([KEY, "VISIT_DATE_COLUMN", "DISCHARGE_DATE_COLUMN", "MERGED_VISIT_TYPE_COLUMN"], as_index=False).agg(DIAGNOSIS_CODE_COLUMN=("DIAGNOSIS_CODE_COLUMN", " ".join))
    entry = adm.groupby(KEY, as_index=False).first()   # adm is sorted by visit date, discharge date, visit type

    def flag(lst):
        lst = [c for c in lst if c and c != "nan"]
        if not lst:
            return pd.Series("0", index=entry.index)
        return np.where(entry["DIAGNOSIS_CODE_COLUMN"].str.contains("|".join(lst), regex=True), "1", "0")

    entry["SUBGROUP_1"] = flag(codes.get("SUBGROUP_1", []))
    entry["SUBGROUP_2"] = flag(SUBGROUP_2_CODES)
    entry["SUBGROUP_3"] = flag(SUBGROUP_3_CODES)
    entry["SUBGROUP_4"] = flag(codes.get("SUBGROUP_4", []))
    entry.loc[(entry["SUBGROUP_3"] == "1") & (entry["SUBGROUP_2"] == "1"), "SUBGROUP_3"] = "0"
    entry["COMBINED_SUBGROUP_1"] = np.where((entry["SUBGROUP_1"] == "1") | (entry["SUBGROUP_2"] == "1"), "1", "0")
    f_comb = entry["COMBINED_SUBGROUP_1"] == "1"
    f_3 = (entry["COMBINED_SUBGROUP_1"] == "0") & (entry["SUBGROUP_3"] == "1")
    f_4 = (entry["COMBINED_SUBGROUP_1"] == "0") & (entry["SUBGROUP_3"] == "0") & (entry["SUBGROUP_4"] == "1")
    entry["COMBINED_SUBGROUP_1"] = np.where(f_comb, "1", None)
    entry["SUBGROUP_3"] = np.where(f_3, "1", None)
    entry["SUBGROUP_4"] = np.where(f_4, "1", None)
    entry = entry.rename(columns={"VISIT_DATE_COLUMN": "ENTRY_DATE_COLUMN", "DISCHARGE_DATE_COLUMN": "ENTRY_DISCHARGE_DATE_COLUMN"})
    cols = [KEY, "ENTRY_DATE_COLUMN", "ENTRY_DISCHARGE_DATE_COLUMN", "MERGED_VISIT_TYPE_COLUMN", "DIAGNOSIS_CODE_COLUMN",
            "SUBGROUP_2", "SUBGROUP_1", "COMBINED_SUBGROUP_1", "SUBGROUP_3", "SUBGROUP_4"]
    return entry[cols]


def _ldlc_tables(entry: pd.DataFrame, lab: pd.DataFrame, cfg: dict):
    """Baseline and follow-up LDL-C per patient.

    Measured LDL-C (test code `ldlc_test_code`) plus Friedewald-calculated LDL-C (total cholesterol - HDL-cholesterol -
    triglyceride / 5 on the same day; tests found by the names in `test_names`); the lowest value per day.
    Baseline: closest to admission, from 180 days before admission to discharge. Follow-up (index date): 4 to 12 weeks
    after admission, closest to 8 weeks."""
    names = cfg["test_names"]
    lab = lab[lab[KEY].isin(entry[KEY].unique())]
    lab = lab[lab["LAB_DATE_COLUMN"].notna()].copy()
    lab["LAB_DATE_COLUMN"] = pd.to_datetime(lab["LAB_DATE_COLUMN"].astype(int).astype(str))
    ldlc = lab[(lab["TEST_CODE_COLUMN"] == cfg["ldlc_test_code"]) & (lab["UNIT_COLUMN"] == "mg/dL") & lab["RESULT_NUMERIC_COLUMN"].notna()]
    nm = lab["TEST_NAME_COLUMN"].fillna("")
    total = lab[nm.str.contains(names["total_cholesterol"], case=False, regex=False) & lab["TEST_NAME_COLUMN"].notna()]
    hdl = lab[nm.str.contains(names["hdl_cholesterol"], case=False, regex=False) & lab["TEST_NAME_COLUMN"].notna() & (lab["UNIT_COLUMN"] == "mg/dL")]
    tri = lab[nm.str.contains(names["triglyceride"], case=False, regex=False) & lab["TEST_NAME_COLUMN"].notna()]
    v = "RESULT_NUMERIC_COLUMN"
    ldlc = ldlc[(ldlc[v] >= 10) & (ldlc[v] <= 600)][[KEY, "LAB_DATE_COLUMN", v]].drop_duplicates()
    total = total[(total[v] >= 30) & (total[v] <= 600)][[KEY, "LAB_DATE_COLUMN", v]].drop_duplicates()
    hdl = hdl[(hdl[v] >= 1) & (hdl[v] <= 400) & (hdl["UNIT_COLUMN"] == "mg/dL")][[KEY, "LAB_DATE_COLUMN", v]].drop_duplicates()
    tri = tri[(tri[v] >= 10) & (tri[v] <= 400)][[KEY, "LAB_DATE_COLUMN", v]].drop_duplicates()
    total = total.rename(columns={v: "total_value"})
    hdl = hdl.rename(columns={v: "hdl_value"})
    tri = tri.rename(columns={v: "tri_value"})
    ldlc = ldlc.rename(columns={"LAB_DATE_COLUMN": "LDLC_LAB_DATE_COLUMN", v: "ldlc_value"})

    pls = entry[[KEY]].drop_duplicates()
    calc = pls.merge(total, on=KEY, how="left").merge(hdl, on=[KEY, "LAB_DATE_COLUMN"], how="left") \
              .merge(tri, on=[KEY, "LAB_DATE_COLUMN"], how="left").drop_duplicates()
    calc = calc[calc["total_value"].notna() & calc["hdl_value"].notna() & calc["tri_value"].notna()].copy()
    calc["calc_ldlc"] = calc["total_value"] - calc["hdl_value"] - calc["tri_value"] / 5
    calc["calc_date"] = calc["LAB_DATE_COLUMN"]
    calc = calc[(calc["calc_ldlc"] >= 10) & (calc["calc_ldlc"] <= 600) & calc["calc_ldlc"].notna()]
    calc = calc[[KEY, "calc_date", "calc_ldlc"]].drop_duplicates()

    w = pls.merge(ldlc, on=KEY, how="left").merge(calc, on=KEY, how="left")
    w["day_diff"] = (w["LDLC_LAB_DATE_COLUMN"] - w["calc_date"]).dt.days
    both = w["calc_ldlc"].notna() & w["ldlc_value"].notna()
    w["final_ldlc"] = np.nan
    w["final_ldlc_date"] = pd.NaT
    m = both & (w["day_diff"] != 0)
    w.loc[m, "final_ldlc"] = w.loc[m, "calc_ldlc"]; w.loc[m, "final_ldlc_date"] = w.loc[m, "calc_date"]
    m = both & (w["day_diff"] == 0)
    w.loc[m, "final_ldlc"] = w.loc[m, "ldlc_value"]; w.loc[m, "final_ldlc_date"] = w.loc[m, "LDLC_LAB_DATE_COLUMN"]
    m = w["ldlc_value"].notna() & w["calc_ldlc"].isna()
    w.loc[m, "final_ldlc"] = w.loc[m, "ldlc_value"]; w.loc[m, "final_ldlc_date"] = w.loc[m, "LDLC_LAB_DATE_COLUMN"]
    m = w["ldlc_value"].isna() & w["calc_ldlc"].notna()
    w.loc[m, "final_ldlc"] = w.loc[m, "calc_ldlc"]; w.loc[m, "final_ldlc_date"] = w.loc[m, "calc_date"]
    w["final_ldlc_date"] = pd.to_datetime(w["final_ldlc_date"])
    real = w[[KEY, "final_ldlc", "final_ldlc_date"]].drop_duplicates() \
        .rename(columns={"final_ldlc": "RESULT_VALUE_COLUMN", "final_ldlc_date": "LDLC_LAB_DATE_COLUMN"})
    real = real[real["RESULT_VALUE_COLUMN"].notna()]
    real = pd.concat([real, ldlc.rename(columns={"ldlc_value": "RESULT_VALUE_COLUMN"})], axis=0).drop_duplicates()
    real[KEY] = real[KEY].astype(str)
    real["RESULT_VALUE_COLUMN"] = real["RESULT_VALUE_COLUMN"].astype(float)
    real["rank"] = real.groupby([KEY, "LDLC_LAB_DATE_COLUMN"])["RESULT_VALUE_COLUMN"].rank(method="first", ascending=True)
    ldlc_min = real[real["rank"] == 1][[KEY, "RESULT_VALUE_COLUMN", "LDLC_LAB_DATE_COLUMN"]].drop_duplicates()

    e = entry.drop_duplicates().merge(ldlc_min, on=KEY, how="left").drop_duplicates()
    e = e[e["RESULT_VALUE_COLUMN"].notna()].copy()
    e["days_from_entry"] = (e["LDLC_LAB_DATE_COLUMN"] - e["ENTRY_DATE_COLUMN"]).dt.days
    b = e[(e["days_from_entry"] >= -180) & (e["LDLC_LAB_DATE_COLUMN"] <= e["ENTRY_DISCHARGE_DATE_COLUMN"])].copy()
    b["abs"] = b["days_from_entry"].abs()
    b["rank"] = b.groupby(KEY)["abs"].rank(method="first", ascending=True)
    b = b[b["rank"] == 1].rename(columns={"LDLC_LAB_DATE_COLUMN": "BASE_LAB_DATE_COLUMN", "RESULT_VALUE_COLUMN": "BASE_RESULT_VALUE_COLUMN"})
    df2 = entry.merge(b[[KEY, "BASE_LAB_DATE_COLUMN", "BASE_RESULT_VALUE_COLUMN"]].drop_duplicates(), on=KEY, how="left")
    df2["INCLUSION_1"] = np.where(df2["BASE_LAB_DATE_COLUMN"].notna(), "1", "0")

    r = df2.merge(ldlc_min, on=KEY, how="left")
    r["LDLC_LAB_DATE_COLUMN"] = pd.to_datetime(r["LDLC_LAB_DATE_COLUMN"])
    r["d"] = (r["LDLC_LAB_DATE_COLUMN"] - r["ENTRY_DATE_COLUMN"]).dt.days
    r = r[(r["d"] >= 28) & (r["d"] <= 84)].copy()
    r["w8"] = (r["d"] - 56).abs()
    r = r[r.groupby(KEY)["w8"].rank(method="dense") == 1]
    r = r[r.groupby(KEY)["RESULT_VALUE_COLUMN"].rank(method="dense") == 1]
    r = r[r.groupby(KEY)["d"].rank(method="first") == 1]
    r = r.rename(columns={"LDLC_LAB_DATE_COLUMN": "REASSESS_LAB_DATE_COLUMN", "RESULT_VALUE_COLUMN": "REASSESS_RESULT_VALUE_COLUMN"})
    df3 = df2.merge(r[[KEY, "REASSESS_LAB_DATE_COLUMN", "REASSESS_RESULT_VALUE_COLUMN"]].drop_duplicates(), on=KEY, how="left")
    df3["INCLUSION_2"] = np.where(df3["REASSESS_LAB_DATE_COLUMN"].notna(), "1", "0")
    return df3, ldlc_min


def load_exclusion_frames(root: Path, cfg: dict, entry: pd.DataFrame):
    """Returns (dataframes for the agent, entry cohort with the LDL-C inclusion flags)."""
    entry = entry[[KEY, "ENTRY_DATE_COLUMN", "ENTRY_DISCHARGE_DATE_COLUMN"]].drop_duplicates().copy()
    entry[KEY] = entry[KEY].astype(str)
    entry["ENTRY_DATE_COLUMN"] = pd.to_datetime(entry["ENTRY_DATE_COLUMN"])
    entry["ENTRY_DISCHARGE_DATE_COLUMN"] = pd.to_datetime(entry["ENTRY_DISCHARGE_DATE_COLUMN"])
    pls = entry[[KEY]].drop_duplicates()

    def rd(rel):
        df = pd.read_csv(_p(root, rel), low_memory=False)
        df[KEY] = df[KEY].astype(str)
        return df

    diagnosis = pls.merge(rd(cfg["diagnosis_records_full"]), on=KEY, how="left")
    lab = pls.merge(rd(cfg["lab"]), on=KEY, how="left")
    medication = pls.merge(rd(cfg["medication"]), on=KEY, how="left")
    bp = pls.merge(rd(cfg["blood_pressure"]), on=KEY, how="left")
    bp = bp[bp["VISIT_DATE_COLUMN"].notna()].copy()
    bp["VISIT_DATE_COLUMN"] = pd.to_datetime(bp["VISIT_DATE_COLUMN"].astype(int).astype(str))
    bp.loc[~bp["SBP_COLUMN"].between(30, 350), "SBP_COLUMN"] = np.nan
    bp.loc[~bp["DBP_COLUMN"].between(5, 200), "DBP_COLUMN"] = np.nan
    blood_pressure = bp[bp["SBP_COLUMN"].notna() | bp["DBP_COLUMN"].notna()]

    reports = load_reports(root, {k: v for k, v in cfg["reports"].items() if k in ("cag", "ccta")})
    cag = reports["CAG_TABLE"].rename(columns={"CAG_REPORT_TEXT_COLUMN": "CAG_RESULT_TEXT_COLUMN"})
    ccta = reports["CCTA_TABLE"].rename(columns={"CCTA_REPORT_TEXT_COLUMN": "CCTA_RESULT_TEXT_COLUMN"})
    cag, ccta = cag[cag["CAG_RESULT_TEXT_COLUMN"].notna()], ccta[ccta["CCTA_RESULT_TEXT_COLUMN"].notna()]

    stroke = rd(cfg["stroke"])
    stroke["STROKE_RECORD_DATE_COLUMN"] = pd.to_datetime(stroke["STROKE_RECORD_DATE_COLUMN"])
    stroke["RECORD_TEXT_COLUMN"] = stroke["RECORD_TEXT_COLUMN"].astype(str)
    statin = rd(cfg["statin"])
    statin["ORDER_DATE_COLUMN"] = pd.to_datetime(statin["ORDER_DATE_COLUMN"])

    df3, ldlc_min = _ldlc_tables(entry, lab, cfg)
    lab = lab[lab["LAB_DATE_COLUMN"].notna()].copy()
    lab["LAB_DATE_COLUMN"] = pd.to_datetime(lab["LAB_DATE_COLUMN"].astype(int).astype(str))
    cohort = df3[[KEY, "ENTRY_DATE_COLUMN", "ENTRY_DISCHARGE_DATE_COLUMN", "BASE_LAB_DATE_COLUMN", "BASE_RESULT_VALUE_COLUMN",
                  "REASSESS_LAB_DATE_COLUMN", "REASSESS_RESULT_VALUE_COLUMN"]].drop_duplicates()
    frames = {"COHORT_TABLE": cohort, "DIAGNOSIS_TABLE": diagnosis, "LAB_TABLE": lab,
              "BLOOD_PRESSURE_TABLE": blood_pressure, "MEDICATION_TABLE": medication, "LDLC_TABLE": ldlc_min,
              "STROKE_TABLE": stroke, "STATIN_TABLE": statin, "CAG_TABLE": cag, "CCTA_TABLE": ccta}
    return frames, df3
