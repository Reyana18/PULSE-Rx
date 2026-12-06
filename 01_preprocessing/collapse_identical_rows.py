"""collapse_identical_rows.py - collapses rows that are identical in patient, admission, drug, start, stop, dose, unit, frequency and route
(kinds A and C; kind B kept). Input/output: preprocessing/clean_rows/ (11_* -> 13_*)."""
import os
import pandas as pd
import sys as _sys0, os as _os0; _sys0.path.insert(0, _os0.path.join(_os0.path.dirname(_os0.path.abspath(__file__)), "..")); import pulse_config as C

IN_DIR  = C.CLEAN_DIR
OUT_DIR = C.CLEAN_DIR
os.makedirs(OUT_DIR, exist_ok=True)

d = pd.read_csv(os.path.join(IN_DIR, "11_clean_rows.csv"), dtype=str)
n0 = len(d)
KEY = ["subject_id", "hadm_id", "drug", "starttime", "stoptime", "dose_val_rx", "dose_unit_rx", "doses_per_24_hrs", "route"]
d["_num"] = pd.to_numeric(d["ROW_NUMBER_IN_FILE"])
d = d.sort_values("_num")
inb = d["identical_rows_in_group"].astype(int) > 1
g = d[inb].copy()
g["gid"] = g.groupby(KEY, dropna=False).ngroup()
same_order = g.groupby("gid")["poe_id"].nunique(dropna=False) == 1
detail = [c for c in ["prod_strength", "form_val_disp", "form_unit_disp", "poe_ordertime", "poe_transaction_type", "poe_order_status", "poe_discontinued_by", "poe_discontinue_of", "poe_order_type"] if c in g.columns]
differs = (g.groupby("gid")[detail].nunique(dropna=False) > 1).any(axis=1)
cat = pd.Series("C", index=same_order.index)
cat[same_order & ~differs] = "A"; cat[same_order & differs] = "B"
g["cat"] = g["gid"].map(cat)
first = g.groupby("gid")["ROW_NUMBER_IN_FILE"].transform("first")
g["merged_into_row"] = first
rem = g[(g["cat"].isin(["A", "C"])) & (g["ROW_NUMBER_IN_FILE"] != first)]
print("identical groups:", g["gid"].nunique(), "| A:", int((cat == "A").sum()), "| B (kept as they are):", int((cat == "B").sum()), "| C:", int((cat == "C").sum()))
rem[["ROW_NUMBER_IN_FILE", "merged_into_row", "cat", "subject_id", "hadm_id", "drug", "dose_val_rx", "route", "starttime", "pharmacy_id", "poe_id"]].to_csv(os.path.join(OUT_DIR, "13_identical_removed.csv"), index=False)
cnt = g[g["cat"].isin(["A", "C"])].groupby("merged_into_row").size()
d["identical_rows_collapsed"] = d["ROW_NUMBER_IN_FILE"].map(cnt).fillna("").map(lambda x: "" if x == "" else str(int(x)))
d = d[~d["ROW_NUMBER_IN_FILE"].isin(set(rem["ROW_NUMBER_IN_FILE"]))].drop(columns="_num")
d.to_csv(os.path.join(OUT_DIR, "13_clean_rows.csv"), index=False)
F = pd.read_csv(os.path.join(IN_DIR, "11_funnel.csv"))
F.loc[len(F)] = ["AFTER collapsing identical rows (kinds A and C)", len(d), d["subject_id"].nunique(), d["hadm_id"].nunique()]
F.to_csv(os.path.join(OUT_DIR, "13_funnel.csv"), index=False)
print("\nrows before:", n0, "| removed:", len(rem), "| rows after:", len(d), "| patients:", d["subject_id"].nunique(), "| admissions:", d["hadm_id"].nunique())
print("conflicts still marked:", d["conflict"].fillna("").replace("", pd.NA).value_counts().to_dict())
print("\nDONE. Folder:", OUT_DIR)
