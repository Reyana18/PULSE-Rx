"""clean_rows.py - removes unusable prescription rows (no route, no doses per day, no start, stop before start, unit not mg/UNIT, dose <= 0, text dose)
and marks identical rows and same-start conflicts (nothing else removed). Input: preprocessing/merged_lines/9_prescriptions_merged.csv. Output: preprocessing/clean_rows/11_*."""
import os
import pandas as pd
import sys as _sys0, os as _os0; _sys0.path.insert(0, _os0.path.join(_os0.path.dirname(_os0.path.abspath(__file__)), "..")); import pulse_config as C

IN_CSV  = os.path.join(C.MERGED_LINES_DIR, "9_prescriptions_merged.csv")
OUT_DIR = C.CLEAN_DIR
os.makedirs(OUT_DIR, exist_ok=True)

d = pd.read_csv(IN_CSV, dtype=str)
FUN = []
def snap(label, df):
    FUN.append((label, len(df), df["subject_id"].nunique(), df["hadm_id"].nunique()))
    print("%-62s orders %9d | patients %7d | admissions %7d" % FUN[-1])
snap("START (after merging lines given together)", d)

dose = pd.to_numeric(d["dose_val_rx"].str.replace(",", "", regex=False), errors="coerce")
st = pd.to_datetime(d["starttime"], errors="coerce"); sp = pd.to_datetime(d["stoptime"], errors="coerce")
unit = d["dose_unit_rx"].fillna("").str.strip().str.lower()
rules = [
 ("removed: no route",                          d["route"].isna() | (d["route"].str.strip() == "")),
 ("removed: no doses per day",                  d["doses_per_24_hrs"].isna() | (d["doses_per_24_hrs"].str.strip() == "")),
 ("removed: start time blank",                  st.isna()),
 ("removed: stop time before start time",       sp < st),
 ("removed: unit is not mg or UNIT (or blank)", ~unit.isin(["mg", "unit", "units"])),
 ("removed: dose is zero or negative",          dose <= 0),
 ("removed: dose is text or a range",           dose.isna()),
]
why = pd.Series("", index=d.index)
for label, mask in rules:
    m = mask.fillna(False) & (why == "")
    why[m] = label
    snap(label + "  [%d rows]" % int(m.sum()), d[why == ""])
REM = d[why != ""][["ROW_NUMBER_IN_FILE", "subject_id", "hadm_id", "drug", "dose_val_rx", "dose_unit_rx", "doses_per_24_hrs", "route", "starttime", "stoptime"]].copy()
REM["why removed"] = why[why != ""]
REM.to_csv(os.path.join(OUT_DIR, "11_removed_rows.csv"), index=False)
d = d[why == ""].copy()
snap("AFTER step 2 (usable rows)", d)

KEY = ["subject_id", "hadm_id", "drug", "starttime", "stoptime", "dose_val_rx", "dose_unit_rx", "doses_per_24_hrs", "route"]
K2 = ["subject_id", "hadm_id", "drug", "starttime", "stoptime"]
K1 = ["subject_id", "hadm_id", "drug", "starttime"]
d = d.sort_values("ROW_NUMBER_IN_FILE", key=lambda s: pd.to_numeric(s))
d["identical_rows_in_group"] = d.groupby(KEY, dropna=False)["ROW_NUMBER_IN_FILE"].transform("size").astype(str)
d["repeat_of_earlier_row"] = d.duplicated(KEY, keep="first").map({True: "yes", False: ""})
u = d[d["repeat_of_earlier_row"] == ""]
c2 = u[u.duplicated(K2, keep=False)][K2].drop_duplicates().assign(_c2="1")
c1 = u[u.duplicated(K1, keep=False)][K1].drop_duplicates().assign(_c1="1")
d = d.merge(c2, on=K2, how="left").merge(c1, on=K1, how="left")
d["conflict"] = ""
d.loc[d["_c1"].notna(), "conflict"] = "same start, different stop (or other difference)"
d.loc[d["_c2"].notna(), "conflict"] = "same start and stop, different dose/frequency/route"
d = d.drop(columns=["_c1", "_c2"])

print("\n--- duplicates (NOT removed, only counted)")
r = d[d["repeat_of_earlier_row"] == "yes"]
print("%-62s rows %9d | patients %7d | admissions %7d" % ("identical to an earlier row (would be removed later)", len(r), r["subject_id"].nunique(), r["hadm_id"].nunique()))
for lab in ["same start and stop, different dose/frequency/route", "same start, different stop (or other difference)"]:
    s = d[(d["conflict"] == lab) & (d["repeat_of_earlier_row"] == "")]
    print("%-62s rows %9d | patients %7d | admissions %7d" % (lab, len(s), s["subject_id"].nunique(), s["hadm_id"].nunique()))
d.to_csv(os.path.join(OUT_DIR, "11_clean_rows.csv"), index=False)
pd.DataFrame(FUN, columns=["step", "orders", "patients", "admissions"]).to_csv(os.path.join(OUT_DIR, "11_funnel.csv"), index=False)
print("\nDONE. Folder:", OUT_DIR)
