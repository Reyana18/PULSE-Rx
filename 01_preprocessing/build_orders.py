#!/usr/bin/env python3
"""build_orders.py - builds the ONE preprocessed file for the PULSE-Rx rule engine (columns the engine needs, nothing else) + a log of every removed row.
Input : preprocessing/clean_rows/14_clean_rows.csv (+ extraction/6_diagnoses_extraction.csv for the diagnosis text).  Output: preprocessing/orders_unmerged/ (paths from config.yaml)
Env (optional): OUTLIER_X (default 20), CHUNK_ROWS (default 250000)
Release note: the original script then ran an older band merge on this file; that result was not used (the final cohort is merged later by
merge_identical_orders.py, after the kidney and weight steps), so the call was removed. The unmerged file is written as orders_unmerged.csv."""
import os, re, sys, subprocess, numpy as np, pandas as pd
import sys as _sys0, os as _os0; _sys0.path.insert(0, _os0.path.join(_os0.path.dirname(_os0.path.abspath(__file__)), "..")); import pulse_config as C
from indication_map_preprocessing import patient_groups
CLEAN = os.path.join(C.CLEAN_DIR, "14_clean_rows.csv")
DIAG = os.path.join(C.EXTRACTION_DIR, "6_diagnoses_extraction.csv")
SX = C.KB_PATH
OUT = C.UNMERGED_DIR; os.makedirs(OUT, exist_ok=True)
OX = float(os.environ.get("OUTLIER_X", 20)); CH = int(os.environ.get("CHUNK_ROWS", 250000))
N = lambda s: pd.to_numeric(s, errors="coerce")
DRUG, CHK = "DRUG_MATCHED (generic name found)", "CHECK: possible combination or flush"
OMRV, OMRN, OMRD = "OMR WEIGHT value (last on or before order day)", "OMR WEIGHT name (unit is inside the name)", "OMR WEIGHT date"
ICUV, ICUT, CRV, CRU = "ICU WEIGHT (last before order)", "ICU WEIGHT recorded at", "CREATININE (last before order)", "CREATININE unit"
REQ = ["ROW_NUMBER_IN_FILE", "subject_id", "hadm_id", "starttime", DRUG, CHK, "prod_strength", "form_unit_disp", "dose_val_rx", "dose_unit_rx", "doses_per_24_hrs", "route"]
XD = C.EXTRACTION_DIR
PAT, LAB, OMR, ICU = [XD + "/" + f for f in ("2_patients_extraction.csv", "3_labevents_extraction.csv", "4_omr_weight_extraction.csv", "5_icu_weight_extraction.csv")]
for f_ in (PAT, LAB, OMR, ICU):
    if not os.path.exists(f_): sys.exit("extraction file not found: " + f_ + "\nfiles in " + XD + ": " + str(sorted(os.listdir(XD)) if os.path.isdir(XD) else "folder missing") + "\n(run 01_preprocessing/extract_mimic.py first)")
hdr = list(pd.read_csv(CLEAN, nrows=0).columns); miss = [c for c in REQ if c not in hdr]
if miss: sys.exit("MISSING COLUMNS in " + CLEAN + ":\n  " + "\n  ".join(miss) + "\nHEADER IS:\n  " + "\n  ".join(hdr))
def rcanon(x):
    x = str(x or "").lower().strip()
    if not x or x == "nan": return ""
    if re.search(r"intram|\bim\b", x): return "IM"
    if re.search(r"subcut|\bsc\b|\bsq\b|\bsubq\b", x) and "oral" not in x: return "SC"
    if re.search(r"lingual|\bsl\b", x): return "SL"
    if re.search(r"patch|transderm|topical|ointment|\btd\b|\btp\b", x): return "TD"
    if re.search(r"oral|\bpo\b|tablet|capsule|release|\bsol\b|\bng\b|\bog\b|\bgt\b|granule", x): return "ORAL"
    if re.search(r"intraven|infusion|bolus|\biv\b|\bivp\b|ivpca|drip", x): return "IV"
    return "OTHER"
# ---- STABLE: highest daily amount per drug (for the 'huge outlier' rule) + list of STABLE generics (to check nothing is unmatched)
LIM, GEN = {}, set()
try:
    S = pd.read_excel(SX, sheet_name="Indication-Based Dosing"); S.columns = [" ".join(str(c).split()) for c in S.columns]
    S["_g"] = S["Generic"].astype(str).str.lower().str.strip(); GEN = set(S["_g"])
    dose = S[["Max Direct Dose mg(Multiple Strength)", "Direct Dose mg(Single Strength)"]].apply(N).max(axis=1); fq = S[["Max Frequency", "Single Frequency", "Min Frequency"]].apply(N).max(axis=1)
    t = pd.DataFrame({"g": S["_g"], "d": dose, "f": fq}).groupby("g").max(); LIM = {g: r.d * r.f for g, r in t.iterrows() if r.d == r.d and r.f == r.f and r.d * r.f > 0}
    try:
        X = pd.read_excel(SX, sheet_name="Extension (reviewed subset)")
        for g, v in X.assign(g=X["drug"].astype(str).str.lower().str.strip(), v=N(X["daily_max_mg"])).groupby("g")["v"].max().items():
            if v == v: LIM[g] = max(LIM.get(g, 0), v)
    except Exception: pass
    print("STABLE read: %d generics, daily-maximum known for %d drugs" % (len(GEN), len(LIM)))
except Exception as e: print("STABLE not read (", str(e)[:70], ") -> outlier rule skipped")
# ---- diagnosis text per admission: '<code> <title> | <code> <title> ...' sorted by seq_num
print("pass 1: admissions in the cleaned file ...", flush=True)
HA = set()
for c in pd.read_csv(CLEAN, usecols=["hadm_id"], dtype=str, keep_default_na=False, chunksize=1000000): HA |= set(c["hadm_id"])
parts = []
for c in pd.read_csv(DIAG, usecols=["hadm_id", "seq_num", "icd_code", "long_title"], dtype=str, keep_default_na=False, chunksize=1000000): parts.append(c[c["hadm_id"].isin(HA)])
dg = pd.concat(parts); dg["_s"] = N(dg["seq_num"]); dg = dg.sort_values(["hadm_id", "_s"], kind="stable")
LINE = (dg["icd_code"].str.strip() + " " + dg["long_title"].str.strip()).groupby(dg["hadm_id"]).agg(" | ".join).to_dict(); del dg, parts
print("admissions %d | with a diagnosis line %d" % (len(HA), len(LINE)), flush=True)
# ---- patient, creatinine, weights: read once, only for the patients in the cleaned file; 'last value at or before the order' = merge_asof
SUBJ = set()
for c in pd.read_csv(CLEAN, usecols=["subject_id"], dtype=str, keep_default_na=False, chunksize=1000000): SUBJ |= set(c["subject_id"])
def _filt(path, cols, keep):
    out = []
    for c in pd.read_csv(path, usecols=cols, dtype=str, keep_default_na=False, chunksize=1000000):
        c = keep(c); out.append(c[c["subject_id"].isin(SUBJ)])
    return pd.concat(out)
PT = _filt(PAT, ["subject_id", "gender", "anchor_age", "anchor_year"], lambda c: c).drop_duplicates("subject_id").set_index("subject_id")
LB = _filt(LAB, ["subject_id", "itemid", "charttime", "valuenum", "valueuom"], lambda c: c[c["itemid"] == "50912"]); LB = LB.assign(sid=N(LB["subject_id"]).astype("int64"), rt=pd.to_datetime(LB["charttime"], errors="coerce")).dropna(subset=["rt"]).sort_values("rt", kind="stable")[["sid", "rt", "valuenum", "valueuom"]]
OM = _filt(OMR, ["subject_id", "chartdate", "seq_num", "result_name", "result_value"], lambda c: c[c["result_name"].str.lower().str.startswith("weight")]); OM = OM.assign(sid=N(OM["subject_id"]).astype("int64"), rt=pd.to_datetime(OM["chartdate"], errors="coerce").dt.normalize(), sq=N(OM["seq_num"])).dropna(subset=["rt"]).sort_values(["rt", "sq"], kind="stable")[["sid", "rt", "result_value", "result_name"]]
IC = _filt(ICU, ["subject_id", "starttime", "patientweight"], lambda c: c); IC = IC.assign(sid=N(IC["subject_id"]).astype("int64"), rt=pd.to_datetime(IC["starttime"], errors="coerce")).dropna(subset=["rt"]).sort_values("rt", kind="stable")[["sid", "rt", "patientweight"]]
print("support tables: patients %d | creatinine results %d | omr weights %d | ICU weights %d" % (len(PT), len(LB), len(OM), len(IC)), flush=True)
def asof(L, R, day=False):
    l = L.assign(t=L["t"].dt.normalize() if day else L["t"]).sort_values("t", kind="stable")
    return pd.merge_asof(l, R, left_on="t", right_on="rt", by="sid", direction="backward").sort_values("_i")
def attach(ch):
    st = pd.to_datetime(ch["starttime"], errors="coerce").fillna(pd.Timestamp("1700-01-01"))
    L = pd.DataFrame({"_i": np.arange(len(ch)), "sid": N(ch["subject_id"]).astype("int64").values, "t": st.values})
    ch = ch.copy(); ch["gender"] = ch["subject_id"].map(PT["gender"]).fillna(""); ch["anchor_age"] = ch["subject_id"].map(PT["anchor_age"]).fillna(""); ch["anchor_year"] = ch["subject_id"].map(PT["anchor_year"]).fillna("")
    a = asof(L, LB); ch[CRV] = a["valuenum"].fillna("").values; ch[CRU] = a["valueuom"].fillna("").values
    a = asof(L, OM, day=True); ch[OMRV] = a["result_value"].fillna("").values; ch[OMRN] = a["result_name"].fillna("").values; ch[OMRD] = a["rt"].dt.strftime("%Y-%m-%d").fillna("").values
    a = asof(L, IC); ch[ICUV] = a["patientweight"].fillna("").values; ch[ICUT] = a["rt"].dt.strftime("%Y-%m-%d %H:%M:%S").fillna("").values
    return ch
KEEP = ["ROW_NUMBER_IN_FILE", "subject_id", "hadm_id", "drug", "starttime", "route_clean", "dose_mg", "dose_unit_clean", "dose_unit_value", "times_per_day", "age_at_order", "weight_kg", "crcl_ml_min",
        "flag: combination or flush", "flag: bag/infusion product", "diagnosis_line", "n_orders_merged", "last_starttime", "diagnosis_groups"]
REASONS = ["no start time", "no route", "no frequency", "frequency zero or negative", "dose is not a number (text or range)", "dose zero or negative", "dose unit is not mg or UNIT",
           "combination or flush product", "infusion bag product", "route OTHER (not comparable with STABLE)", "huge outlier dose (> %g x highest STABLE daily amount)" % OX]
CNT = dict.fromkeys(REASONS, 0); NIN = 0; KEPT_P, KEPT_A, ALL_P, ALL_A = set(), set(), set(), set(); first = True; NK = 0
for ch in pd.read_csv(CLEAN, dtype=str, keep_default_na=False, chunksize=CH):
    NIN += len(ch); ALL_P |= set(ch["subject_id"]); ALL_A |= set(ch["hadm_id"]); ch = attach(ch)
    D = pd.DataFrame({"ROW_NUMBER_IN_FILE": ch["ROW_NUMBER_IN_FILE"], "subject_id": ch["subject_id"], "hadm_id": ch["hadm_id"], "drug": ch[DRUG].str.strip(), "starttime": ch["starttime"]})
    D["route_raw"] = ch["route"]; D["route_clean"] = ch["route"].map(rcanon); D["times_per_day"] = N(ch["doses_per_24_hrs"]); dv = N(ch["dose_val_rx"]); un = ch["dose_unit_rx"].str.strip()
    D["dose_mg"] = np.where(un == "mg", dv, np.nan); D["dose_unit_value"] = np.where(un == "UNIT", dv, np.nan); D["dose_unit_clean"] = np.where(un == "mg", "mg", np.where(un == "UNIT", "UNIT", un))
    D["flag: combination or flush"] = np.where(ch[CHK].str.strip() != "", "YES", "")
    ps = ch["prod_strength"].str.lower(); bag = ps.str.contains(r"bag|premix|piggyback|infusion|in d5w|in dextrose|in sodium chloride|in nacl|in 0\.9|\d\s*ml\s*(?:bag|bottle)|drip", regex=True) | ch["form_unit_disp"].str.upper().isin(["BAG", "PB"])
    D["flag: bag/infusion product"] = np.where((D["route_clean"] == "IV") & bag, "YES", "")
    st = pd.to_datetime(ch["starttime"], errors="coerce"); D["age_at_order"] = (N(ch["anchor_age"]) + st.dt.year - N(ch["anchor_year"]))
    # weight: outpatient (omr, lbs -> kg) and ICU; plausible 30-250 kg; the LATER of the two is used
    nm = ch[OMRN].str.lower(); wo = N(ch[OMRV]) * np.where(nm.str.contains("lbs") | (nm.str.strip() == "weight"), 0.45359237, np.where(nm.str.contains("kg"), 1.0, np.nan))
    wi = N(ch[ICUV]); wo = wo.where((wo >= 30) & (wo <= 250)); wi = wi.where((wi >= 30) & (wi <= 250))
    do = pd.to_datetime(ch[OMRD], errors="coerce").dt.normalize(); di = pd.to_datetime(ch[ICUT], errors="coerce").dt.normalize()
    use_icu = wi.notna() & (wo.isna() | (di >= do) | do.isna()); D["weight_kg"] = np.where(use_icu, wi, wo).round(1); D["weight_kg"] = D["weight_kg"].where(pd.Series(D["weight_kg"]).notna())
    cr = N(ch[CRV]).where(lambda s: (s >= 0.1) & (s <= 20)); cg = (140 - D["age_at_order"]) * D["weight_kg"] / (72 * cr) * np.where(ch["gender"].str.upper() == "F", 0.85, 1.0)
    D["crcl_ml_min"] = cg.where(cg > 0).round(1)
    D["diagnosis_line"] = ch["hadm_id"].map(LINE).fillna("")
    # ---- removal rules, first matching reason wins
    why = pd.Series("", index=D.index); lim = D["drug"].str.lower().map(LIM); daily = D["dose_mg"] * D["times_per_day"]
    for r, m in [(REASONS[0], st.isna()), (REASONS[1], D["route_clean"] == ""), (REASONS[2], D["times_per_day"].isna()), (REASONS[3], D["times_per_day"] <= 0),
                 (REASONS[4], dv.isna()), (REASONS[5], dv <= 0), (REASONS[6], ~un.isin(["mg", "UNIT"])), (REASONS[7], D["flag: combination or flush"] == "YES"),
                 (REASONS[8], D["flag: bag/infusion product"] == "YES"), (REASONS[9], D["route_clean"] == "OTHER"), (REASONS[10], (daily > OX * lim) & lim.notna())]:
        m = m & (why == ""); why[m] = r; CNT[r] += int(m.sum())
    rem = D[why != ""].assign(reason=why[why != ""])[["ROW_NUMBER_IN_FILE", "subject_id", "hadm_id", "drug", "starttime", "route_raw", "times_per_day", "dose_mg", "dose_unit_value", "reason"]]
    rem.to_csv(OUT + "/REMOVED_rows.csv", mode="w" if first else "a", header=first, index=False)
    K = D[why == ""].copy(); K["n_orders_merged"] = ""; K["last_starttime"] = ""
    K["diagnosis_groups"] = K["diagnosis_line"].map(lambda l: " ; ".join(sorted(patient_groups(l))) if l else "")
    K[KEEP].to_csv(OUT + "/orders_unmerged.csv", mode="w" if first else "a", header=first, index=False); first = False
    NK += len(K); KEPT_P |= set(K["subject_id"]); KEPT_A |= set(K["hadm_id"]); print("  read %d rows | kept %d" % (NIN, NK), flush=True)
F = [("rows in (clean_rows/14_clean_rows.csv)", NIN, len(ALL_P), len(ALL_A))]; left = NIN
for r in REASONS: left -= CNT[r]; F.append(("removed: " + r + "  (%d rows)" % CNT[r], left, "", ""))
F[-1] = (F[-1][0], left, len(KEPT_P), len(KEPT_A)); pd.DataFrame(F, columns=["step", "rows left", "patients", "admissions"]).to_csv(OUT + "/FINAL_funnel.csv", index=False)
print("\n".join("%-95s %10s" % (a, b) for a, b, _, _ in F), "\nkept: patients %d, admissions %d" % (len(KEPT_P), len(KEPT_A)))
GU = set(pd.read_csv(OUT + "/orders_unmerged.csv", usecols=["drug"], dtype=str)["drug"].str.lower().str.strip())
if GEN: print("drugs in the file that STABLE does not list by this exact generic name:", sorted(g for g in GU if g not in GEN) or "none")
