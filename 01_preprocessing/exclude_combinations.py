#!/usr/bin/env python3
"""exclude_combinations.py - remove combination products the earlier flag missed (29 Nov 2026).
The extraction flag only knew '/', '+', 'flush', 'lock', so hyphenated names such as 'lisinopril-hydrochlorothiazide' stayed in.
Rule: the ORIGINAL drug name (MIMIC prescriptions.drug) contains two or more different generic names (whole words; every generic part of the
knowledge-base Generic column, plus hydrochlorothiazide, hctz, chlorthalidone) -> combination product -> removed.
Input : preprocessing/kidney_features/orders_kidney.csv (rows are independent, so removing rows changes no other row)
Output: preprocessing/combinations/orders_no_combinations.csv + removed_combinations.csv"""
import os, re, sys, pandas as pd
import sys as _sys0, os as _os0; _sys0.path.insert(0, _os0.path.join(_os0.path.dirname(_os0.path.abspath(__file__)), "..")); import pulse_config as C
IN = os.path.join(C.KIDNEY_DIR, "orders_kidney.csv"); EXT = os.path.join(C.EXTRACTION_DIR, "1_prescriptions_extraction.csv")
SX = C.KB_PATH; OUT = C.COMBINATIONS_DIR
if os.path.exists(OUT): sys.exit("exists, not overwritten: " + OUT)
os.makedirs(OUT)
S = pd.read_excel(SX, sheet_name="Indication-Based Dosing")
gens = {p.strip() for g in S["Generic"].dropna().astype(str) for p in re.split(r"\s*(?:/|\+| and )\s*", g.lower()) if p.strip()} | {"hydrochlorothiazide", "hctz", "chlorthalidone"}
pat = re.compile(r"(?<![a-z])(" + "|".join(sorted(map(re.escape, gens), key=len, reverse=True)) + r")(?![a-z])")
D = pd.read_csv(IN, dtype=str, keep_default_na=False)
raw = D[["ROW_NUMBER_IN_FILE"]].merge(pd.read_csv(EXT, usecols=["ROW_NUMBER_IN_FILE", "drug"], dtype=str, keep_default_na=False).rename(columns={"drug": "original_drug_name"}), on="ROW_NUMBER_IN_FILE", how="left")
if raw["original_drug_name"].isna().any(): sys.exit("original drug name not found for some rows")
found = raw["original_drug_name"].map(lambda n: sorted(set(pat.findall(n.lower()))))
combo = (found.map(len) >= 2).values
R = D[combo][["ROW_NUMBER_IN_FILE", "subject_id", "hadm_id", "drug", "starttime", "route_clean", "dose_mg", "times_per_day"]].assign(original_drug_name=raw["original_drug_name"][combo].values, generics_found=found[combo].map("; ".join).values)
R.to_csv(OUT + "/removed_combinations.csv", index=False)
D[~combo].to_csv(OUT + "/orders_no_combinations.csv", index=False)
print("rows in %d | combination products removed %d | rows out %d" % (len(D), combo.sum(), (~combo).sum())); print(R.to_string(index=False))
