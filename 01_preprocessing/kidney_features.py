#!/usr/bin/env python3
"""kidney_features.py - adds kidney columns to the unmerged order file. Writes a NEW file; the old one is not changed.
  creatinine_mg_dl       : last creatinine (itemid 50912) at or before the order start, 0.1-20 mg/dL (same method as build_orders.py; CrCl rebuilt from it matches 99.98%)
  creatinine_time, creatinine_age_days
  kidney_unstable        : YES if that creatinine is >= 0.3 mg/dL above the lowest value in the previous 48 h, or >= 1.5 x the lowest value in the previous 7 days (KDIGO 2012 AKI definition)
  crcl_ml_min_original   : CrCl as before
  crcl_ml_min            : blank if the creatinine is older than MAX_AGE_DAYS (default 7) -> treated as missing by the engine
Input: preprocessing/orders_unmerged/orders_unmerged.csv + kidney_labs/labs_creatinine_potassium.csv. Output: preprocessing/kidney_features/orders_kidney.csv + REPORT.csv.
Env (optional): MAX_AGE_DAYS"""
import os, sys, numpy as np, pandas as pd
import sys as _sys0, os as _os0; _sys0.path.insert(0, _os0.path.join(_os0.path.dirname(_os0.path.abspath(__file__)), "..")); import pulse_config as C
IN = os.path.join(C.UNMERGED_DIR, "orders_unmerged.csv"); LABS = C.LABS_CSV
OUT = C.KIDNEY_DIR; MAXD = float(os.environ.get("MAX_AGE_DAYS", 7))
if os.path.exists(OUT + "/orders_kidney.csv"): sys.exit("output exists, not overwritten: " + OUT)
os.makedirs(OUT, exist_ok=True)
F = pd.read_csv(IN, dtype=str, keep_default_na=False); F["_i"] = np.arange(len(F)); F["_sid"] = F["subject_id"].astype("int64"); F["_t"] = pd.to_datetime(F["starttime"])
L = pd.read_csv(LABS); L = L[(L["itemid"] == 50912)].dropna(subset=["charttime"]).copy(); L["rt"] = pd.to_datetime(L["charttime"]); L = L.rename(columns={"subject_id": "_sid"})
L = L.sort_values(["_sid", "rt"]).drop_duplicates(["_sid", "rt"], keep="last")
v = L["valuenum"].where(L["valuenum"].between(0.1, 20))                       # out-of-range values are not used as a baseline
L["v"] = v; Li = L.set_index("rt")
L["min48"] = Li.groupby("_sid")["v"].rolling("48h").min().values; L["min7d"] = Li.groupby("_sid")["v"].rolling("7D").min().values
L["unstable"] = ((L["v"] - L["min48"]) >= 0.3) | (L["v"] >= 1.5 * L["min7d"])
a = pd.merge_asof(F[["_i", "_sid", "_t"]].sort_values("_t"), L[["_sid", "rt", "valuenum", "unstable"]].sort_values("rt"), left_on="_t", right_on="rt", by="_sid", direction="backward").sort_values("_i")
cr = a["valuenum"].where(a["valuenum"].between(0.1, 20)); age_d = (a["_t"] - a["rt"]).dt.total_seconds() / 86400
S_ = lambda s: s.map(lambda x: "" if pd.isna(x) else ("%g" % x if isinstance(x, float) else str(x)))      # missing -> "" (also under pandas 3 string dtype)
F["creatinine_mg_dl"] = S_(cr.round(2)).values
F["creatinine_time"] = a["rt"].dt.strftime("%Y-%m-%d %H:%M:%S").fillna("").values
F["creatinine_age_days"] = S_(age_d.where(cr.notna()).round(2)).values
F["kidney_unstable"] = np.where(cr.notna() & a["unstable"].fillna(False).astype(bool), "YES", "")
F["crcl_ml_min_original"] = F["crcl_ml_min"]
old = (age_d > MAXD).values & (F["crcl_ml_min"] != "").values
F.loc[old, "crcl_ml_min"] = ""
F.drop(columns=["_i", "_sid", "_t"]).to_csv(OUT + "/orders_kidney.csv", index=False)
has = F["crcl_ml_min_original"] != ""
R = [("orders", len(F)), ("orders with creatinine", int((F.creatinine_mg_dl != "").sum())), ("orders with CrCl (before)", int(has.sum())),
     ("CrCl set to missing: creatinine older than %g days" % MAXD, int(old.sum())), ("orders with CrCl (after)", int((F.crcl_ml_min != "").sum())),
     ("orders with kidney function unstable (KDIGO)", int((F.kidney_unstable == "YES").sum())), ("apixaban orders with creatinine >= 1.5", int(((F.drug == "Apixaban") & (pd.to_numeric(F.creatinine_mg_dl, errors="coerce") >= 1.5)).sum()))]
pd.DataFrame(R, columns=["what", "count"]).to_csv(OUT + "/REPORT.csv", index=False); [print("%-60s %d" % r) for r in R]
