#!/usr/bin/env python3
"""merge_identical_orders.py - merge repeated orders ONLY when the engine would judge them identically (29 Nov 2026).
Runs AFTER kidney_features.py, exclude_combinations.py and patient_weight.py (an earlier merge ran before the kidney step, so kidney stability, the 7-day CrCl rule and the course day came from the first order only).
Merge key = the engine's own cache key (pulse_rx_engine.py) + every per-order field used in judge() and prio():
  patient, admission, drug, route, diagnosis line, dose (mg), dose unit, dose value (units), doses per day, combination flag, bag flag,
  age band, weight band (exact weight when a per-kg row could apply), CrCl band (after the 7-day rule; blank = its own band),
  kidney stability (KDIGO flag),
  for drugs with a creatinine label criterion (apixaban): each creatinine threshold met yes/no,
  for drugs with loading rows or a first-order rule: first order of the stay yes/no and whole course day.
Band edges are read from the knowledge base exactly as the engine does (label rules are rows with Record source = FDA label rule).
Drugs with a first-order label rule (clopidogrel) are never merged, as before.
Input : preprocessing/weight/orders_weight.csv (unmerged rows WITH kidney features and checked weights)
Output: preprocessing/orders/orders.csv (the final cohort = engine input) + merged_log.csv + funnel.csv"""
import os, re, sys, math, numpy as np, pandas as pd
import sys as _sys0, os as _os0; _sys0.path.insert(0, _os0.path.join(_os0.path.dirname(_os0.path.abspath(__file__)), "..")); import pulse_config as C
IN = os.path.join(C.WEIGHT_DIR, "orders_weight.csv")
SX = C.KB_PATH
OUT = C.ORDERS_DIR
if os.path.exists(OUT + "/orders.csv"): sys.exit("exists, not overwritten: " + OUT + "/orders.csv")
os.makedirs(OUT, exist_ok=True)
N = lambda s: pd.to_numeric(s, errors="coerce")
def band(x):      # same as pulse_rx_engine.band
    t = str(x or "").strip().lower().replace("≥", ">=").replace("≤", "<=")
    if t in ("", "nan", "none", "."): return None
    m = re.fullmatch(r"\.?\s*(<=|<|>=|>)\s*([0-9.]+)\s*(kg|ml/min)?:?", t)
    if m: v = float(m.group(2)); return (None, v) if m.group(1).startswith("<") else (v, None)
    m = re.fullmatch(r"([0-9.]+)\s*(?:kg|mg)?\s*(?:to less than|to|-<|-)\s*([0-9.]+)\s*(?:kg)?:?\s*", t)
    return (float(m.group(1)), float(m.group(2))) if m else None
# ---- knowledge base, read like the engine ----
S = pd.read_excel(SX, sheet_name="Indication-Based Dosing"); R = pd.read_excel(SX, sheet_name="Renal Dose")
for df in (S, R):
    df.columns = [" ".join(str(c).split()) for c in df.columns]
    for c in df.columns:
        if df[c].dtype == "object" or str(df[c].dtype).startswith("str"): df[c] = df[c].fillna("").astype(str)
    df["_g"] = df["Generic"].str.lower().str.strip()
rule = lambda df: (df["Record source"].str.strip() == "FDA label rule") if "Record source" in df.columns else pd.Series(False, index=df.index)
LS, LR = S[rule(S)], R[rule(R)]; S, R = S[~rule(S)].copy(), R[~rule(R)].copy()
S["amin"], S["amax"], S["wb"] = N(S["Age_Min_Years"]), N(S["Age_Max_Years"]), S["Weight"].map(band)
R["cmin"], R["cmax"], R["cb"] = N(R["Min CrCl"]), N(R["Max CrCl"]), R["CrCl(mL/min)"].map(band)
S["typ"] = S["Type of Doses"].str.lower().str.strip()
for a_, b_ in (("pk", "Dose Per Weight mg(Single Strength)"), ("pkmn", "Dose Per Weight mg(Min Multiple Strength)"), ("pkmx", "Dose Per Weight mg(Max Multiple Strength)")): S[a_] = N(S[b_])
for a_, b_ in (("pk", "Dose Per Weight (Single Strength)"), ("pkmn", "Dose Per Weight (Multiple Strength)"), ("pkmx", "Dose Per Weight (Multiple Strength).1")): R[a_] = N(R[b_])
age_e = set(S["amin"].dropna()) | set(S["amax"].dropna()); w_e = {v for b in S["wb"] if b for v in b if v is not None}
c_e = set(R["cmin"].dropna()) | set(R["cmax"].dropna()) | {v for b in R["cb"] if b for v in b if v is not None}
c_e |= set(N(LR["Min CrCl"]).dropna()) | set(N(LR["Max CrCl"]).dropna())
_CC = re.compile(r"^\s*(age|weight|creatinine)\s*(>=|<=|>|<)\s*([0-9.]+)\s*$")
def _cmp(v, op, t): return v >= t if op == ">=" else (v <= t if op == "<=" else (v > t if op == ">" else v < t))
CRTH, CREATDRUGS = set(), set()
for df_ in (LS, LR):
    for g_, crit in zip(df_["_g"], df_["Rule criteria"]):
        crit = str(crit) if crit == crit else ""          # an all-empty column is read as numbers
        if not crit.strip(): continue
        for part in crit.split(" OF ", 1)[1].split(";"):
            v_, op, th = _CC.match(part).groups(); th = float(th)
            if v_ == "age": age_e.add(th)
            elif v_ == "weight": w_e.add(th)
            else: CRTH.add((op, th)); CREATDRUGS.add(g_)
CRTH = sorted(CRTH)
_fm = lambda df_: N(df_["First-order daily maximum mg"]) if "First-order daily maximum mg" in df_.columns else pd.Series(np.nan, index=df_.index)
NOMERGE = set(LS.loc[_fm(LS).notna(), "_g"]) | set(LR.loc[_fm(LR).notna(), "_g"])           # first-order rule (clopidogrel)
LOADDRUGS = set(S.loc[S["typ"] == "loading", "_g"])
AE, WE, CE = (np.array(sorted(e)) for e in (age_e, w_e, c_e))
PKR = {}                                                                         # same as engine: per-kg rows -> exact weight for patients in that age group
for _df in (S, R):
    _m = _df[["pk", "pkmn", "pkmx"]].notna().any(axis=1) & ~_df["_g"].str.contains(r"/|\+| and ")
    _lo = _df["amin"].fillna(0) if "amin" in _df.columns else pd.Series(0.0, index=_df.index); _hi = _df["amax"] if "amax" in _df.columns else pd.Series(np.nan, index=_df.index)
    _top = _hi.groupby(_df["_g"]).transform("max"); _hi = _hi.where(_hi != _top, np.inf).fillna(np.inf)
    for g_, a_, b_ in zip(_df["_g"][_m], _lo[_m], _hi[_m]): PKR.setdefault(g_, []).append((a_, b_))
print("edges: age %d | weight %d | CrCl %d | creatinine thresholds %s for %s | loading drugs %d | never merged %s" % (len(AE), len(WE), len(CE), CRTH, sorted(CREATDRUGS), len(LOADDRUGS), sorted(NOMERGE)))
def lab(v, E):      # same as engine _lab(): same label = same band; a value exactly on an edge gets its own label; missing = -1
    i = np.searchsorted(E, v.fillna(0).values, side="left"); eq = np.isin(v.values, E)
    return pd.Series(np.where(v.isna(), -1, i * 2 + eq), index=v.index)
# ---- orders ----
D = pd.read_csv(IN, dtype=str, keep_default_na=False); n0 = len(D)
FUN = [("unmerged rows with kidney features", n0, D["subject_id"].nunique(), D["hadm_id"].nunique())]
D["_n"] = np.where(D["n_orders_merged"] == "", 1, N(D["n_orders_merged"]).fillna(1)).astype(int)
D["_t"] = pd.to_datetime(D["starttime"], errors="coerce"); D["_rn"] = N(D["ROW_NUMBER_IN_FILE"])
D["_last"] = pd.to_datetime(np.where(D["last_starttime"] == "", D["starttime"], D["last_starttime"]), errors="coerce")
dn = D["drug"].str.lower().str.strip(); ag = N(D["age_at_order"]); wt = N(D["weight_kg"]); cr = N(D["crcl_ml_min"]); scr = N(D["creatinine_mg_dl"])
# first order + course day exactly as the engine computes them (per patient + admission + drug + route, sorted by start time)
_ck = ["subject_id", "hadm_id", "drug", "route_clean"]
D = D.assign(_dn=dn, _ag=ag, _wt=wt, _cr=cr, _scr=scr).sort_values(_ck + ["_t"], kind="stable")
first = ~D.duplicated(_ck); cday = ((D["_t"] - D.groupby(_ck)["_t"].transform("min")).dt.total_seconds() / 86400).fillna(0)
loadlike = D["_dn"].isin(LOADDRUGS | NOMERGE)
D["k_first"] = np.where(loadlike, first.astype(str), "")
D["k_cday"] = np.where(D["_dn"].isin(LOADDRUGS), np.floor(cday.clip(upper=400)).astype(int).astype(str), "")
exact_w = pd.Series([any(pd.isna(a_) or (lo <= a_ <= hi) for lo, hi in PKR.get(d_, [])) for d_, a_ in zip(D["_dn"], D["_ag"])], index=D.index)
D["k_age"] = lab(D["_ag"], AE).astype(str); D["k_kid"] = lab(D["_cr"], CE).astype(str)
D["k_wt"] = np.where(exact_w, "w=" + D["weight_kg"], "b=" + lab(D["_wt"], WE).astype(str))
D["k_scr"] = np.where(D["_dn"].isin(CREATDRUGS), ["" if pd.isna(s) else "|".join(str(_cmp(s, op, th)) for op, th in CRTH) for s in D["_scr"]], "")
D["k_nomerge"] = np.where(D["_dn"].isin(NOMERGE), D["ROW_NUMBER_IN_FILE"], "")
EK = ["k_nomerge", "subject_id", "hadm_id", "drug", "route_clean", "diagnosis_line", "dose_mg", "dose_unit_clean", "dose_unit_value", "times_per_day",
      "flag: combination or flush", "flag: bag/infusion product", "k_age", "k_wt", "k_kid", "kidney_unstable", "k_scr", "k_first", "k_cday"]
D = D.sort_values(["_t", "_rn"], kind="stable"); g = D.groupby(EK, dropna=False, sort=False)
D["_tot"] = g["_n"].transform("sum"); D["_lastall"] = g["_last"].transform("max"); keep_row = g["ROW_NUMBER_IN_FILE"].transform("first"); dup = D.duplicated(EK, keep="first")
LOG = D[dup][["ROW_NUMBER_IN_FILE", "subject_id", "hadm_id", "drug", "starttime"]].assign(merged_into_row=keep_row[dup])
K = D[~dup].copy(); K["n_orders_merged"] = np.where(K["_tot"] > 1, K["_tot"].astype(str), ""); K["last_starttime"] = np.where(K["_tot"] > 1, K["_lastall"].dt.strftime("%Y-%m-%d %H:%M:%S"), "")
K = K.drop(columns=[c for c in K.columns if c.startswith("_") or c.startswith("k_")]).sort_values("ROW_NUMBER_IN_FILE", key=N)
K.to_csv(OUT + "/orders.csv", index=False); LOG.to_csv(OUT + "/merged_log.csv", index=False)
FUN.append(("after merging orders the engine judges identically", len(K), K["subject_id"].nunique(), K["hadm_id"].nunique()))
pd.DataFrame(FUN, columns=["step", "orders", "patients", "admissions"]).to_csv(OUT + "/funnel.csv", index=False)
[print("%-55s orders %9d | patients %7d | admissions %7d" % r) for r in FUN]; print("rows merged away:", len(LOG), "| merged groups:", int((K["n_orders_merged"] != "").sum())); print("DONE:", OUT)
