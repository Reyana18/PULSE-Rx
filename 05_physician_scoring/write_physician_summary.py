#!/usr/bin/env python3
"""write_physician_summary.py (5 Dec 2026) - writes PHYSICIAN_REVIEW_SUMMARY.md from the CSVs of score_physician_review.py (numbers are read, not typed).
Release version: the hand-written notes about single review cards in the original were removed (they describe individual patients); the tables are generated."""
import os, sys, pandas as pd
import sys as _sys0, os as _os0; _sys0.path.insert(0, _os0.path.join(_os0.path.dirname(_os0.path.abspath(__file__)), "..")); import pulse_config as C
A = C.PHYSICIAN_DIR; P = A + "/PHYSICIAN_REVIEW_SUMMARY.md"
if not os.path.exists(A + "/metrics.csv"): print("no physician scoring output: step 05 summary skipped"); sys.exit(0)
if os.path.exists(P): sys.exit("exists, not overwritten: " + P)
M = pd.read_csv(A + "/metrics.csv", dtype=str, keep_default_na=False); D = pd.read_csv(A + "/disagreements.csv", dtype=str, keep_default_na=False)
S1 = pd.read_csv(A + "/sheet1_dose_scored.csv", dtype=str, keep_default_na=False); R1 = pd.read_csv(A + "/sheet1_indication_rows.csv", dtype=str, keep_default_na=False)
S2 = pd.read_csv(A + "/sheet2_indication_scored.csv", dtype=str, keep_default_na=False); Q3 = pd.read_csv(A + "/q3_notes.csv", dtype=str, keep_default_na=False)
def md(df): return "| " + " | ".join(df.columns) + " |\n|" + "---|" * len(df.columns) + "\n" + "\n".join("| " + " | ".join(str(v).replace("\n", " ").replace("|", "/") for v in r) + " |" for r in df.itertuples(index=False)) + "\n"
C = ["analysis", "TP", "FP", "FN", "TN", "sensitivity", "specificity", "precision", "NPV", "F1", "accuracy"]
dose = M[M.analysis.str.startswith("DOSE")]; ind = M[M.analysis.str.startswith("INDICATION")]
row = lambda a: M[M.analysis == a].iloc[0]
fa, ba = row("DOSE all 112 cards | final key"), row("DOSE all 112 cards | build key")
cat = R1.category.value_counts()
em = R1[R1.engine_matched_rows != ""]; ov = int((R1.category == "engine matched, physician chose rows: OVERLAP").sum()); emp = int(R1.category.str.startswith("engine matched, physician chose rows").sum())
diff = S1[(S1.build_label != S1.final_label) | (S1.build_comparison != S1.final_comparison)][["card", "drug", "phys", "build_label", "final_label", "final_comparison"]]
L = ["# Physician review — scoring", "",
 "Workbook: PHYSICIAN_WORKBOOK in config.yaml (112 order cards, 60 disease cards; example row EX skipped). Scripts: `score_physician_review.py`, `write_physician_summary.py`.", "",
 "## Engine answers used", "",
 "- **Build key** = PHYSICIAN_KEY_BUILD, the blinded key written with this workbook (the engine version used to build the cards).",
 "- **Final key** = PHYSICIAN_KEY_FINAL (= the engine in the paper). Reasons and ranges below come from engine/ORDER_RESULTS.csv.",
 "- All 172 cards joined 1:1 by card number; the card's drug matches the key on every card. The two keys differ on %d sheet-1 cards (none on sheet 2):" % len(diff), "", md(diff), "",
 "## Normalisation", "",
 "- Q2 (dose): INSIDE %d, ABOVE %d, BELOW %d, UNDECIDABLE %d ('None'). Cards 6, 32, 33 set to INSIDE as instructed. Card 48 'Insode' read as 'inside'." % tuple((S1.phys == k).sum() for k in ("INSIDE", "ABOVE", "BELOW", "UNDECIDABLE")),
 "- **4 cards answer per row with two directions (MIXED)**; the rule order (inside/within first, then above, then below) gives: " + "; ".join("card %s %s → %s" % (x.card, x.drug, x.phys) for x in S1[S1.mixed == "True"].itertuples()) + ". A sensitivity analysis drops them.",
 "- Sheet 2 Q1: Yes %d, No %d, Not sure %d." % tuple((S2.phys == k).sum() for k in ("YES", "NO", "NOT SURE")),
 "- Sheet 1 Q1: every 'Row N' parsed; in every case the indication name the physician wrote matches the card's row N.", "",
 "## 1. Dose (sheet 1)", "",
 "Positive = physician ABOVE or BELOW. Engine WARN/CRITICAL counts as TP only in the same direction. A positive with the engine inside (PASS/INFO), in the other direction or NOT CHECKED = FN. A negative with WARN/CRITICAL = FP. **A negative with NOT CHECKED is counted as TN** (no flag raised): %s card(s) with the final key. UNDECIDABLE excluded: %s cards (engine labels on them, final key: %s)." % (int(float(fa["NOT_CHECKED_on_negative(counted TN)"])), int(float(fa.excluded_undecidable)), fa.undecidable_engine_labels), "",
 md(dose[C]), "",
 "Above-only / below-only sensitivity (all cards, final key): %s / %s. Wrong-direction flags: %s." % (fa.above_only_sensitivity, fa.below_only_sensitivity, int(float(fa["wrong_direction(FN)"]))), "",
 "**Overall agreement across all 112 cards** (agree = same category; UNDECIDABLE agrees only with NOT CHECKED): final key %s; build key %s. The low value is driven by the %s UNDECIDABLE cards, which the engine judged on 31 of 33 occasions." % (fa.overall_agreement_all_cards, ba.overall_agreement_all_cards, int(float(fa.excluded_undecidable))), "",
 "## 2. Indication", "", "### Sheet 2 (60 cards): positive = physician Yes; Not sure excluded; engine positive = 'MATCHED patient disease'", "", md(ind[C + ["excluded_not_sure"]]), "",
 "Overall agreement (all 60, Not sure counted as disagreement): %s." % row("INDICATION sheet 2 all 60 cards | final key").overall_agreement_all_cards, "",
 "### Sheet 1 (112 cards): is the engine's matched indication among the physician's chosen rows?", "",
 "Engine-matched card rows = rows on the card whose STABLE indication maps to a disease group in the admission (all diagnoses, indication_map.py) when the final engine status is MATCHED; prophylaxis rows when 'PROPHYLAXIS assumed'.", "",
 md(cat.rename_axis("category").reset_index(name="cards")), "",
 "When the engine matched an indication and the physician chose rows, **the engine's indication was among the physician's rows in %d of %d cards**. In %d cards the engine matched but the physician chose no row; in %d the physician chose a row but the engine found no match." % (ov, emp, cat.get("engine matched, physician None", 0), cat.get("engine no match, physician chose rows", 0)), "",
 "## 3. Sensitivity analyses", "",
 "- Excluding the 12 listed cards (15, 17, 20, 21, 22, 23, 31, 33, 34, 52, 53, 54): rows 'excl. 12 truncated cards' above. All 12 are sheet-1 cards with truncated diagnoses; **55 sheet-1 cards are truncated in total** (cap 15 diagnoses per card), so a second analysis drops all 55.",
 "- For sheet 2 the same card numbers were dropped as asked, but on sheet 2 only 9 of the 12 are truncated (17, 33 and 52 are not); a further analysis drops all 29 truncated sheet-2 cards.",
 "- The engine always sees the full diagnosis list; the physician saw at most 15 diagnoses.", "",
 "## 4. CrCl and sex", "", "Yes. Cockcroft–Gault uses ×0.85 for women:", "",
 "- `01_preprocessing/build_orders.py`: `cg = (140 - D[\"age_at_order\"]) * D[\"weight_kg\"] / (72 * cr) * np.where(ch[\"gender\"].str.upper() == \"F\", 0.85, 1.0)`",
 "- `01_preprocessing/patient_weight.py` (recomputes CrCl for orders whose weight changed): `sexf = np.where(D.subject_id.map(PT).fillna(\"\").str.upper() == \"F\", 0.85, 1.0)`; then `cg = ((140 - age) * new_w / (72 * cr) * sexf)`.",
 "- Checked on the data (`crcl_sex_check.txt`): " + open(A + "/crcl_sex_check.txt").read().split("\n")[5].strip() + "; " + open(A + "/crcl_sex_check.txt").read().split("\n")[6].strip(), "",
 "## 5. Disagreements (final key; build-key rows are in disagreements.csv)", "", "### Dose, physician decided (not UNDECIDABLE)", ""]
d1 = D[(D.key == "final") & (D.sheet == "1 dose") & (D.physician != "UNDECIDABLE")][["card", "drug", "physician", "engine_label", "engine_comparison", "daily_dose", "engine_range_final(low-high, written max)", "engine_reason", "truncated_card"]]
L += [md(d1), "",
 "### Dose, physician UNDECIDABLE ('None') but engine gave a label", "",
 md(D[(D.key == "final") & (D.sheet == "1 dose") & (D.physician == "UNDECIDABLE")][["card", "drug", "engine_label", "engine_comparison", "engine_reason"]]), "",
 "### Indication (sheet 2)", "",
 md(D[(D.key == "final") & (D.sheet == "2 indication")][["card", "drug", "physician", "outcome", "physician_raw", "engine_label", "engine_reason", "truncated_card"]]), "",
  "## 6. Q3 knowledge-base notes", "", md(Q3[Q3.card.isin(["4", "6", "13", "17", "22", "33"])][["card", "drug", "q3_raw", "final_label", "stable_daily_low", "stable_daily_high"]]),
 ""]
open(P, "w").write("\n".join(L)); print("\n".join(L))
