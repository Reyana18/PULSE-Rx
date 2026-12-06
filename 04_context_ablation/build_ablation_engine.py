#!/usr/bin/env python3
"""build_ablation_engine.py (5 Dec 2026) - builds context_ablation/pulse_rx_engine_ablate.py (inside OUTPUT_DIR) = a COPY of 03_engine/pulse_rx_engine.py with an ABLATE switch.
pulse_rx_engine.py itself is never changed. Every edit is an exact text replacement that must match exactly once.
With ABLATE unset the copy must give byte-identical ORDER_RESULTS.csv to the engine run in engine/ (checked by verify_full_run.py).
ABLATE values (one input switched off, everything else unchanged):
  route      : no route filter in step 4; renal rows and FDA label-rule rows of every route may be used
  age        : step 2 keeps every ADULT row (age group upper limit blank or > 18 y) whatever the patient's age; label-rule criteria unchanged
  weight     : weight treated as unknown for every order (steps 3, 7 and label-rule criteria); CrCl (already computed upstream) unchanged
  crcl       : renal records ignored: no Renal Dose sheet rows and no renal-sheet FDA label rules (indication-based records only)
  indication : every order treated as having no disease group (no matched indication -> prophylaxis default or general fallback)
  loading    : loading-period rule off: STABLE loading rows kept at any course day
Extra switches (output only, never change a label): FAST_OUTPUT=1 skips the STEP*.csv/xlsx files and the technical Excel table;
DUMP_EXTRA=1 writes EXTRA_PER_ORDER.csv (step row counts, loading note and the 'input needed' flags x_* used for the descriptive table)."""
import os, sys
import sys as _sys0, os as _os0; _sys0.path.insert(0, _os0.path.join(_os0.path.dirname(_os0.path.abspath(__file__)), "..")); import pulse_config as C
SRC = C.ENGINE_PY; DST = os.path.join(C.ABLATION_DIR, "pulse_rx_engine_ablate.py"); os.makedirs(C.ABLATION_DIR, exist_ok=True)
if os.path.exists(DST): sys.exit("exists, not overwritten: " + DST)
t = open(SRC).read()
E = [
 # 0 header
 ('"""pulse_rx_engine.py - PULSE-Rx RULE ENGINE', '"""pulse_rx_engine_ablate.py - COPY of pulse_rx_engine.py made by 04_context_ablation/build_ablation_engine.py; env ABLATE switches ONE patient-context input off (unset = identical to the engine). Original header: PULSE-Rx RULE ENGINE'),
 # 0b the copy lives in OUTPUT_DIR: import the release's config by absolute path
 ('sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")); import pulse_config as C\n', 'sys.path.insert(0, %r); import pulse_config as C\n' % C.ROOT),
 # 1 switches
 ('CRIT = float(os.environ.get("CRIT_MARGIN", 0.25))\n',
  'CRIT = float(os.environ.get("CRIT_MARGIN", 0.25))\n'
  'ABL = os.environ.get("ABLATE", "").strip().lower(); assert ABL in ("", "route", "age", "weight", "crcl", "indication", "loading"), "unknown ABLATE " + ABL\n'
  'FAST = os.environ.get("FAST_OUTPUT", "") == "1"; EXTRA = os.environ.get("DUMP_EXTRA", "") == "1"\n'
  'if FAST: MAXX = 0\n'
  'print("ABLATE:", ABL or "(none = full engine)", "| FAST_OUTPUT:", FAST, "| DUMP_EXTRA:", EXTRA, flush=True)\n'),
 # 2 crcl: renal-sheet label rules ignored
 ('    for _, x in _df.iterrows():\n        if x["typ"] not in MODE:',
  '    for _, x in _df.iterrows():\n        if ABL == "crcl" and _renal: continue                                   # ABLATE crcl: renal-sheet label rules ignored\n        if x["typ"] not in MODE:'),
 # 3 route: label rules of any route
 ('        if x.route != rt: continue\n', '        if x.route != rt and ABL != "route": continue\n'),
 # 4 crcl: no renal rows; diagnostics: the drug's rows with a frequency before the loading rule
 ('    D, RR = _dc[d]; r = {"n0": len(D)}; D = D[D["hasf"]]; RR = RR[RR["hasf"]]\n',
  '    D, RR = _dc[d]; r = {"n0": len(D)}; D = D[D["hasf"]]; RR = RR[RR["hasf"]]\n'
  '    if ABL == "crcl": RR = RR.iloc[0:0]                                      # ABLATE crcl: indication-based records only\n'
  '    _C = D[np.array([(x == "" or x == rt) for x in D["rt"]], bool)] if len(D) else D      # diagnostics only: candidate rows = drug + order route\n'
  '    _CR = RR[np.array([(x == "" or x == rt) for x in RR["rt"]], bool)] if len(RR) else RR\n'
  '    r["x_route_multi"] = len(set(D["rt"]) - {""}) > 1\n'
  '    r["x_age_rows"] = bool(len(_C) and (((_C["amax"].isna()) | (_C["amax"] > 18)) & ((_C["amin"].fillna(0) > 18) | (_C["amax"].fillna(999) < 120))).any())\n'
  '    r["x_wt_rows"] = bool((len(_C) and (_C[["pk", "pkmn", "pkmx", "pkiu"]].notna().any(axis=1) | _C["wb"].notna()).any()) or (len(_CR) and _CR[["pk", "pkmn", "pkmx"]].notna().any(axis=1).any()))\n'
  '    r["x_load_rows"] = bool(len(_C) and (_C["typ"] == "loading").any())\n'
  '    r["x_ind_multi"] = bool(len(_C) and (_C["Indication"].str.strip().nunique() > 1 or _fb(d)))\n'
  '    r["x_renal_allowed"] = False\n'),
 # 5 loading off
 ('    if len(D) and (D["typ"] == "loading").any():            # v13 item 2',
  '    if len(D) and (D["typ"] == "loading").any() and ABL != "loading":            # v13 item 2 (ABLATE loading: rule off)'),
 # 6 age off
 ('    if age is None: r["age_note"] = "age missing: all age groups used"\n',
  '    if ABL == "age":                                                              # ABLATE age: every adult row, whatever the age\n'
  '        keep &= ((D["amax"].isna()) | (D["amax"] > 18)).values if len(D) else keep; r["age_note"] = "ABLATION: age off, all adult rows used"\n'
  '    elif age is None: r["age_note"] = "age missing: all age groups used"\n'),
 # 6b diagnostics: did the age step remove an ADULT row (i.e. chose among adult age groups)?
 ('    r["n2"] = int(keep.sum())\n',
  '    r["n2"] = int(keep.sum())\n    _ad = ((D["amax"].isna()) | (D["amax"] > 18)).values if len(D) else np.array([], bool); r["x_age_adult_removed"] = bool((_ad & ~keep).any())   # diagnostics only\n'),
 # 7 route off (step 4)
 ('    elif rt == "": r["route_note"] = "order route missing: all STABLE routes used"\n    else:\n',
  '    elif rt == "": r["route_note"] = "order route missing: all STABLE routes used"\n    elif ABL == "route": r["route_note"] = ""                                  # ABLATE route: rows of all routes\n    else:\n'),
 # 8 route off (renal rows)
 ('            route_ok = x["rt"] == rt or', '            route_ok = ABL == "route" or x["rt"] == rt or'),
 # 9 diagnostics: renal rows allowed for the chosen indication
 ('        _src = {"matched": "rows of', '        r["x_renal_allowed"] = bool((okb & allow).any())\n        _src = {"matched": "rows of'),
 # 10 weight / indication off for every order
 ('    cr = o["crcl_ml_min"] if o["crcl_ml_min"] == o["crcl_ml_min"] else None; pc = patient_groups(o["diagnosis_line"]); rt = o["route_clean"]\n',
  '    cr = o["crcl_ml_min"] if o["crcl_ml_min"] == o["crcl_ml_min"] else None; pc = patient_groups(o["diagnosis_line"]); rt = o["route_clean"]\n'
  '    if ABL == "weight": w = None                                                 # ABLATE weight\n'
  '    if ABL == "indication": pc = frozenset()                                     # ABLATE indication\n'),
 # 11 fast output
 ('def save(name, df):\n', 'def save(name, df):\n    if FAST: return\n'),
 # 12 extra dump
 ('print("done")\n',
  'if EXTRA:\n'
  '    X[["ROW_NUMBER_IN_FILE", "n0", "n1", "n2", "n3", "n4", "n5", "n6", "loading_note", "kinds", "skip_w", "wdep", "kidney_partial", "ext_partial", "has_kidney_rules", "kidney_other_ind",\n'
  '       "x_route_multi", "x_age_rows", "x_age_adult_removed", "x_wt_rows", "x_load_rows", "x_ind_multi", "x_renal_allowed", "kidney_unstable", "course_day"]].to_csv(OUT + "/EXTRA_PER_ORDER.csv", index=False); print("written EXTRA_PER_ORDER.csv")\n'
  'print("done")\n'),
]
for i, (a, b) in enumerate(E):
    n = t.count(a)
    if n != 1: sys.exit("edit %d: text found %d times, expected 1: %r" % (i, n, a[:80]))
    t = t.replace(a, b)
open(DST, "w").write(t); print("written", DST, "| edits:", len(E))
