#!/usr/bin/env python3
"""analyse_context_inputs.py (5 Dec 2026) - how each patient-context input (route, age, weight, CrCl, indication, loading period)
affects the PULSE-Rx audit labels on the final cohort (the engine run, 1,779,883 orders).
Part 1 (descriptive): runs/full = pulse_rx_engine_ablate.py with ABLATE unset, verified byte-identical to the engine run (engine/)
  (verify_full_run.py), plus its EXTRA_PER_ORDER.csv (step row counts and 'input needed' flags that run_A does not save).
Part 2 (ablation): runs/<input>/ORDER_RESULTS.csv vs runs/full, joined on ROW_NUMBER_IN_FILE.
Outputs (OUTPUT_DIR/context_ablation/): context_inputs_table.csv, transitions_<input>.csv, CONTEXT_INPUTS_SUMMARY.md. Existing files are never overwritten."""
import os, sys, pandas as pd, numpy as np
import sys as _sys0, os as _os0; _sys0.path.insert(0, _os0.path.join(_os0.path.dirname(_os0.path.abspath(__file__)), "..")); import pulse_config as C
A = C.ABLATION_DIR; F = A + "/runs/full"
OUTS = [A + "/context_inputs_table.csv", A + "/CONTEXT_INPUTS_SUMMARY.md"]
for p in OUTS:
    if os.path.exists(p): sys.exit("exists, not overwritten: " + p)
if "REPRODUCED - ablations may run" not in open(A + "/logs/verify_full.txt").read(): sys.exit("full run not verified against the engine run: stop")
LAB = ["PASS", "INFO", "WARN", "CRITICAL", "NOT CHECKED"]; INPUTS = ["route", "age", "weight", "crcl", "indication", "loading"]
NAME = {"route": "route", "age": "age", "weight": "weight", "crcl": "CrCl (kidney function)", "indication": "indication", "loading": "loading period"}
O = pd.read_csv(F + "/ORDER_RESULTS.csv", dtype=str, keep_default_na=False)
X = pd.read_csv(F + "/EXTRA_PER_ORDER.csv", dtype=str, keep_default_na=False)
assert O.ROW_NUMBER_IN_FILE.is_unique and len(O) == len(X) == 1779883
O = O.merge(X.drop(columns=["kidney_unstable"]), on="ROW_NUMBER_IN_FILE", how="left", validate="1:1")
CR = pd.read_csv(C.ORDERS_CSV, usecols=["ROW_NUMBER_IN_FILE", "kidney_unstable", "creatinine_mg_dl"], dtype=str, keep_default_na=False)
O = O.merge(CR, on="ROW_NUMBER_IN_FILE", how="left", validate="1:1")
for c in ("n0", "n1", "n2", "n3", "n4", "n5", "n6"): O[c] = pd.to_numeric(O[c])
B = lambda c: O[c].astype(str).str.strip().eq("True")
N = len(O); pr = O.priority; rs = O.reason
has = lambda c: O[c].astype(str).str.strip().ne("")
wa, wb, cri = (pr == "WARN") & O.comparison.str.startswith("ABOVE"), (pr == "WARN") & O.comparison.str.contains("BELOW") & ~O.comparison.str.startswith("ABOVE"), pr == "CRITICAL"
info, nc = pr == "INFO", pr == "NOT CHECKED"
norow = nc & (rs == "no STABLE row left after age / weight / route")
lr_awc = info & rs.str.contains("label rule not checked") & rs.str.contains("age / weight / creatinine missing")   # label-rule criterion (age / weight / creatinine) unknown
lr_crcl = info & rs.str.contains("label rule not checked") & rs.str.contains("CrCl missing or unknown")
unst = O.kidney_unstable == "YES"
# route needed = the drug has STABLE dosing records (with a frequency, single-drug rows) for a route other than the order's: read from STABLE with the engine's own route rule
import re
def rcanon(x):            # copied from pulse_rx_engine.py
    x = str(x or "").lower().strip()
    if not x or x == "nan": return ""
    if re.search(r"intram|\bim\b", x): return "IM"
    if re.search(r"subcut|\bsc\b|\bsq\b|\bsubq\b", x) and "oral" not in x: return "SC"
    if re.search(r"lingual|\bsl\b", x): return "SL"
    if re.search(r"patch|transderm|topical|ointment|\btd\b|\btp\b", x): return "TD"
    if re.search(r"oral|\bpo\b|tablet|capsule|release|\bsol\b|\bng\b|\bog\b|\bgt\b|granule", x): return "ORAL"
    if re.search(r"intraven|infusion|bolus|\biv\b|\bivp\b|ivpca|drip", x): return "IV"
    return "OTHER"
SD = pd.read_excel(C.KB_PATH, sheet_name="Indication-Based Dosing"); SD.columns = [" ".join(str(c).split()) for c in SD.columns]
SD = SD[SD["Record source"].fillna("").astype(str).str.strip() != "FDA label rule"]
SD = SD[SD[["Single Frequency", "Min Frequency", "Max Frequency"]].apply(pd.to_numeric, errors="coerce").notna().any(axis=1)]
SD["_g"] = SD.Generic.astype(str).str.lower().str.strip(); SD["rt"] = SD.Route.map(rcanon)
RTS = {d: set(SD[SD._g.str.contains(r"(?<![a-z])" + re.escape(d) + r"(?![a-z])", regex=True) & ~SD._g.str.contains(r"/|\+| and ")].rt) - {""} for d in O.drug.str.lower().str.strip().unique()}
route_need = pd.Series([bool(RTS[d] - {r}) for d, r in zip(O.drug.str.lower().str.strip(), O.route_clean)], index=O.index)
D = {   # need, available, info, not checked, set range
 "route": dict(need=route_need, avail=has("route_clean"), info=pd.Series(False, index=O.index),
               nc=(norow & (O.n3 > 0) & (O.n4 == 0)) | (nc & rs.str.startswith("order route")), setr=O.n4 < O.n3),
 "age": dict(need=B("x_age_rows"), avail=has("age_at_order"), info=lr_awc & ~has("age_at_order"),
             nc=norow & (O.n1 > 0) & (O.n2 == 0), setr=B("x_age_rows") & (B("x_age_adult_removed") | O.age_note.str.startswith("age above"))),
 "weight": dict(need=B("x_wt_rows"), avail=has("weight_kg"), info=lr_awc & ~has("weight_kg"),
                nc=(nc & (rs == "weight missing: dose depends on weight")) | (norow & (O.n2 > 0) & (O.n3 == 0)),
                setr=(O.n3 < O.n2) | O.kinds.str.contains("B3 weight-based|U3 units per kg")),
 "crcl": dict(need=B("x_renal_allowed"), avail=has("crcl_ml_min") & ~unst, info=(info & rs.str.contains("CrCl missing or unstable: renal rows added")) | lr_crcl,
              nc=pd.Series(False, index=O.index), setr=O.kidney_status.str.startswith("KIDNEY BAND USED")),
 "indication": dict(need=B("x_ind_multi"), avail=has("groups_found"), info=info & rs.str.contains("no disease matched"),
                    nc=pd.Series(False, index=O.index), setr=O.ind_status.str.startswith("MATCHED") & ((O.n5 < O.n4) | O.ind_status.str.contains("label rule"))),
 "loading": dict(need=B("x_load_rows"), avail=has("course_day"), info=pd.Series(False, index=O.index), nc=pd.Series(False, index=O.index),
                 setr=B("x_load_rows") & O.loading_note.eq("loading rows used (inside STABLE loading period)")),
}
rows, extra, mats, md_mats = [], [], {}, []
for k in INPUTS:
    d = D[k]; nd = int(d["need"].sum()); s = d["setr"]
    row = {"input": NAME[k], "orders_needing_n": nd, "orders_needing_pct": round(100 * nd / N, 1),
           "available_pct": round(100 * (d["need"] & d["avail"]).sum() / nd, 1) if nd else "not available",
           "info_due_to_input": int(d["info"].sum()), "not_checked_due_to_input": int(d["nc"].sum()), "set_range_n": int(s.sum()),
           "warn_above": int((s & wa).sum()), "warn_below": int((s & wb).sum()), "critical": int((s & cri).sum())}
    if k == "crcl":
        row["crcl_missing_pct_of_needing"] = round(100 * (d["need"] & ~has("crcl_ml_min")).sum() / nd, 1)
        row["crcl_unstable_pct_of_needing"] = round(100 * (d["need"] & has("crcl_ml_min") & unst).sum() / nd, 1)
    p = A + "/runs/" + k + "/ORDER_RESULTS.csv"
    if os.path.exists(p) and open(A + "/logs/" + k + ".log").read().rstrip().endswith("done"):
        Q = pd.read_csv(p, dtype=str, keep_default_na=False, usecols=["ROW_NUMBER_IN_FILE", "priority", "comparison", "stable_daily_low", "stable_daily_high", "written_daily_maximum"])
        assert len(Q) == N and Q.ROW_NUMBER_IN_FILE.is_unique
        M = O[["ROW_NUMBER_IN_FILE", "priority", "comparison", "stable_daily_low", "stable_daily_high", "written_daily_maximum"]].merge(Q, on="ROW_NUMBER_IN_FILE", suffixes=("", "_abl"), validate="1:1")
        ch = M.priority != M.priority_abl
        row["labels_changed_n"] = int(ch.sum()); row["labels_changed_pct"] = round(100 * ch.mean(), 2)
        T = pd.crosstab(pd.Categorical(M.priority, LAB), pd.Categorical(M.priority_abl, LAB), dropna=False)
        T.index.name = "full engine \\ " + k + " off"; T.columns.name = None
        tp = A + "/transitions_" + k + ".csv"
        if os.path.exists(tp): sys.exit("exists, not overwritten: " + tp)
        T.to_csv(tp); mats[k] = T
        off = [(T.loc[a, b], a, b) for a in LAB for b in LAB if a != b and T.loc[a, b] > 0]; off.sort(reverse=True)
        rng = (M.stable_daily_low != M.stable_daily_low_abl) | (M.stable_daily_high != M.stable_daily_high_abl) | (M.written_daily_maximum != M.written_daily_maximum_abl)
        cmp_ch = (M.priority == M.priority_abl) & (M.comparison != M.comparison_abl)
        extra.append({"input": NAME[k], "main_change": "; ".join("%s→%s %d" % (a, b, n) for n, a, b in off[:3]) if off else "no change",
                      "range_or_max_changed_n": int(rng.sum()), "same_label_but_direction_changed_n": int(cmp_ch.sum())})
    else:
        row["labels_changed_n"] = row["labels_changed_pct"] = "not available"
        extra.append({"input": NAME[k], "main_change": "not available (ablation run missing or unfinished)", "range_or_max_changed_n": "not available", "same_label_but_direction_changed_n": "not available"})
    rows.append(row)
COLS = ["input", "orders_needing_n", "orders_needing_pct", "available_pct", "info_due_to_input", "not_checked_due_to_input", "set_range_n", "warn_above", "warn_below", "critical", "labels_changed_n", "labels_changed_pct"]
TB = pd.DataFrame(rows); TB[COLS].to_csv(OUTS[0], index=False)
EX = pd.DataFrame(extra)
# context numbers for the summary
lo_rm = int((B("x_load_rows") & O.loading_note.eq("loading rows not used (outside STABLE loading period)")).sum())
comb = int(O.kidney_status.str.contains("normal and renal rows combined").sum())
pro = int(O.ind_status.str.startswith("PROPHYLAXIS").sum()); matched = int(O.ind_status.str.startswith("MATCHED").sum())
cr_row = TB[TB.input == NAME["crcl"]].iloc[0]
def md(df): return "| " + " | ".join(map(str, df.columns)) + " |\n|" + "---|" * len(df.columns) + "\n" + "\n".join("| " + " | ".join(map(str, r)) + " |" for r in df.itertuples(index=False)) + "\n"
dist = pr.value_counts().reindex(LAB)
S = ["# Patient-context inputs and PULSE-Rx audit labels (%s orders)" % format(N, ","), "",
     "Made by `analyse_context_inputs.py`. Engine copy: `pulse_rx_engine_ablate.py` (built by `build_ablation_engine.py`; `pulse_rx_engine.py` unchanged).", "",
     "**Reproduction check** (`logs/verify_full.txt`): with no input switched off, the copy gives byte-identical ORDER_RESULTS, DRUG_COURSE_RESULTS and STAY_RESULTS to the engine run (engine/). Labels: " +
     ", ".join("%s %s (%.1f%%)" % (k, format(int(v), ","), 100 * v / N) for k, v in dist.items()) + " = published 63.3 / 14.3 / 10.0 / 0.1 / 12.3%.", "",
     "## Table", "", md(TB[COLS]), "",
     "CrCl availability split: missing %s%%, unstable kidney function (KDIGO) %s%% of the orders needing CrCl." % (cr_row["crcl_missing_pct_of_needing"], cr_row["crcl_unstable_pct_of_needing"]), "",
     "## Ablation: main direction of change", "", md(EX), "",
     "`range_or_max_changed_n` = orders whose STABLE daily low, daily high or written maximum differs when the input is off (label may or may not change). `same_label_but_direction_changed_n` = same label but the comparison text changed (e.g. WARN above → WARN below).", ""]
S += ["## Transition matrices (rows = full engine, columns = input switched off)", ""]
for k in INPUTS:
    S.append("### %s off" % NAME[k]); S.append("")
    if k in mats:
        T = mats[k].copy(); T.insert(0, "full \\ off", T.index); S.append(md(T))
    else: S.append("not available (ablation run missing or unfinished)\n")
S += ["## Definitions and caveats", "",
 "- **Population**: all 1,779,883 final orders. `orders_needing_pct` is of all orders; `available_pct` is of the orders needing the input. Flags (warn_above, warn_below, critical) are counted among the `set_range_n` orders.",
 "- **Candidate records** = the drug's STABLE records that have a frequency, for the order's route (records with no route count for every route). Part 1 flags come from the verified full run (EXTRA_PER_ORDER.csv), because the engine run does not save step row counts per order in its ORDER_RESULTS; the STEP*.csv files hold them but not the 'needed' flags.",
 "- **Route** — needing: the drug has STABLE dosing records (with a frequency) for a route other than the order's (includes orders whose own route has no record, e.g. diltiazem IV, heparin IV). Available: route present (orders without route were removed upstream, so 100%). NOT CHECKED: 'no STABLE row left after age / weight / route' where the route step removed the last record. Set range: the route step removed at least one record.",
 "- **Age** — needing: at least one candidate adult record is limited to part of adulthood (18–65, 18–75, ≥65, ≥75 y). Available: age present. NOT CHECKED: the age step removed the last record. INFO: label-rule criterion unknown with age missing (age is never missing). Set range: the order needs age (route-matched age-limited adult records) and the age step removed an adult record, or the patient was older than STABLE's oldest group. The age step also always removes paediatric records; that alone is not counted.",
 "- **Weight** — needing: a candidate record is per-kg or has a weight band (dosing or renal sheet). NOT CHECKED: 'weight missing: dose depends on weight', plus 'no row left' where the weight-band step removed the last record. INFO: an FDA label-rule criterion (age / weight / creatinine) unknown and weight missing; if creatinine is also missing the order is counted for weight only (creatinine is not one of the six inputs). Set range: weight-band step removed a record, or the range used a per-kg dose.",
 "- **CrCl** — needing: the drug has renal records (with a dose, for this route) allowed for the chosen indication (matched, prophylaxis or general fallback). Available: CrCl present and kidney function not unstable. INFO: 'CrCl missing or unstable: renal rows added' or an FDA renal label rule not checked for missing CrCl. Set range: a renal band replaced the indication records ('KIDNEY BAND USED'). Not counted in set range: %s orders where CrCl was missing/unstable and normal + renal records were combined (widest range; these are the INFO orders)." % format(comb, ","),
 "- **Indication** — needing: the candidate records have more than one indication text, or the drug has the VTE-prophylaxis default. Available: at least one disease group found in the admission's ICD codes. INFO: 'no disease matched: general STABLE range used'. Set range: a specific indication was matched and it removed records (or a label-rule regimen for the disease applied). Matched in total: %s; prophylaxis default used: %s (not counted as 'set range')." % (format(matched, ","), format(pro, ",")),
 "- **Loading period** — needing: a candidate record is a loading dose (amiodarone, clopidogrel, digoxin in STABLE v6). Input = days since the drug course started, derived from order times, so always available. No INFO or NOT CHECKED reason refers to it. Set range: loading records for the order's route used inside the loading period (amiodarone's loading records are oral only, so amiodarone IV orders never count). Not counted: %s orders where loading records were removed because the order was outside the period." % format(lo_rm, ","),
 "- **Ablation definitions** (engine copy, env ABLATE; everything else unchanged): route off = no route filter; renal records and FDA label rules of any route may be used. Age off = every adult record (upper age limit blank or > 18 y) whatever the patient's age; FDA label-rule age criteria unchanged. Weight off = weight unknown everywhere in the engine (record selection, per-kg doses, label-rule criteria); CrCl is computed upstream and unchanged. CrCl off = Renal Dose sheet records and the 9 renal-sheet FDA label rules ignored; the apixaban serum-creatinine criterion is unchanged. Indication off = no disease group for any order (VTE-prophylaxis default or general fallback, as for an order without diagnoses); label rules tied to a disease do not apply. Loading off = loading records kept at any course day; the clopidogrel first-order label maximum is a label rule and unchanged.",
 "- Switching an input off can change labels in both directions: 'off' widens or narrows the candidate record set depending on the input (e.g. weight off makes per-kg orders NOT CHECKED; CrCl off removes renal ranges).",
 "- Label counts are per merged order (as in all PULSE-Rx order-level numbers).", ""]
open(OUTS[1], "w").write("\n".join(S)); print("\n".join(S))
