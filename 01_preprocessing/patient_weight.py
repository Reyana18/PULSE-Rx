#!/usr/bin/env python3
"""patient_weight.py (weight check made strict, 29 Nov 2026: each distinct weight counted once, the tested weight left out of its own reference, unverifiable weights only inside 30-250 kg) - replaces the fixed 30-250 kg weight bound with a rule based on each patient's own record (29 Nov 2026).
Old rule (build_orders.py): take the last outpatient weight (omr, on or before the order day) and the last ICU weight (before the order),
drop each if outside 30-250 kg, use the more recent. It threw away real heavy patients (620 of the 822 orders over 250 kg matched the patient's
own other weights) and, when the last weight was an error, left the order with no weight instead of using the previous good one.
New rule, applied to every weight MEASUREMENT before choosing:
  1. impossible for any adult: < 20 kg or > 650 kg (the heaviest recorded human, about 635 kg)            -> never used
  2. inconsistent with the patient's own record: >= 2 OTHER distinct possible weights of the patient (one per day and value) lie within 365 days of it and it is
     < 0.67 x or > 1.5 x their median (weights change over years, so only weights of the same period are compared) (entry errors such as 1 kg, or pounds typed as kg)             -> not used
  3. for each order: the most recent remaining outpatient weight (on or before the order day) and ICU weight (before the order); the more recent is used (as before)
CrCl (Cockcroft-Gault, actual weight) is recomputed ONLY for orders whose weight changed, from the creatinine already in the file
(creatinine_mg_dl), age and sex; the 7-day creatinine rule is applied again. All other columns are unchanged.
Input : preprocessing/combinations/orders_no_combinations.csv (2,096,580 unmerged rows)
Output: preprocessing/weight/orders_weight.csv + weight_changes.csv + weight_rule_report.csv + weight_dates.csv (date of the weight chosen for each order)"""
import os, sys, numpy as np, pandas as pd
import sys as _sys0, os as _os0; _sys0.path.insert(0, _os0.path.join(_os0.path.dirname(_os0.path.abspath(__file__)), "..")); import pulse_config as C
X = C.EXTRACTION_DIR + "/"
IN = os.path.join(C.COMBINATIONS_DIR, "orders_no_combinations.csv"); OUTD = C.WEIGHT_DIR; OUT = OUTD
LO, HI, RLO, RHI, NOTHER, ULO, UHI, MAXD = 20.0, 650.0, 0.67, 1.5, 2, 30.0, 250.0, 7.0
if os.path.exists(OUT): sys.exit("exists, not overwritten: " + OUT)
os.makedirs(OUT)
N = lambda s: pd.to_numeric(s, errors="coerce")
D = pd.read_csv(IN, dtype=str, keep_default_na=False); S = set(D.subject_id)
OM = pd.read_csv(X + "4_omr_weight_extraction.csv", dtype=str, keep_default_na=False); OM = OM[OM.result_name.str.lower().str.startswith("weight") & OM.subject_id.isin(S)]
IC = pd.read_csv(X + "5_icu_weight_extraction.csv", usecols=["subject_id", "starttime", "patientweight"], dtype=str, keep_default_na=False); IC = IC[IC.subject_id.isin(S)]
nm = OM.result_name.str.lower(); OM["kg"] = N(OM.result_value) * np.where(nm.str.contains("lbs") | (nm.str.strip() == "weight"), 0.45359237, np.where(nm.str.contains("kg"), 1.0, np.nan))
IC["kg"] = N(IC.patientweight)
OM = OM.assign(sid=N(OM.subject_id).astype("int64"), rt=pd.to_datetime(OM.chartdate, errors="coerce").dt.normalize(), sq=N(OM.seq_num)).dropna(subset=["rt", "kg"]).sort_values(["rt", "sq"], kind="stable")[["sid", "rt", "kg"]]
IC = IC.assign(sid=N(IC.subject_id).astype("int64"), rt=pd.to_datetime(IC.starttime, errors="coerce")).dropna(subset=["rt", "kg"]).sort_values("rt", kind="stable")[["sid", "rt", "kg"]]
# ---- measurement-level rule
allw = pd.concat([OM.assign(src="omr"), IC.assign(src="icu")], ignore_index=True)
poss = allw.kg.between(LO, HI)
# v2: one patient weight = one distinct (patient, day, value); ICU repeats of the same recorded weight count once
allw["day"] = allw.rt.dt.normalize(); allw["kg1"] = allw.kg.round(1)
U_ = allw[poss].drop_duplicates(["sid", "day", "kg1"]).sort_values(["sid", "day"], kind="stable")
sid_, day_, kg_ = U_.sid.values, U_.day.values.astype("datetime64[D]").astype("int64"), U_.kg1.values
ref, nother = np.full(len(U_), np.nan), np.zeros(len(U_), int)
starts = np.r_[0, np.flatnonzero(sid_[1:] != sid_[:-1]) + 1, len(U_)]
for s0, s1 in zip(starts[:-1], starts[1:]):
    d, k = day_[s0:s1], kg_[s0:s1]
    lo_i = np.searchsorted(d, d - 365, "left"); hi_i = np.searchsorted(d, d + 365, "right")
    for j in range(s1 - s0):
        o = np.r_[k[lo_i[j]:j], k[j + 1:hi_i[j]]]                      # the patient's OTHER weights within 365 days
        nother[s0 + j] = len(o)
        if len(o): ref[s0 + j] = np.median(o)
U_["ref"], U_["nother"] = ref, nother
allw = allw.merge(U_[["sid", "day", "kg1", "ref", "nother"]], on=["sid", "day", "kg1"], how="left")
checkable = allw.nother >= NOTHER
cons = np.where(checkable, (allw.kg >= RLO * allw.ref) & (allw.kg <= RHI * allw.ref), allw.kg.between(ULO, UHI))
cons = pd.Series(cons, index=allw.index).astype(bool)
allw["use"] = poss & cons
rep = [("weight measurements (outpatient + ICU)", len(allw)), ("impossible (< 20 or > 650 kg)", int((~poss).sum())),
       ("checkable (>= 2 other distinct weights within 365 days) and inconsistent (< 0.67x or > 1.5x their median)", int((poss & checkable & ~cons).sum())), ("not checkable and outside 30-250 kg", int((poss & ~checkable & ~cons).sum())),
       ("measurements used", int(allw.use.sum()))]
OMu = allw[(allw.src == "omr") & allw.use][["sid", "rt", "kg"]].sort_values("rt", kind="stable"); ICu = allw[(allw.src == "icu") & allw.use][["sid", "rt", "kg"]].sort_values("rt", kind="stable")
# ---- order level: most recent usable weight from each source, the more recent wins (same as before)
st = pd.to_datetime(D.starttime, errors="coerce").fillna(pd.Timestamp("1700-01-01"))
L = pd.DataFrame({"_i": np.arange(len(D)), "sid": N(D.subject_id).astype("int64").values, "t": st.values})
def asof(R, day=False):
    l = L.assign(t=L.t.dt.normalize() if day else L.t).sort_values("t", kind="stable")
    return pd.merge_asof(l, R, left_on="t", right_on="rt", by="sid", direction="backward").sort_values("_i")
a = asof(OMu, True); wo, do = pd.Series(a.kg.values), pd.Series(a.rt.values)
b = asof(ICu); wi, di = pd.Series(b.kg.values), pd.Series(b.rt.dt.normalize().values)
ui = wi.notna() & (wo.isna() | (di >= do) | do.isna())
new_w = pd.Series(np.where(ui, wi, wo)).round(1); new_date = pd.Series(np.where(ui, di, do)).astype("datetime64[ns]")
old_w = N(D.weight_kg)
same = (old_w.isna() & new_w.isna()) | np.isclose(old_w.fillna(-1).values, new_w.fillna(-1).values)
chg = ~same
# ---- CrCl only for orders whose weight changed: Cockcroft-Gault from the creatinine in the file
PT = pd.read_csv(X + "2_patients_extraction.csv", usecols=["subject_id", "gender"], dtype=str).drop_duplicates("subject_id").set_index("subject_id")["gender"]
sexf = np.where(D.subject_id.map(PT).fillna("").str.upper() == "F", 0.85, 1.0)
cr = N(D.creatinine_mg_dl); age = N(D.age_at_order)
cg = ((140 - age) * new_w / (72 * cr) * sexf); cg = cg.where(cg > 0).round(1)
cr_age = N(D.creatinine_age_days)
new_orig = np.where(chg, cg.map(lambda v: "" if pd.isna(v) else "%g" % v), D.crcl_ml_min_original)
new_crcl = np.where(chg, np.where(cr_age.values > MAXD, "", new_orig), D.crcl_ml_min)
C = D.loc[chg, ["ROW_NUMBER_IN_FILE", "subject_id", "drug", "starttime", "weight_kg", "crcl_ml_min"]].rename(columns={"weight_kg": "old_weight_kg", "crcl_ml_min": "old_crcl"})
C["new_weight_kg"] = new_w[chg].map(lambda v: "" if pd.isna(v) else "%g" % v).values; C["new_crcl"] = new_crcl[chg.values]
C["change"] = np.where(C.old_weight_kg == "", "weight gained", np.where(C.new_weight_kg == "", "weight lost", "weight changed"))
C.to_csv(OUTD + "/weight_changes.csv", index=False)
old_crcl_n = int((D.crcl_ml_min != "").sum())
D["weight_kg"] = new_w.map(lambda v: "" if pd.isna(v) else "%g" % v).values; D["crcl_ml_min_original"] = new_orig; D["crcl_ml_min"] = new_crcl
D.to_csv(OUT + "/orders_weight.csv", index=False)
pd.DataFrame({"ROW_NUMBER_IN_FILE": D.ROW_NUMBER_IN_FILE.values, "weight_date": new_date.dt.strftime("%Y-%m-%d").fillna("").values}).to_csv(OUTD + "/weight_dates.csv", index=False)   # used by make_tables_figures.py (weight age)
wa = ((st.dt.normalize().values - new_date.values) / np.timedelta64(1, "D")); wa = pd.Series(wa)[new_w.notna().values]
rep += [("orders", len(D)), ("orders whose weight changed", int(chg.sum()))] + [("  " + k, int(v)) for k, v in C.change.value_counts().items()] + [
    ("orders with weight: old", int(old_w.notna().sum())), ("orders with weight: new", int(new_w.notna().sum())),
    ("orders with CrCl: old", old_crcl_n),
    ("orders with CrCl: new", int((pd.Series(new_crcl) != "").sum())), ("orders whose CrCl changed", int((C.old_crcl != C.new_crcl).sum())),
    ("weight age days: median", float(wa.median())), ("weight age days: 25th percentile", float(wa.quantile(.25))), ("weight age days: 75th percentile", float(wa.quantile(.75))),
    ("weight older than 365 days: orders", int((wa > 365).sum()))]
R = pd.DataFrame(rep, columns=["what", "count"]); R.to_csv(OUTD + "/weight_rule_report.csv", index=False); print(R.to_string(index=False))
