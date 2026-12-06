"""link_poe.py - adds the provider order entry (poe) header fields to every extracted prescription row.
Input: preprocessing/extraction/1_prescriptions_extraction.csv + MIMIC hosp/poe. Output: preprocessing/poe/ (paths from config.yaml)."""
import os, glob, zipfile
import pandas as pd
import sys as _sys0, os as _os0; _sys0.path.insert(0, _os0.path.join(_os0.path.dirname(_os0.path.abspath(__file__)), "..")); import pulse_config as C

MIMIC   = C.MIMIC_DIR
EXT_DIR = C.EXTRACTION_DIR
OUT_DIR = C.POE_DIR
os.makedirs(OUT_DIR, exist_ok=True)

def find_poe(root):
    for p in glob.glob(os.path.join(root, "**", "poe.csv*"), recursive=True):
        if "__MACOSX" in p or os.path.basename(p).startswith("._"): continue
        return p
    raise SystemExit("poe file not found under " + root + "  (set MIMIC_DIR in config.yaml)")

def opener(p):
    if p.endswith(".zip"):
        z = zipfile.ZipFile(p)
        return z.open([n for n in z.namelist() if n.endswith(".csv") and "__MACOSX" not in n and not os.path.basename(n).startswith("._")][0])
    return p

RX = pd.read_csv(os.path.join(EXT_DIR, "1_prescriptions_extraction.csv"), dtype=str)
if "poe_id" not in RX.columns:
    raise SystemExit("no poe_id column in 1_prescriptions_extraction.csv; columns are: " + ", ".join(RX.columns))
ids = set(RX["poe_id"].dropna())
print("prescription rows:", len(RX), "| distinct poe_id:", len(ids))

p = find_poe(MIMIC); print("reading", p)
keep = []; n = 0
for ch in pd.read_csv(opener(p), dtype=str, chunksize=1000000):
    n += len(ch)
    m = (ch["poe_id"].isin(ids) | ch["discontinue_of_poe_id"].isin(ids) | ch["discontinued_by_poe_id"].isin(ids))
    keep.append(ch[m])
    print("  poe rows read:", n, end="\r")
POE = pd.concat(keep, ignore_index=True)
POE.to_csv(os.path.join(OUT_DIR, "7_poe_extraction.csv"), index=False)
print("\npoe rows kept:", len(POE))

H = POE[["poe_id", "ordertime", "order_type", "order_subtype", "transaction_type",
         "discontinue_of_poe_id", "discontinued_by_poe_id", "order_status"]].drop_duplicates("poe_id")
H.columns = ["poe_id", "poe_ordertime", "poe_order_type", "poe_order_subtype", "poe_transaction_type",
             "poe_discontinue_of", "poe_discontinued_by", "poe_order_status"]
L = RX.merge(H, on="poe_id", how="left")
L.to_csv(os.path.join(OUT_DIR, "7_prescriptions_with_poe.csv"), index=False)

print("\nhow our orders were entered (transaction_type):")
print(L["poe_transaction_type"].value_counts(dropna=False).to_string())
print("\norder_status:"); print(L["poe_order_status"].value_counts(dropna=False).to_string())
print("\nended by a later order:", L["poe_discontinued_by"].notna().sum(), "| is itself an ending of an earlier order:", L["poe_discontinue_of"].notna().sum())
print("\nDONE. Folder:", OUT_DIR)
