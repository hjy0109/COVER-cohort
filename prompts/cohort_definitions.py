"""Cohort definitions: the natural-language inputs given to COVER and to every baseline method.

SUBGROUP_n are the subgroup queries (diagnosis-record level), EXCLUSION_n the exclusion criteria (patient level). The
text is the text used in the study.
"""

# Each definition states the unit a condition applies to (the record, the same visit, the same measurement, the patient).
_SAME_VISIT_RULE = ("keep the record if either (a) a CAG or PCI was performed during that same visit within ±7"
                          " days of the record's visit date, or (b) a PCI was performed during that same visit and no CAG"
                          " was performed during that visit, whatever the PCI's date within the visit.")
SUBGROUP_QUERIES = {
    "SUBGROUP_1": "For each diagnosis record of any visit type with ICD-10 code I21* (Acute myocardial infarction), I22*"
          " (Subsequent myocardial infarction) or I23* (Certain current complications following acute myocardial"
          " infarction), keep the record if a CAG or PCI was performed during that same visit within ±7 days of the"
          " record's visit date.",
    "SUBGROUP_2": "For each diagnosis record of any visit type with ICD-10 code I200* (Unstable angina), " + _SAME_VISIT_RULE,
    "SUBGROUP_3": "For each diagnosis record of any visit type with ICD-10 code I208*, I2080*, I2088* (Other forms of angina"
          " pectoris), I209* (Angina pectoris, unspecified), I240*, I241*, I248*, I249* (Other acute ischemic heart"
          " diseases), I252* (Old myocardial infarction), I253* (Aneurysm of heart), I254* (Coronary artery aneurysm and"
          " dissection), I255* (Ischemic cardiomyopathy), I258* (Other forms of chronic ischemic heart disease) or I259*"
          " (Chronic ischemic heart disease, unspecified), " + _SAME_VISIT_RULE,
    "SUBGROUP_4": "For each diagnosis record with ICD-10 code I250*, I251* or I256* (asymptomatic coronary artery disease)"
            " whose visit date is within ±30 days of the first record of that diagnosis, keep the record if a CAG or"
            " CCTA performed during that same visit shows significant stenosis: 50% or more in any LM, LAD, LCX, RCA"
            " or RI segment on CAG, or moderate or severe stenosis in any of these vessels on CCTA.",
    "SUBGROUP_5": "Admission records of patients who underwent coronary revascularization without myocardial infarction or"
               " angina. Candidate records: each diagnosis record from a visit during which a PCI was performed, and"
               " every diagnosis record of a patient who underwent CABG. Among the candidate records, keep only the"
               " records whose visit is an admission and whose own visit date is within ±30 days of a PCI or CABG of"
               " the same patient. Then"
               " exclude the whole patient if any of that patient's kept records has a code containing I21, I22 or I23"
               " (myocardial infarction), or a code containing I200, I208, I209, I24 or I25 other than exactly I250,"
               " I251, I256 or I257 (angina). Return the kept records of the remaining patients.",
}
_EXCLUSION_6_QUERY = ("Patients with no statin prescription at all, patients without an index date (no follow-up"
                 " LDL-C measurement), or patients whose statin prescriptions between the admission date and"
                 " the index date (both inclusive) total 14 days or fewer. A patient who has an index date"
                 " and statin prescriptions but none of them between the admission date and the index date"
                 " is not counted.")
EXCLUSION_QUERIES = [
    ("EXCLUSION_1", "Patients with at least one stroke record, dated on or before the admission date, that mentions lacunar"
                " stroke, small vessel disease or SVD."),
    ("EXCLUSION_2", "Patients with at least one diagnosis of hemorrhagic stroke (ICD-10 I60*, I61*, I62*) dated on or"
                    " before the admission date."),
    ("EXCLUSION_3", "Patients with at least one blood pressure measurement, taken in the 30 days before the admission"
                  " date (not including the admission date), whose systolic value is 180 mmHg or higher or whose"
                  " diastolic value is 110 mmHg or higher."),
    ("EXCLUSION_4", "Patients with at least one blood pressure measurement, taken in the 30 days before the index date"
                    " (not including the index date), whose systolic value is 180 mmHg or higher or whose diastolic"
                    " value is 110 mmHg or higher."),
    ("EXCLUSION_5", "Patients with at least one diagnosis of myocardial infarction (ICD-10 I21*, I22*, I23*) or"
                       " non-hemorrhagic stroke (ICD-10 I63*, I64*, I693*) dated within 4 weeks after the discharge"
                       " date (not including the discharge date)."),
    ("EXCLUSION_6", _EXCLUSION_6_QUERY),
]
