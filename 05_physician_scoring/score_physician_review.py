#!/usr/bin/env python3
"""score_physician_review.py (5 Dec 2026) - scores the returned physician review workbook (PHYSICIAN_WORKBOOK in config.yaml)
against the engine. Read only: no engine, STABLE or existing output is changed. Writes OUTPUT_DIR/physician_review/ (refuses to overwrite).
Private inputs (not distributed; contain review cards built from MIMIC-IV): PHYSICIAN_WORKBOOK, PHYSICIAN_KEY_BUILD, PHYSICIAN_KEY_FINAL, PHYSICIAN_BUILD_ENGINE_RESULTS.
Engine answers:
  BUILD key = PHYSICIAN_KEY_BUILD (the blinded key written with this workbook; = the engine version used to build the cards, results in PHYSICIAN_BUILD_ENGINE_RESULTS)
  FINAL key = PHYSICIAN_KEY_FINAL (= the engine in the paper; reasons from engine/ORDER_RESULTS.csv)
Rules (from the request):
  Q2 dose: text with 'inside'/'within' -> INSIDE, else 'above' -> ABOVE, else 'below' -> BELOW, 'none'/'cannot tell' -> UNDECIDABLE. Cards 6, 32, 33 -> INSIDE.
     'insode' (card 48) is read as a typo of 'inside'. Cards whose answer names two directions for different rows are flagged MIXED (sensitivity without them).
  Dose scoring: positive = physician ABOVE/BELOW, negative = INSIDE, UNDECIDABLE excluded. Engine WARN/CRITICAL is TP only with the same direction;
     a positive with the engine in the other direction, inside (PASS/INFO) or NOT CHECKED = FN. A negative with WARN/CRITICAL = FP; with PASS/INFO = TN;
     with NOT CHECKED = TN (no flag raised) - counted and reported separately.
  Indication (sheet 2): positive = physician Yes, Not sure excluded; engine positive = ind_status 'MATCHED'.
  Sheet 1 Q1: every 'Row N' parsed; engine-matched card rows = rows whose STABLE indication text maps to a disease group the admission has
     (indication_map.py, all of the admission's diagnoses), when the engine status is MATCHED; prophylaxis rows when 'PROPHYLAXIS assumed'.
Wilson 95% CIs; F1 CI = Wilson on 2TP/(2TP+FP+FN) (approximation)."""
import os, re, sys, math, numpy as np, pandas as pd, openpyxl
import sys as _sys0, os as _os0; _sys0.path.insert(0, _os0.path.join(_os0.path.dirname(_os0.path.abspath(__file__)), "..")); import pulse_config as C
if not all((C.PHYSICIAN_WORKBOOK, C.PHYSICIAN_KEY_BUILD, C.PHYSICIAN_KEY_FINAL, C.PHYSICIAN_BUILD_ENGINE_RESULTS)):
    print("physician review inputs not set in config.yaml: step 05 skipped"); sys.exit(0)
OUT = C.PHYSICIAN_DIR; WB = C.PHYSICIAN_WORKBOOK; os.makedirs(OUT, exist_ok=True)
from indication_map import stable_groups, patient_groups
FILES = ["sheet1_dose_scored.csv", "sheet1_indication_rows.csv", "sheet2_indication_scored.csv", "metrics.csv", "disagreements.csv", "q3_notes.csv", "crcl_sex_check.txt", "crosstab_dose_112.csv", "PHYSICIAN_REVIEW_SUMMARY.md"]
for f in FILES:
    if os.path.exists(OUT + "/" + f): sys.exit("exists, not overwritten: " + f)
TRUNC_USER = [15, 17, 20, 21, 22, 23, 31, 33, 34, 52, 53, 54]
# ---------------- workbook ----------------
wb = openpyxl.load_workbook(WB, data_only=True)
def rows(s): return [r for r in wb[s].iter_rows(min_row=8, values_only=True) if r[0] is not None and str(r[0]).strip() != "EX"]
S1 = pd.DataFrame([{"card": int(float(r[0])), "order_text": r[1], "patient_text": r[2], "dx_text": str(r[3]), "rows_text": str(r[4]), "q1_raw": "" if r[5] is None else str(r[5]),
                    "q2_raw": "" if r[6] is None else str(r[6]), "q3_raw": " | ".join(str(v) for v in r[7:10] if v is not None)} for r in rows("1 Check the orders")])
S2 = pd.DataFrame([{"card": int(float(r[0])), "drug_text": r[1], "stable_inds": str(r[2]), "dx_text": str(r[3]), "q1_raw": "" if r[4] is None else str(r[4]), "q2_raw": "" if r[5] is None else str(r[5])} for r in rows("2 Check the diseases")])
assert len(S1) == 112 and S1.card.tolist() == list(range(1, 113)) and len(S2) == 60 and S2.card.tolist() == list(range(1, 61))
S1["trunc_card"] = S1.dx_text.str.contains("more diagnoses"); S2["trunc_card"] = S2.dx_text.str.contains("more diagnoses")
# ---------------- keys ----------------
KB = pd.read_csv(C.PHYSICIAN_KEY_BUILD, dtype=str, keep_default_na=False)
KF = pd.read_csv(C.PHYSICIAN_KEY_FINAL, dtype=str, keep_default_na=False)
for K in (KB, KF): K["card"] = K.card.astype(int)
ORD = pd.read_csv(C.ENGINE_DIR + "/ORDER_RESULTS.csv", dtype=str, keep_default_na=False, usecols=["ROW_NUMBER_IN_FILE", "drug", "route_clean", "priority", "comparison", "reason", "ind_status", "groups_found", "kidney_status", "stable_daily_low", "stable_daily_high", "written_daily_maximum", "daily_dose", "gap_notes"])
ORD = ORD[ORD.ROW_NUMBER_IN_FILE.isin(set(KF.ROW_NUMBER_IN_FILE))]
O8 = pd.read_csv(C.PHYSICIAN_BUILD_ENGINE_RESULTS, dtype=str, keep_default_na=False, usecols=["ROW_NUMBER_IN_FILE", "reason"]); O8 = O8[O8.ROW_NUMBER_IN_FILE.isin(set(KB.ROW_NUMBER_IN_FILE))]
DL = pd.read_csv(C.ORDERS_CSV, dtype=str, keep_default_na=False, usecols=["ROW_NUMBER_IN_FILE", "diagnosis_line"]); DL = DL[DL.ROW_NUMBER_IN_FILE.isin(set(KF.ROW_NUMBER_IN_FILE))]
def eng_cat(p, c):
    if p in ("PASS", "INFO"): return "INSIDE"
    if p in ("WARN", "CRITICAL"): return "ABOVE" if c.startswith("ABOVE") else ("BELOW" if "BELOW" in c else "?")
    return "NOT CHECKED"
# ---------------- Q2 normalisation ----------------
def norm_q2(card, t):
    s = t.lower().replace("insode", "inside")
    if card in (6, 32, 33): return "INSIDE"
    if "inside" in s or "within" in s: return "INSIDE"
    if "above" in s: return "ABOVE"
    if "below" in s: return "BELOW"
    if s.strip() in ("none", "") or "cannot tell" in s: return "UNDECIDABLE"
    return "UNPARSED"
def dirs(t):
    s = t.lower().replace("insode", "inside"); return {k for k, ws in (("INSIDE", ("inside", "within")), ("ABOVE", ("above",)), ("BELOW", ("below",))) if any(w in s for w in ws)}
S1["phys"] = [norm_q2(c, t) for c, t in zip(S1.card, S1.q2_raw)]
S1["mixed"] = [len(dirs(t)) > 1 and c not in (6, 32, 33) for c, t in zip(S1.card, S1.q2_raw)]
assert (S1.phys != "UNPARSED").all(), S1[S1.phys == "UNPARSED"]
S1 = S1.merge(KB[KB.sheet == "sheet1"][["card", "ROW_NUMBER_IN_FILE", "drug", "engine_priority", "engine_comparison", "engine_ind_status"]].rename(columns={"engine_priority": "build_label", "engine_comparison": "build_comparison", "engine_ind_status": "build_ind_status"}), on="card", validate="1:1")
S1 = S1.merge(KF[KF.sheet == "sheet1"][["card", "ROW_NUMBER_IN_FILE", "engine_priority", "engine_comparison"]].rename(columns={"engine_priority": "final_label", "engine_comparison": "final_comparison"}), on=["card", "ROW_NUMBER_IN_FILE"], validate="1:1")
S1 = S1.merge(ORD.drop(columns=["drug", "priority", "comparison"]).rename(columns={"reason": "final_reason", "ind_status": "final_ind_status"}), on="ROW_NUMBER_IN_FILE", how="left", validate="1:1")
S1 = S1.merge(O8.rename(columns={"reason": "build_reason"}), on="ROW_NUMBER_IN_FILE", how="left", validate="1:1").merge(DL, on="ROW_NUMBER_IN_FILE", how="left", validate="1:1")
assert S1.final_reason.notna().all() and S1.diagnosis_line.notna().all()
assert all(d.lower() in str(t).lower() for d, t in zip(S1.drug, S1.order_text)), "card drug does not match key"
for k in ("build", "final"): S1[k + "_cat"] = [eng_cat(p, c) for p, c in zip(S1[k + "_label"], S1[k + "_comparison"])]
def outcome(ph, eng):
    if ph == "UNDECIDABLE": return "excluded (undecidable)"
    if ph in ("ABOVE", "BELOW"): return "TP" if eng == ph else "FN"
    return "FP" if eng in ("ABOVE", "BELOW") else "TN"
for k in ("build", "final"):
    S1[k + "_outcome"] = [outcome(p, e) for p, e in zip(S1.phys, S1[k + "_cat"])]
    S1[k + "_agree"] = [(p == e) or (p == "UNDECIDABLE" and e == "NOT CHECKED") for p, e in zip(S1.phys, S1[k + "_cat"])]
# ---------------- metrics ----------------
def wil(k, n, z=1.959964):
    if n == 0: return (np.nan, np.nan, np.nan)
    p = k / n; d = 1 + z * z / n; c = (p + z * z / (2 * n)) / d; h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d; return (100 * p, 100 * (c - h), 100 * (c + h))
def fmt(k, n):
    p, lo, hi = wil(k, n); return "n/a (0/0)" if n == 0 else "%d/%d = %.1f%% (%.1f–%.1f)" % (k, n, p, lo, hi)
MET = []
def metrics(name, tp, fp, fn, tn, extra=None):
    r = {"analysis": name, "TP": tp, "FP": fp, "FN": fn, "TN": tn, "n": tp + fp + fn + tn, "sensitivity": fmt(tp, tp + fn), "specificity": fmt(tn, tn + fp), "precision": fmt(tp, tp + fp),
         "NPV": fmt(tn, tn + fn), "F1": fmt(2 * tp, 2 * tp + fp + fn), "accuracy": fmt(tp + tn, tp + fp + fn + tn)}
    r.update(extra or {}); MET.append(r); return r
def dose_block(df, tag):
    for k in ("build", "final"):
        o = df[k + "_outcome"]; c = lambda x: int((o == x).sum())
        nc_neg = int(((df.phys == "INSIDE") & (df[k + "_cat"] == "NOT CHECKED")).sum()); nc_pos = int((df.phys.isin(["ABOVE", "BELOW"]) & (df[k + "_cat"] == "NOT CHECKED")).sum())
        wrongdir = int((df.phys.isin(["ABOVE", "BELOW"]) & df[k + "_cat"].isin(["ABOVE", "BELOW"]) & (df.phys != df[k + "_cat"])).sum())
        und = df[df.phys == "UNDECIDABLE"]
        metrics("DOSE %s | %s key" % (tag, k), c("TP"), c("FP"), c("FN"), c("TN"),
                {"excluded_undecidable": len(und), "undecidable_engine_labels": "; ".join("%s %d" % (a, b) for a, b in und[k + "_label"].value_counts().items()),
                 "NOT_CHECKED_on_negative(counted TN)": nc_neg, "NOT_CHECKED_on_positive(FN)": nc_pos, "wrong_direction(FN)": wrongdir,
                 "overall_agreement_all_cards": fmt(int(df[k + "_agree"].sum()), len(df)),
                 "above_only_sensitivity": fmt(int(((df.phys == "ABOVE") & (df[k + "_cat"] == "ABOVE")).sum()), int((df.phys == "ABOVE").sum())),
                 "below_only_sensitivity": fmt(int(((df.phys == "BELOW") & (df[k + "_cat"] == "BELOW")).sum()), int((df.phys == "BELOW").sum()))})
dose_block(S1, "all 112 cards")
dose_block(S1[~S1.card.isin(TRUNC_USER)], "excl. 12 truncated cards (user list)")
dose_block(S1[~S1.mixed], "excl. %d MIXED-answer cards" % S1.mixed.sum())
dose_block(S1[~S1.trunc_card], "excl. all %d sheet-1 cards with truncated diagnoses" % S1.trunc_card.sum())
# ---------------- sheet 1 Q1 rows ----------------
SD = pd.read_excel(C.KB_PATH, sheet_name="Indication-Based Dosing"); SD.columns = [" ".join(str(c).split()) for c in SD.columns]
PRO = {(str(g).lower().strip(), " ".join(str(i).split())[:70].lower()) for g, i, p in zip(SD.Generic, SD.Indication, SD["VTE prophylaxis row"].fillna("")) if str(p).strip().upper() == "YES"}
def card_rows(t):
    out = {}
    for m in re.finditer(r"^Row (\d+) - (.*?) \| age", t, re.M): out[int(m.group(1))] = m.group(2).strip()
    return out
def phys_rows(t): return sorted({int(x) for x in re.findall(r"row\s*(\d+)", t, re.I)})
R1 = []
for x in S1.itertuples():
    cr_ = card_rows(x.rows_text); pr = phys_rows(x.q1_raw); pc = patient_groups(x.diagnosis_line)
    st = x.final_ind_status
    if st.startswith("MATCHED"): em = sorted(i for i, t in cr_.items() if stable_groups(t) & pc)
    elif st.startswith("PROPHYLAXIS"): em = sorted(i for i, t in cr_.items() if (x.drug.lower(), " ".join(t.split())[:70].lower()) in PRO)
    else: em = []
    # does the text after 'Row N' name the card's row N?
    named_ok = []
    for m in re.finditer(r"row\s*(\d+)\s*[-—–:]?\s*([^\n|]*)", x.q1_raw, re.I):
        n_, nm = int(m.group(1)), re.sub(r"\(.*?\)|[^a-z ]", "", m.group(2).lower()).strip()
        ct = re.sub(r"[^a-z ]", "", cr_.get(n_, "").lower()).strip()
        named_ok.append(bool(ct) and (not nm or nm[:12] in ct or ct[:12] in nm))
    cat = ("engine matched, physician chose rows: " + ("OVERLAP" if set(em) & set(pr) else "NO OVERLAP")) if em and pr else ("engine matched, physician None" if em else ("engine no match, physician chose rows" if pr else "both: no indication"))
    R1.append({"card": x.card, "drug": x.drug, "engine_ind_status": st, "engine_groups": x.groups_found, "card_rows_n": len(cr_), "engine_matched_rows": ";".join(map(str, em)),
               "engine_matched_inds": "; ".join(cr_[i] for i in em), "physician_rows": ";".join(map(str, pr)), "physician_q1_raw": x.q1_raw.strip(),
               "physician_row_names_match_card": all(named_ok) if named_ok else "", "category": cat, "trunc_card": x.trunc_card})
R1 = pd.DataFrame(R1)
# ---------------- sheet 2 ----------------
def n_q1(t):
    w = t.strip().split()[0].lower() if t.strip() else ""
    return {"yes": "YES", "no": "NO", "not": "NOT SURE"}.get(w, "UNPARSED")
S2["phys"] = S2.q1_raw.map(n_q1); assert (S2.phys != "UNPARSED").all()
S2["phys_note"] = [re.sub(r"^\s*(yes|no|not sure)\s*", "", t, flags=re.I).strip() for t in S2.q1_raw]
S2 = S2.merge(KB[KB.sheet == "sheet2"][["card", "ROW_NUMBER_IN_FILE", "drug", "engine_ind_status", "engine_low_or_groups"]].rename(columns={"engine_ind_status": "build_ind_status", "engine_low_or_groups": "build_groups"}), on="card", validate="1:1")
S2 = S2.merge(KF[KF.sheet == "sheet2"][["card", "ROW_NUMBER_IN_FILE", "engine_ind_status", "engine_priority"]].rename(columns={"engine_ind_status": "final_ind_status", "engine_priority": "final_label"}), on=["card", "ROW_NUMBER_IN_FILE"], validate="1:1")
S2 = S2.merge(ORD[["ROW_NUMBER_IN_FILE", "route_clean", "groups_found", "reason"]], on="ROW_NUMBER_IN_FILE", how="left", validate="1:1")
assert all(d.lower() in str(t).lower() for d, t in zip(S2.drug, S2.drug_text))
# STABLE indications the engine could match (drug + route, rows with a frequency), with their groups: explains disagreements
def rc(x):
    x = str(x or "").lower()
    for k, p in (("IM", r"intram|\bim\b"), ("SC", r"subcut|\bsc\b|\bsq\b|\bsubq\b"), ("SL", r"lingual|\bsl\b"), ("TD", r"patch|transderm|topical|ointment|\btd\b|\btp\b"),
                 ("ORAL", r"oral|\bpo\b|tablet|capsule|release|\bsol\b|\bng\b|\bog\b|\bgt\b|granule"), ("IV", r"intraven|infusion|bolus|\biv\b|\bivp\b|ivpca|drip")):
        if re.search(p, x) and not (k == "SC" and "oral" in x): return k
    return "OTHER" if x.strip() and x != "nan" else ""
SD2 = SD[SD["Record source"].fillna("").astype(str).str.strip() != "FDA label rule"].copy(); SD2["rt"] = SD2.Route.map(rc); SD2["_g"] = SD2.Generic.astype(str).str.lower().str.strip()
SD2 = SD2[SD2[["Single Frequency", "Min Frequency", "Max Frequency"]].apply(pd.to_numeric, errors="coerce").notna().any(axis=1)]
def route_inds(d, r):
    s = SD2[(SD2._g == d.lower()) & SD2.rt.isin([r, ""])]
    return "; ".join("%s [%s]" % (i, ", ".join(sorted(stable_groups(i))) or "no group") for i in s.Indication.astype(str).str.strip().unique())
S2["engine_route_indications(groups)"] = [route_inds(d, r) for d, r in zip(S2.drug, S2.route_clean)]
for k in ("build", "final"): S2[k + "_match"] = S2[k + "_ind_status"].str.startswith("MATCHED")
def ind_block(df, tag):
    for k in ("build", "final"):
        d = df[df.phys != "NOT SURE"]; y, m = d.phys == "YES", d[k + "_match"]
        metrics("INDICATION sheet 2 %s | %s key" % (tag, k), int((y & m).sum()), int((~y & m).sum()), int((y & ~m).sum()), int((~y & ~m).sum()),
                {"excluded_not_sure": int((df.phys == "NOT SURE").sum()), "overall_agreement_all_cards": fmt(int(((df.phys == "YES") == df[k + "_match"]).where(df.phys != "NOT SURE", False).sum()), len(df))})
ind_block(S2, "all 60 cards")
ind_block(S2[~S2.card.isin(TRUNC_USER)], "excl. the 12 listed card numbers")
ind_block(S2[~S2.trunc_card], "excl. all %d sheet-2 cards with truncated diagnoses" % S2.trunc_card.sum())
# ---------------- CrCl sex check on the data ----------------
V = pd.read_csv(C.ORDERS_CSV, dtype=str, keep_default_na=False, usecols=["subject_id", "age_at_order", "weight_kg", "creatinine_mg_dl", "crcl_ml_min_original"])
PT = pd.read_csv(C.EXTRACTION_DIR + "/2_patients_extraction.csv", usecols=["subject_id", "gender"], dtype=str).drop_duplicates("subject_id").set_index("subject_id")["gender"]
N_ = lambda s: pd.to_numeric(s, errors="coerce"); V = V[V.crcl_ml_min_original != ""]
sx = V.subject_id.map(PT).fillna("").str.upper()
cg_sex = ((140 - N_(V.age_at_order)) * N_(V.weight_kg) / (72 * N_(V.creatinine_mg_dl)) * np.where(sx == "F", 0.85, 1.0)).round(1)
cg_nosex = ((140 - N_(V.age_at_order)) * N_(V.weight_kg) / (72 * N_(V.creatinine_mg_dl))).round(1)
co = N_(V.crcl_ml_min_original); f = sx == "F"
ok_sex = (np.abs(cg_sex - co) <= 0.11); ok_ns = (np.abs(cg_nosex - co) <= 0.11)
CRCL = ["CrCl sex factor (Cockcroft-Gault x 0.85 for women):",
        "  01_preprocessing/build_orders.py: cg = (140 - D[\"age_at_order\"]) * D[\"weight_kg\"] / (72 * cr) * np.where(ch[\"gender\"].str.upper() == \"F\", 0.85, 1.0)",
        "  01_preprocessing/patient_weight.py (CrCl recomputed for orders whose weight changed): sexf = np.where(D.subject_id.map(PT).fillna(\"\").str.upper() == \"F\", 0.85, 1.0); then: cg = ((140 - age) * new_w / (72 * cr) * sexf)",
        "  01_preprocessing/kidney_features.py does not recompute CrCl (only blanks it when creatinine is older than 7 days). The engine reads crcl_ml_min as given.",
        "Check on the final order file (%d merged orders with a CrCl; women %d, men %d):" % (len(V), int(f.sum()), int((sx == "M").sum())),
        "  women: stored CrCl = formula WITH x0.85 (+-0.1): %d of %d (%.2f%%); = formula WITHOUT: %d" % (int((ok_sex & f).sum()), int(f.sum()), 100 * (ok_sex & f).sum() / f.sum(), int((ok_ns & f).sum())),
        "  men:   stored CrCl = formula: %d of %d (%.2f%%)" % (int((ok_sex & ~f).sum()), int((~f).sum()), 100 * (ok_sex & ~f).sum() / (~f).sum())]
open(OUT + "/crcl_sex_check.txt", "w").write("\n".join(CRCL) + "\n")
# ---------------- disagreements, Q3 ----------------
DIS = []
for x in S1.itertuples():
    for k in ("build", "final"):
        if not getattr(x, k + "_agree"):
            DIS.append({"sheet": "1 dose", "card": x.card, "key": k, "drug": x.drug, "physician": x.phys, "physician_raw": x.q2_raw.strip()[:300], "engine_label": getattr(x, k + "_label"),
                        "engine_comparison": getattr(x, k + "_comparison"), "outcome": getattr(x, k + "_outcome"), "engine_reason": getattr(x, k + "_reason"),
                        "engine_range_final(low-high, written max)": "%s-%s, %s" % (x.stable_daily_low, x.stable_daily_high, x.written_daily_maximum or "-"), "daily_dose": x.daily_dose,
                        "engine_ind_status_final": x.final_ind_status, "kidney_status_final": x.kidney_status, "mixed_answer": x.mixed, "truncated_card": x.trunc_card})
for _, x in S2.iterrows():
    if x["phys"] == "NOT SURE": continue
    for k in ("build", "final"):
        if (x["phys"] == "YES") != x[k + "_match"]:
            DIS.append({"sheet": "2 indication", "card": x["card"], "key": k, "drug": x["drug"], "physician": x["phys"], "physician_raw": x["q1_raw"].strip()[:300] + (" | Q2: " + x["q2_raw"].strip() if x["q2_raw"].strip() else ""),
                        "engine_label": x[k + "_ind_status"], "engine_comparison": "", "outcome": "FN" if x["phys"] == "YES" else "FP",
                        "engine_reason": "patient groups: %s | engine-eligible STABLE indications for %s: %s" % (x["groups_found"] or "none", x["route_clean"], x["engine_route_indications(groups)"]),
                        "engine_range_final(low-high, written max)": "", "daily_dose": "", "engine_ind_status_final": x["final_ind_status"], "kidney_status_final": "", "mixed_answer": "", "truncated_card": x["trunc_card"]})
DIS = pd.DataFrame(DIS)
Q3 = S1[S1.q3_raw.str.strip() != ""][["card", "drug", "q3_raw", "phys", "final_label", "final_comparison", "stable_daily_low", "stable_daily_high"]]
# ---------------- save ----------------
# ---- Figure 4: physician verdict x engine label, all 112 dose cards (final key); WARN split by direction (every CRITICAL is above the range)
def _eng(l, c): return ("WARN-above" if c.startswith("ABOVE") else "WARN-below" if "BELOW" in c else "WARN-?") if l == "WARN" else l
_R, _C = ["INSIDE", "BELOW", "ABOVE", "UNDECIDABLE"], ["PASS", "INFO", "WARN-below", "WARN-above", "CRITICAL", "NOT CHECKED"]
_e = [_eng(l, c) for l, c in zip(S1.final_label, S1.final_comparison)]; assert len(S1) == 112 and set(_e) <= set(_C) and set(S1.phys) <= set(_R)
XT = pd.crosstab(pd.Categorical(S1.phys, _R), pd.Categorical(_e, _C), dropna=False)
XT.index = ["INSIDE", "BELOW", "ABOVE", "UNDECIDABLE (\"None\")"]; XT.index.name = "physician"; XT.columns.name = None
XT["Total"] = XT.sum(axis=1); XT.loc["Total"] = XT.sum(); XT.to_csv(OUT + "/crosstab_dose_112.csv")
S1.drop(columns=["diagnosis_line"]).to_csv(OUT + "/sheet1_dose_scored.csv", index=False); R1.to_csv(OUT + "/sheet1_indication_rows.csv", index=False)
S2.to_csv(OUT + "/sheet2_indication_scored.csv", index=False); M = pd.DataFrame(MET); M.to_csv(OUT + "/metrics.csv", index=False)
DIS.to_csv(OUT + "/disagreements.csv", index=False); Q3.to_csv(OUT + "/q3_notes.csv", index=False)
print(M.to_string()); print("\n".join(CRCL)); print(R1.category.value_counts().to_string()); print("Q3:", Q3[["card", "drug", "q3_raw"]].to_string())
print("mixed cards:", S1[S1.mixed][["card", "drug", "q2_raw", "phys", "final_cat"]].to_string())
print("phys:", S1.phys.value_counts().to_dict(), "| sheet2:", S2.phys.value_counts().to_dict())
print("row names not matching card rows:", R1[R1.physician_row_names_match_card == False][["card", "physician_q1_raw"]].to_string())
