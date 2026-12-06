"""merge_order_lines.py - merges the lines of one provider order that were given together (several pharmacy lines of the same drug in one poe order,
linked through emar_detail). Input: preprocessing/poe/7_prescriptions_with_poe.csv + MIMIC hosp/emar_detail. Output: preprocessing/merged_lines/."""
import os, glob, zipfile
import pandas as pd
import sys as _sys0, os as _os0; _sys0.path.insert(0, _os0.path.join(_os0.path.dirname(_os0.path.abspath(__file__)), "..")); import pulse_config as C

MIMIC   = os.path.join(C.MIMIC_DIR, "hosp")
POE_DIR = C.POE_DIR
OUT_DIR = C.MERGED_LINES_DIR
os.makedirs(OUT_DIR, exist_ok=True)

def find(root, name):
    for p in glob.glob(os.path.join(root, "**", name + ".csv*"), recursive=True):
        if "__MACOSX" in p or os.path.basename(p).startswith("._"): continue
        return p
    raise SystemExit(name + " file not found under " + root)
def opener(p):
    if p.endswith(".zip"):
        z = zipfile.ZipFile(p)
        return z.open([n for n in z.namelist() if n.endswith(".csv") and "__MACOSX" not in n and not os.path.basename(n).startswith("._")][0])
    return p

d = pd.read_csv(os.path.join(POE_DIR, "7_prescriptions_with_poe.csv"), dtype=str)
d["merge_status"] = ""; d["n_lines_merged"] = ""; d["dose_lines"] = ""; d["merged_row_numbers"] = ""
n0, p0, a0 = len(d), d["subject_id"].nunique(), d["hadm_id"].nunique()
print("rows in:", n0)

ok = d["poe_id"].notna() & d["pharmacy_id"].notna()
g = d[ok].groupby(["poe_id", "drug"])["pharmacy_id"].transform("nunique")
C = d[ok][g > 1]
print("rows in orders with several lines of the same drug:", len(C))

ids = set(C["pharmacy_id"]); parts = []
for ch in pd.read_csv(opener(find(MIMIC, "emar_detail")), dtype=str, usecols=["emar_id", "pharmacy_id"], chunksize=3000000):
    parts.append(ch[ch["pharmacy_id"].isin(ids)])
E = pd.concat(parts).drop_duplicates()
T = C[["poe_id", "drug", "pharmacy_id"]].drop_duplicates().merge(E, on="pharmacy_id")

parent = {}
def f(x):
    while parent.setdefault(x, x) != x:
        parent[x] = parent[parent[x]]; x = parent[x]
    return x
for _, grp in T.groupby(["poe_id", "drug", "emar_id"])["pharmacy_id"]:
    L = list(grp.unique())
    for a in L[1:]: parent[f(a)] = f(L[0])
T["comp"] = T["pharmacy_id"].map(f)
size = T.groupby("comp")["pharmacy_id"].transform("nunique")
T = T[size > 1]
comp_of = T.drop_duplicates("pharmacy_id").set_index("pharmacy_id")["comp"]
print("groups of lines given together:", comp_of.nunique())

d["_comp"] = d["pharmacy_id"].map(comp_of)
Dm = d[d["_comp"].notna()]
drop, log, notm, upd, notidx = [], [], {}, {}, {}
for comp, allrows in Dm.groupby("_comp"):
    rows = allrows.drop_duplicates("pharmacy_id").sort_values(["starttime", "ROW_NUMBER_IN_FILE"])
    dose = pd.to_numeric(rows["dose_val_rx"].str.replace(",", "", regex=False), errors="coerce")
    why = ""
    if dose.isna().any(): why = "a dose is not a plain number (range or text)"
    elif rows["dose_unit_rx"].nunique(dropna=False) > 1: why = "dose units differ"
    elif rows["route"].nunique(dropna=False) > 1: why = "routes differ"
    elif rows["doses_per_24_hrs"].nunique(dropna=False) > 1: why = "doses per day differ"
    if why:
        notidx.setdefault(why, []).extend(allrows.index); notm[why] = notm.get(why, 0) + 1; continue
    base = rows.index[0]
    same_t = "yes" if (rows["starttime"].nunique() == 1 and rows["stoptime"].nunique() == 1) else "no"
    parts_txt = "+".join("%g" % x for x in dose)
    upd[base] = {"dose_val_rx": "%.6g" % dose.sum(), "starttime": rows["starttime"].min(), "stoptime": rows["stoptime"].max(),
                 "doses_per_24_hrs": rows["doses_per_24_hrs"].iloc[0], "merge_status": "MERGED (given together per nurse record)",
                 "n_lines_merged": str(len(rows)), "dose_lines": parts_txt, "merged_row_numbers": "|".join(rows["ROW_NUMBER_IN_FILE"])}
    drop += [i for i in allrows.index if i != base]
    log.append((rows["poe_id"].iloc[0], rows["drug"].iloc[0], len(rows), parts_txt, "%.6g" % dose.sum(), "|".join(rows["ROW_NUMBER_IN_FILE"]), same_t))
if upd:
    U = pd.DataFrame.from_dict(upd, orient="index")
    for c in U.columns: d.loc[U.index, c] = U[c]
for why, idx in notidx.items(): d.loc[idx, "merge_status"] = "GIVEN TOGETHER BUT NOT MERGED: " + why
d = d.drop(index=drop).drop(columns="_comp")
d.to_csv(os.path.join(OUT_DIR, "9_prescriptions_merged.csv"), index=False)
pd.DataFrame(log, columns=["poe_id", "drug", "lines_merged", "doses_added", "merged_dose", "row_numbers", "same_start_and_stop"]).to_csv(os.path.join(OUT_DIR, "9_merge_log.csv"), index=False)

print("\n=== RESULT ===")
print("rows before:", n0, "| rows after:", len(d), "| lines absorbed into merged rows:", n0 - len(d))
print("merged groups:", len(log))
print("merged groups whose lines had different start or stop times:", sum(1 for x in log if x[-1] == "no"))
print("given together but NOT merged:", sum(notm.values()), notm)
print("patients before/after:", p0, d["subject_id"].nunique(), "| admissions before/after:", a0, d["hadm_id"].nunique())
print("DONE. Folder:", OUT_DIR)
