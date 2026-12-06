#!/usr/bin/env python3
"""make_tables_figures.py - the paper's numbers, tables and figure data from ONE run of this release.
Derived from the original paper-numbers script; its sections on the seeded-error test, the maximum-dose baseline and the potassium signal
are not part of this release and were removed. Every number is computed from the files, nothing is typed in.
Inputs (OUTPUT_DIR): engine/ORDER_RESULTS.csv, preprocessing/orders/orders.csv, preprocessing/weight/weight_dates.csv,
  context_ablation/context_inputs_table.csv (step 04), physician_review/metrics.csv (step 05, optional), PHYSICIAN_KEY_FINAL (optional).
Outputs (OUTPUT_DIR/tables_figures/): PAPER_NUMBERS.txt, label_distribution.csv (results: label distribution),
  context_inputs_table.csv (copy of the step-04 table), physician_confusion_matrices.csv (data of the confusion-matrix figure, if step 05 ran)."""
import os, sys, shutil, pandas as pd
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")); import pulse_config as C
T = C.TABLES_DIR; os.makedirs(T, exist_ok=True)
out = []
def say(s=""): print(s); out.append(s)
pc = lambda a, b: "%s (%.1f%%)" % (format(int(a), ","), 100 * a / b)
R = pd.read_csv(C.ENGINE_DIR + "/ORDER_RESULTS.csv", dtype=str, keep_default_na=False)
I = pd.read_csv(C.ORDERS_CSV, usecols=["ROW_NUMBER_IN_FILE", "weight_kg", "crcl_ml_min", "crcl_ml_min_original", "kidney_unstable", "starttime"], dtype=str, keep_default_na=False)
n = len(R); say("ORDERS %s | patients %s | admissions %s" % (format(n, ","), format(R.subject_id.nunique(), ","), format(R.hadm_id.nunique(), ",")))
LAB = ["PASS", "INFO", "WARN", "CRITICAL", "NOT CHECKED"]
for lab in LAB: say("  %-12s %s" % (lab, pc((R.priority == lab).sum(), n)))
pd.DataFrame([(lab, int((R.priority == lab).sum()), round(100 * (R.priority == lab).sum() / n, 1)) for lab in LAB], columns=["label", "orders", "percent"]).to_csv(T + "/label_distribution.csv", index=False)
say("ABOVE %s | BELOW %s" % (format(R.comparison.str.startswith("ABOVE").sum(), ","), format(R.comparison.str.startswith("BELOW").sum(), ",")))
s = R.ind_status; say("INDICATION matched %s | prophylaxis %s (heparin %s) | no indication matched %s | no disease group %s" % tuple(format(int(x), ",") for x in (
    s.str.startswith("MATCHED").sum(), s.str.startswith("PROPHYLAXIS").sum(), (s.str.startswith("PROPHYLAXIS") & (R.drug == "Heparin")).sum(), s.str.startswith("no STABLE").sum(), s.str.startswith("no disease").sum())))
ks = R.kidney_status; say("KIDNEY renal rows used %s | renal rows only for another indication (normal rows, PASS if in range; gap note) %s" % (format(ks.str.startswith("KIDNEY BAND USED").sum(), ","), format(ks.str.startswith("renal rows fit").sum(), ",")))
say("  renal rows used by Stage B mode: " + str(ks[ks.str.startswith("KIDNEY BAND USED")].str.extract(r"\((.*)\)")[0].value_counts().to_dict()))
nc = R[R.priority == "NOT CHECKED"].reason.value_counts(); say("NOT CHECKED reasons (%s):" % format(nc.sum(), ","))
for k, v in nc.head(7).items(): say("  %s  %s" % (pc(v, nc.sum()), k[:110]))
info = R[R.priority == "INFO"].reason; say("INFO reasons (%s; an order can have several):" % format(len(info), ","))
for k, lab in [("no disease matched", "no indication matched"), ("CrCl missing or unstable: renal rows added", "CrCl missing or unstable: renal rows added"), ("one-sided", "one-sided range"), ("label rule not checked", "label rule not checked"),
               ("another indication", "renal rows only for another indication"), ("age missing", "age missing"), ("age above", "age above every group"), ("no STABLE row for this age", "no row for this age"), ("do not overlap", "disease ranges do not overlap")]:
    say("  %-40s %s" % (lab, pc(info.str.contains(k, regex=False).sum(), len(info))))
G = R.gap_notes[R.gap_notes != ""].str.split("; ").explode(); say("GAP NOTES (logged only): " + str(G.value_counts().to_dict()) + " | in-range orders with a note: " + format(int(((R.gap_notes != "") & R.priority.isin(["PASS", "INFO"])).sum()), ","))
say("KIDNEY STEP: " + str(ks.str.replace(r" \(.*\)$", "", regex=True).value_counts().to_dict()))
cm = ks.str.startswith("CrCl missing: normal and renal rows combined"); say("CrCl MISSING, renal rows combined: %s orders | PASS/INFO %s | WARN %s | CRITICAL %s" % (format(cm.sum(), ","), format((cm & R.priority.isin(["PASS", "INFO"])).sum(), ","), format((cm & (R.priority == "WARN")).sum(), ","), format((cm & (R.priority == "CRITICAL")).sum(), ",")))
f = lambda m: pc(m.sum(), n)
say("INPUTS weight %s | CrCl %s | CrCl blanked (>7 d) %s | unstable %s" % (f(I.weight_kg != ""), f(I.crcl_ml_min != ""), f((I.crcl_ml_min_original != "") & (I.crcl_ml_min == "")), f(I.kidney_unstable == "YES")))
WD = C.WEIGHT_DIR + "/weight_dates.csv"
if os.path.exists(WD):
    W = pd.read_csv(WD, dtype=str, keep_default_na=False); J = I.merge(W, on="ROW_NUMBER_IN_FILE", how="left"); J = J[J.weight_kg != ""]
    age = (pd.to_datetime(J.starttime).dt.normalize() - pd.to_datetime(J.weight_date)).dt.days
    say("WEIGHT AGE (orders with a weight, %s): median %d days, IQR %d-%d | same day %s | > 365 days %s" % (format(len(age), ","), age.median(), age.quantile(.25), age.quantile(.75), pc((age == 0).sum(), len(age)), pc((age > 365).sum(), len(age))))
# ---- context-input table (step 04)
CT = C.ABLATION_DIR + "/context_inputs_table.csv"
if os.path.exists(CT): shutil.copyfile(CT, T + "/context_inputs_table.csv"); say("CONTEXT-INPUT TABLE: copied from context_ablation/context_inputs_table.csv")
else: say("CONTEXT-INPUT TABLE: not available (run 04_context_ablation first)")
# ---- physician review (step 05, private inputs)
MF = C.PHYSICIAN_DIR + "/metrics.csv"
if os.path.exists(MF):
    M = pd.read_csv(MF, dtype=str, keep_default_na=False)
    P = M[M.analysis.isin(["DOSE all 112 cards | final key", "INDICATION sheet 2 all 60 cards | final key"])][["analysis", "TP", "FP", "FN", "TN", "n", "sensitivity", "specificity", "precision", "F1"]]
    P.to_csv(T + "/physician_confusion_matrices.csv", index=False); say("PHYSICIAN CONFUSION MATRICES (figure data, final key):"); [say("  " + " | ".join(map(str, r))) for r in P.itertuples(index=False)]
else: say("PHYSICIAN CONFUSION MATRICES: not available (step 05 needs the private review inputs)")
if C.PHYSICIAN_KEY_FINAL and os.path.exists(C.PHYSICIAN_KEY_FINAL):
    A = pd.read_csv(C.PHYSICIAN_KEY_FINAL, dtype=str, keep_default_na=False); Rr = R.set_index("ROW_NUMBER_IN_FILE")
    ok = A.ROW_NUMBER_IN_FILE.isin(Rr.index); A2 = A[ok]; r = Rr.loc[A2.ROW_NUMBER_IN_FILE]
    say("PHYSICIAN CARDS %d (present in this run: %d) | same label as the key: %d" % (len(A), ok.sum(), (A2.engine_priority.values == r.priority.values).sum()))
    s1 = A[A.sheet == "sheet1"]; s2 = A[A.sheet == "sheet2"]
    say("  sheet 1 (orders) %d: flagged %d %s | not flagged %d" % (len(s1), s1.engine_priority.isin(["WARN", "CRITICAL"]).sum(), s1.engine_priority.value_counts().to_dict(), (~s1.engine_priority.isin(["WARN", "CRITICAL"])).sum()))
    say("  sheet 2 (indications) %d: %s" % (len(s2), s2.engine_ind_status.str.split(":").str[0].value_counts().to_dict()))
open(T + "/PAPER_NUMBERS.txt", "w").write("\n".join(out) + "\n"); print("written", T)
