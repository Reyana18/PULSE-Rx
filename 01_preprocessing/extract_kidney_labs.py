#!/usr/bin/env python3
"""extract_kidney_labs.py - REBUILT step (the original script that wrote this file was not kept; this rebuild reproduces the original
file byte for byte, checked by md5: 8,468,598 rows).
Every creatinine (itemid 50912) and potassium (itemid 50971) result in MIMIC-IV hosp/labevents, ALL patients, columns
subject_id, hadm_id, itemid, charttime, valuenum, in file order. Read with numeric types (hadm_id is written as a float with '.0',
exactly as in the original file). Used by kidney_features.py (creatinine baseline and KDIGO stability use results of all times).
Output: preprocessing/kidney_labs/labs_creatinine_potassium.csv (paths from config.yaml). Env (optional): CHUNK_ROWS."""
import os, sys, zipfile, pandas as pd
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")); import pulse_config as C
OUT = C.LABS_CSV; CH = int(os.environ.get("CHUNK_ROWS", 5000000))
if os.path.exists(OUT): sys.exit("exists, not overwritten: " + OUT)
os.makedirs(os.path.dirname(OUT), exist_ok=True)
def find(sub, name):      # same search order as extract_mimic.py
    for ext in (".csv.gz", ".csv.zip", ".csv"):
        p = "%s/%s/%s%s" % (C.MIMIC_DIR, sub, name, ext)
        if os.path.exists(p): return p
    sys.exit("MIMIC file not found: %s/%s  (set MIMIC_DIR in config.yaml to the folder that contains hosp/ and icu/)" % (sub, name))
def opener(p):
    if p.endswith(".zip"):
        z = zipfile.ZipFile(p); return z.open([n for n in z.namelist() if n.endswith(".csv") and not n.startswith("__MACOSX") and not os.path.basename(n).startswith("._")][0])
    return p
COLS = ["subject_id", "hadm_id", "itemid", "charttime", "valuenum"]
TYPES = {"subject_id": "int64", "hadm_id": "float64", "itemid": "int64", "charttime": str, "valuenum": "float64"}
out, n = [], 0
for c in pd.read_csv(opener(find("hosp", "labevents")), dtype=TYPES, usecols=COLS, chunksize=CH):
    n += len(c); out.append(c[c["itemid"].isin([50912, 50971])]); print("  labevents rows read: %d" % n, flush=True)
L = pd.concat(out)[COLS]; L.to_csv(OUT, index=False)
print("rows written: %d (creatinine %d, potassium %d) -> %s" % (len(L), (L.itemid == 50912).sum(), (L.itemid == 50971).sum(), OUT))
