#!/usr/bin/env python3
"""extract_mimic.py - FULL extraction for PULSE-Rx (all patients, no sampling, no caps). Writes CSV files only.
Run:  python3 01_preprocessing/extract_mimic.py   (MIMIC_DIR and OUTPUT_DIR come from config.yaml; output: preprocessing/extraction/)
Env (optional): CHUNK_ROWS."""
import os, re, time, zipfile, numpy as np, pandas as pd
import sys as _sys0, os as _os0; _sys0.path.insert(0, _os0.path.join(_os0.path.dirname(_os0.path.abspath(__file__)), "..")); import pulse_config as C
OUT = C.EXTRACTION_DIR
BASES = [C.MIMIC_DIR]
CH = int(os.environ.get("CHUNK_ROWS", 1000000)); os.makedirs(OUT, exist_ok=True)
DRUGS = ["Amiodarone", "Amlodipine", "Apixaban", "Aspirin", "Atenolol", "Captopril", "Carvedilol", "Clopidogrel", "Dabigatran", "Digoxin",
         "Diltiazem", "Edoxaban", "Enalapril", "Enoxaparin", "Furosemide", "Heparin", "Hydralazine", "Hydrochlorothiazide", "Labetalol",
         "Lisinopril", "Losartan", "Metoprolol", "Ramipril", "Rivaroxaban", "Spironolactone", "Torsemide", "Valsartan", "Warfarin"]
PAT = re.compile("|".join(DRUGS), re.I); T0 = time.time()
def log(m): print("[%5.1f min] %s" % ((time.time() - T0) / 60, m), flush=True)
def find(sub, name):
    for b in BASES:
        for ext in (".csv.gz", ".csv.zip", ".csv"):
            p = "%s/%s/%s%s" % (b, sub, name, ext)
            if os.path.exists(p): return p
    raise SystemExit("MIMIC file not found: %s/%s  (set MIMIC_DIR in config.yaml to the folder that contains hosp/ and icu/)" % (sub, name))
def opener(p):   # a Mac-made .zip can hold a hidden __MACOSX entry: open only the real .csv inside
    if p.endswith(".zip"):
        z = zipfile.ZipFile(p); return z.open([n for n in z.namelist() if n.endswith(".csv") and not n.startswith("__MACOSX") and not os.path.basename(n).startswith("._")][0])
    return p
def rd(sub, name, **kw): return pd.read_csv(opener(find(sub, name)), dtype=str, chunksize=CH, **kw)
def put(df, name, first): df.to_csv("%s/%s.csv" % (OUT, name), mode="w" if first else "a", header=first, index=False)
COUNTS = []
# ---- 1. prescriptions: every row of the 28 drugs. ROW_NUMBER_IN_FILE = the line number in prescriptions.csv.gz
RXC = ["subject_id", "hadm_id", "pharmacy_id", "poe_id", "starttime", "stoptime", "drug_type", "drug", "prod_strength", "form_rx", "dose_val_rx", "dose_unit_rx", "form_val_disp", "form_unit_disp", "doses_per_24_hrs", "route"]
ORDER = ["ROW_NUMBER_IN_FILE", "subject_id", "hadm_id", "pharmacy_id", "poe_id", "starttime", "stoptime", "drug_type", "drug", "DRUG_MATCHED (generic name found)", "CHECK: possible combination or flush",
         "prod_strength", "form_rx", "dose_val_rx", "dose_unit_rx", "form_val_disp", "form_unit_disp", "doses_per_24_hrs", "route"]
first, row0, total, nrx = True, 0, 0, 0; SUBJ, HADM, LS, LH = set(), set(), {}, {}      # LS / LH = the last order time of each patient / admission
for ch in rd("hosp", "prescriptions", usecols=RXC):
    n = len(ch); ch.insert(0, "ROW_NUMBER_IN_FILE", np.arange(row0 + 1, row0 + n + 1).astype(str)); row0 += n; total += n
    k = ch[ch["drug"].fillna("").str.contains(PAT)].copy()
    if len(k):
        k["DRUG_MATCHED (generic name found)"] = k["drug"].str.extract("(" + "|".join(DRUGS) + ")", flags=re.I)[0].str.title()
        k["CHECK: possible combination or flush"] = np.where(k["drug"].str.contains(r"/|\+|flush|lock", case=False), "CHECK", "")
        put(k[ORDER], "1_prescriptions_extraction", first); first = False; nrx += len(k)
        SUBJ.update(k["subject_id"].dropna()); HADM.update(k["hadm_id"].dropna())
        for col, dct in (("subject_id", LS), ("hadm_id", LH)):
            for key, t in k.dropna(subset=[col, "starttime"]).groupby(col)["starttime"].max().items():
                if t > dct.get(key, ""): dct[key] = t
    log("prescriptions: read %d rows, kept %d" % (total, nrx))
COUNTS.append(("1_prescriptions_extraction", total, nrx)); log("patients with the 28 drugs: %d | admissions: %d" % (len(SUBJ), len(HADM)))
# ---- 2. patients
PT = pd.concat([c[c["subject_id"].isin(SUBJ)] for c in rd("hosp", "patients")])
PT = PT[[c for c in ["subject_id", "gender", "anchor_age", "anchor_year", "anchor_year_group"] if c in PT.columns]]; put(PT, "2_patients_extraction", True); COUNTS.append(("2_patients_extraction", "", len(PT))); log("patients: %d" % len(PT))
# ---- 3. labs: creatinine 50912 and potassium 50971 of these patients, up to each patient's LAST order (a later lab can never be matched)
LABC = ["labevent_id", "subject_id", "hadm_id", "itemid", "charttime", "storetime", "value", "valuenum", "valueuom", "ref_range_lower", "ref_range_upper", "flag"]
first, nl, tl = True, 0, 0
for ch in rd("hosp", "labevents", usecols=LABC):
    tl += len(ch); k = ch[ch["itemid"].isin(["50912", "50971"])]; k = k[k["subject_id"].isin(SUBJ)]
    if len(k):
        k = k[k["charttime"] <= k["subject_id"].map(LS)].copy(); k.insert(0, "WHAT_IT_IS", k["itemid"].map({"50912": "creatinine", "50971": "potassium"}))
        if len(k): put(k, "3_labevents_extraction", first); first = False; nl += len(k)
    log("labevents: read %d rows, kept %d" % (tl, nl))
COUNTS.append(("3_labevents_extraction", tl, nl))
# ---- 4. outpatient weight (omr rows whose name contains 'weight'), up to each patient's last order day
first, no, to = True, 0, 0
for ch in rd("hosp", "omr"):
    to += len(ch); k = ch[ch["subject_id"].isin(SUBJ) & ch["result_name"].fillna("").str.lower().str.contains("weight")]
    if len(k):
        k = k[k["chartdate"] <= k["subject_id"].map(LS).str[:10]]
        if len(k): put(k[["subject_id", "chartdate", "seq_num", "result_name", "result_value"]], "4_omr_weight_extraction", first); first = False; no += len(k)
COUNTS.append(("4_omr_weight_extraction", to, no)); log("omr weight rows kept: %d (of %d)" % (no, to))
# ---- 5. ICU weight (inputevents.patientweight) of these admissions, up to each admission's last order
IE, ti = [], 0
for ch in rd("icu", "inputevents", usecols=["subject_id", "hadm_id", "stay_id", "starttime", "patientweight"]):
    ti += len(ch); k = ch[ch["hadm_id"].isin(HADM) & ch["patientweight"].notna()]
    if len(k): IE.append(k[k["starttime"] <= k["hadm_id"].map(LH)].drop_duplicates(["hadm_id", "starttime", "patientweight"]))
IE = pd.concat(IE).drop_duplicates(["hadm_id", "starttime", "patientweight"]) if IE else pd.DataFrame(columns=["subject_id", "hadm_id", "stay_id", "starttime", "patientweight"])
put(IE, "5_icu_weight_extraction", True); COUNTS.append(("5_icu_weight_extraction", ti, len(IE))); log("ICU weight rows kept: %d (of %d)" % (len(IE), ti))
# ---- 6. diagnoses: every diagnosis of these admissions, with its name
D = pd.concat(list(rd("hosp", "d_icd_diagnoses"))); first, nd, td = True, 0, 0
for ch in rd("hosp", "diagnoses_icd"):
    td += len(ch); k = ch[ch["hadm_id"].isin(HADM)]
    if len(k): k = k.merge(D, on=["icd_code", "icd_version"], how="left")[["subject_id", "hadm_id", "seq_num", "icd_code", "icd_version", "long_title"]]; put(k, "6_diagnoses_extraction", first); first = False; nd += len(k)
COUNTS.append(("6_diagnoses_extraction", td, nd)); log("diagnoses kept: %d (of %d)" % (nd, td))
pd.DataFrame(COUNTS, columns=["file", "rows read from MIMIC", "rows written"]).to_csv(OUT + "/EXTRACTION_COUNTS.csv", index=False)
print(pd.DataFrame(COUNTS, columns=["file", "rows read from MIMIC", "rows written"]).to_string(index=False)); log("DONE. Folder: " + OUT)
