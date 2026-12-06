#!/usr/bin/env python3
"""collapse_same_start_rows.py - REBUILT step (the original script of this step was not kept; this rebuild reproduces its three output files
byte for byte: 14_clean_rows.csv, 14_removed_same_start_rows.csv, 14_funnel.csv; checked by md5 against the original outputs).
Rule: rows of the same patient, admission, drug, start time, dose, dose unit, doses per 24 h and route are ONE order given with different stop times.
  Keep the row with the LATEST stop time (ties: the lowest ROW_NUMBER_IN_FILE); the others are removed and logged with merged_into_row.
  rows_collapsed_by_start = number of rows collapsed into the kept row (blank if none).
  conflict is recomputed on the remaining rows: same patient, admission, drug and start but a different dose / frequency / route.
Input/output: preprocessing/clean_rows/ (13_* -> 14_*), paths from config.yaml."""
import os, sys, pandas as pd, numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")); import pulse_config as C
IN_DIR = OUT_DIR = C.CLEAN_DIR; os.makedirs(OUT_DIR, exist_ok=True)
d = pd.read_csv(os.path.join(IN_DIR, "13_clean_rows.csv"), dtype=str)
K = ["subject_id", "hadm_id", "drug", "starttime", "dose_val_rx", "dose_unit_rx", "doses_per_24_hrs", "route"]; K1 = ["subject_id", "hadm_id", "drug", "starttime"]
d["_n"] = pd.to_numeric(d["ROW_NUMBER_IN_FILE"]); d["_stop"] = pd.to_datetime(d["stoptime"])
o = d.sort_values(["_stop", "_n"], ascending=[False, True], kind="stable")
o["merged_into_row"] = o.groupby(K, dropna=False)["ROW_NUMBER_IN_FILE"].transform("first"); o["_size"] = o.groupby(K, dropna=False)["_n"].transform("size")
rem = o[o["ROW_NUMBER_IN_FILE"] != o["merged_into_row"]]
rem[["ROW_NUMBER_IN_FILE", "merged_into_row", "subject_id", "hadm_id", "drug", "dose_val_rx", "route", "starttime", "stoptime", "pharmacy_id", "poe_id"]].to_csv(os.path.join(OUT_DIR, "14_removed_same_start_rows.csv"), index=False)
cnt = o[o["_size"] > 1].drop_duplicates("merged_into_row").set_index("merged_into_row")["_size"]
d = d[~d["ROW_NUMBER_IN_FILE"].isin(set(rem["ROW_NUMBER_IN_FILE"]))].drop(columns=["_n", "_stop"])
d["conflict"] = np.where(d.duplicated(K1, keep=False), "same start, different dose/frequency/route", "")
d["rows_collapsed_by_start"] = d["ROW_NUMBER_IN_FILE"].map(cnt).map(lambda x: "" if pd.isna(x) else str(int(x)))
d.to_csv(os.path.join(OUT_DIR, "14_clean_rows.csv"), index=False)
F = pd.read_csv(os.path.join(IN_DIR, "13_funnel.csv"))
F.loc[len(F)] = ["AFTER collapsing rows with the same start and the same dose/frequency/route", len(d), d["subject_id"].nunique(), d["hadm_id"].nunique()]
F.to_csv(os.path.join(OUT_DIR, "14_funnel.csv"), index=False)
print("rows removed:", len(rem), "| rows after:", len(d))
