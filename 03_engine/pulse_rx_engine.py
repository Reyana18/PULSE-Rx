#!/usr/bin/env python3
"""pulse_rx_engine.py - PULSE-Rx RULE ENGINE (internal version 22 = v21 + weight rule covers weight bands: weight missing and a per-kg or weight-band row remains after age / route / indication -> NOT CHECKED "weight missing: dose depends on weight"). Version 21 header: PULSE-Rx RULE ENGINE v21 (= v20 + INFO only for a missing / unreliable patient input with no STABLE default: (1) no indication and no fallback rows, (2) CrCl missing or unstable above every band, (3) label-rule criterion unknown; knowledge gaps logged in gap_notes, never change the label). v20 header: PULSE-Rx RULE ENGINE v20 (= v19 + one weight rule: weight missing and a per-kg row applies -> NOT CHECKED "weight missing: dose is weight-based"). v19 header: PULSE-Rx RULE ENGINE v19 (= v18 + age groups: upper limit exclusive). v18 header: PULSE-Rx RULE ENGINE v18 (= v16 + combined range drops the lower limit when renal rows give none, keeps only the normal written maximum; unstable combines only when CrCl is above every band; whole-word drug match). v16 header: PULSE-Rx RULE ENGINE v16 (= v15 with ONE kidney rule: CrCl in a renal band -> renal rows; CrCl missing, or unstable with CrCl outside every band -> normal + renal rows combined, widest range, partial). v15 header: PULSE-Rx RULE ENGINE v15 (= v14 + renal rows follow the Stage B indication rule; missing CrCl and dose below the normal range = NOT CHECKED). v14 header: PULSE-Rx RULE ENGINE v14 (= v13b reading one knowledge base: the 16 FDA label rules are rows of the dosing sheets with Record source = FDA label rule). v13b header: PULSE-Rx RULE ENGINE v13b (= v13a + indication_map.py). v13a header: PULSE-Rx RULE ENGINE v13 (= v12 + design decisions 1, 2, 3, 5). Older header: v12 (= v11 + step 6 fix: kidney band rows replace the normal dose). Older header text follows: v8 (= v7 + progress lines + optional LIMIT_ROWS test run): judges the orders STAY BY STAY (patient + admission) and gives 5 labels: PASS, INFO, WARN, CRITICAL, NOT CHECKED.
ENGINE CORE = no patient or stay IDs: limits() + judge() + prio() only see drug, route, dose, frequency, age, weight, CrCl, disease groups and a 'first order' flag.
IDs are used ONLY outside the core: before it (sort the orders of one drug in one stay by time, mark the first one) and after it (drug course result = worst order, stay result = worst drug).
Rules: an order with no route or no frequency is REMOVED (REMOVED_orders.csv); STABLE rows with no frequency are not used; no single-dose fallback.
Dose step: daily total (dose x times per day) vs the STABLE daily range. v14: the 16 FDA label rules are rows of the knowledge base (Record source = FDA label rule); no drug is named in this code.
PASS = inside the STABLE range. INFO (v21) = inside the range, but a patient input the rows need was missing or unreliable and STABLE has no default: no indication and no fallback rows; CrCl missing or unstable (renal rows added); label-rule criterion unknown. Knowledge gaps (one-sided range, age outside the groups, renal rows only for another indication, disease ranges do not overlap) are logged in gap_notes only. Weight missing with a per-kg or weight-band row: NOT CHECKED (v22).
WARN = outside the range. CRITICAL = above a WRITTEN daily maximum by more than CRIT_MARGIN (default 25 percent; research setting, not clinically validated). NOT CHECKED = could not be judged (reason given).
Paths from config.yaml: input preprocessing/orders/orders.csv, knowledge base KB_PATH, output engine/ (env IN_CSV, STABLE_XLSX, OUT_DIR override them; used by 04_context_ablation).
Env (optional): MAX_XLSX_ROWS, CRIT_MARGIN, MINUTE_FILE, LIMIT_ROWS (e.g. 100000 = test on the first 100,000 orders only)."""
import time as _time; _T0 = _time.time()
import os, re, sys, math, warnings, numpy as np, pandas as pd
warnings.filterwarnings("ignore")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")); import pulse_config as C
INF = os.path.expanduser(os.environ.get("IN_CSV", C.ORDERS_CSV))
MINF = os.path.expanduser(os.environ.get("MINUTE_FILE", os.path.join(C.OUTPUT_DIR, "MINUTE_ROWS_FILLED.csv")))   # physician-filled copy of MINUTE_ROWS_FOR_PHYSICIAN.csv
SX = os.path.expanduser(os.environ.get("STABLE_XLSX", C.KB_PATH))
OUT = os.path.expanduser(os.environ.get("OUT_DIR", C.ENGINE_DIR)); MAXX = int(os.environ.get("MAX_XLSX_ROWS", 100000))
CRIT = float(os.environ.get("CRIT_MARGIN", 0.25))
RANGE_MODE = "A"      # A widest | B strict overlap | C mixed
if not os.path.exists(INF): sys.exit("engine input file not found: " + INF)
if not os.path.exists(SX): sys.exit("STABLE workbook not found: " + SX + "  (set STABLE_XLSX)")
os.makedirs(OUT, exist_ok=True); print("engine input :", INF); print("STABLE       :", SX); print("output       :", OUT)
def N(s): return pd.to_numeric(s, errors="coerce")
O = pd.read_csv(INF, dtype=str, keep_default_na=False)
for c in ("dose_original", "route_original"): O[c] = ""
for c in ("dose_range_low_mg", "dose_range_high_mg"): O[c] = ""
for c in ("creatinine_mg_dl", "kidney_unstable", "crcl_ml_min_original"):
    if c not in O.columns: O[c] = ""
for c in ["dose_mg", "dose_unit_value", "dose_range_low_mg", "dose_range_high_mg", "times_per_day", "age_at_order", "weight_kg", "crcl_ml_min", "creatinine_mg_dl"]: O[c] = N(O[c])
REM = O[(O["route_clean"] == "") | O["times_per_day"].isna()].copy()
REM["why removed"] = np.where((REM["route_clean"] == "") & REM["times_per_day"].isna(), "no route and no frequency", np.where(REM["route_clean"] == "", "no route", "no frequency"))
REM[["ROW_NUMBER_IN_FILE", "subject_id", "hadm_id", "drug", "starttime", "dose_original", "route_original", "times_per_day", "why removed"]].to_csv(OUT + "/REMOVED_orders.csv", index=False)
print("REMOVED (no route or no frequency):", len(REM), "of", len(O), "orders  ->", OUT + "/REMOVED_orders.csv"); print(REM["why removed"].value_counts().to_string())
O = O.drop(REM.index).reset_index(drop=True)
if not len(O): sys.exit("every order was removed (no route or no frequency) - nothing left for the engine")
# ---------------- BEFORE THE CORE (IDs used here only): sort the orders of one drug + route in one stay by time, mark the first one, count same-day orders ----------------
_lim = int(os.environ.get("LIMIT_ROWS", 0))
if _lim: O = O.head(_lim).copy(); print("TEST RUN: only the first", _lim, "orders (LIMIT_ROWS)")
print("sorting and marking first orders ...", flush=True)
O["_t"] = pd.to_datetime(O["starttime"], errors="coerce"); _ck = ["subject_id", "hadm_id", "drug", "route_clean"]
O = O.sort_values(_ck + ["_t"], kind="stable").reset_index(drop=True)
O["first_order_in_stay"] = ~O.duplicated(_ck)
O["same_day_orders"] = O.groupby(_ck + [O["_t"].dt.date.astype(str)])["drug"].transform("size")
O["course_day"] = ((O["_t"] - O.groupby(_ck)["_t"].transform("min")).dt.total_seconds() / 86400).fillna(0)        # v13: days since the first order of this drug + route in the stay
# ---------------- disease groups: words (and ICD code starts as a backup) ----------------
# STABLE has NO ICD codes, only free text like "Congestive Heart Failure". So each group has (a) words found in a title and (b) ICD code starts.
# The word lists and code starts were defined by the authors and have not been reviewed by a physician.
import sys as _s; _s.path.insert(0, C.INDICATION_MAP_DIR)
from indication_map import CON, SPECIFIC_ARR, stable_groups, patient_groups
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
def band(x):   # '<50', '>=50 kg', '20 -< 50 kg', '60-80' -> (low, high) or None
    t = str(x or "").strip().lower().replace("≥", ">=").replace("≤", "<=")
    if t in ("", "nan", "none", "."): return None
    m = re.fullmatch(r"\.?\s*(<=|<|>=|>)\s*([0-9.]+)\s*(kg|ml/min)?:?", t)
    if m: v = float(m.group(2)); return (None, v) if m.group(1).startswith("<") else (v, None)
    m = re.fullmatch(r"([0-9.]+)\s*(?:kg|mg)?\s*(?:to less than|to|-<|-)\s*([0-9.]+)\s*(?:kg)?:?\s*", t)
    return (float(m.group(1)), float(m.group(2))) if m else None
def inside(v, lo, hi): return (lo is None or v >= lo) and (hi is None or v <= hi)
# ---------------- STABLE ----------------
S = pd.read_excel(SX, sheet_name="Indication-Based Dosing"); R = pd.read_excel(SX, sheet_name="Renal Dose")
for df in (S, R):
    df.columns = [" ".join(str(c).split()) for c in df.columns]
    for c in df.columns:
        if df[c].dtype == "object" or str(df[c].dtype).startswith("str"): df[c] = df[c].fillna("").astype(str)
S["_g"] = S["Generic"].str.lower().str.strip(); R["_g"] = R["Generic"].str.lower().str.strip()
# v14: one knowledge base. Rows with Record source = "FDA label rule" are the 16 label rules; they are used by ext_apply() only, never as ordinary rows
def _is_rule(df): return (df["Record source"].str.strip() == "FDA label rule") if "Record source" in df.columns else pd.Series(False, index=df.index)
LS = S[_is_rule(S)].copy(); LR = R[_is_rule(R)].copy(); S = S[~_is_rule(S)].copy(); R = R[~_is_rule(R)].copy()
# v14: the no-indication fallback is in the table: column "VTE prophylaxis row" marks the rows, column "If no indication matched" (dosing sheet) names the drugs
for _df in (S, R): _df["pro"] = (_df["VTE prophylaxis row"].str.strip().str.upper() == "YES") if "VTE prophylaxis row" in _df.columns else False
S["amin"], S["amax"] = N(S["Age_Min_Years"]), N(S["Age_Max_Years"]); S["wb"] = S["Weight"].map(band); S["rt"] = S["Route"].map(rcanon)
S["con"] = S["Indication"].map(stable_groups); S["typ"] = S["Type of Doses"].str.lower().str.strip(); S["tim"] = S["Timing"].str.lower().str.strip()
for a_, b_ in (("sg", "Direct Dose mg(Single Strength)"), ("mn", "Min Direct Dose mg(Multiple Strength)"), ("mx", "Max Direct Dose mg(Multiple Strength)"),
               ("pk", "Dose Per Weight mg(Single Strength)"), ("pkmn", "Dose Per Weight mg(Min Multiple Strength)"), ("pkmx", "Dose Per Weight mg(Max Multiple Strength)"),
               ("f1", "Single Frequency"), ("fmin", "Min Frequency"), ("fmax", "Max Frequency")): S[a_] = N(S[b_])
R["cmin"], R["cmax"], R["cb"] = N(R["Min CrCl"]), N(R["Max CrCl"]), R["CrCl(mL/min)"].map(band)
R["typ"] = R["Type of Doses"].str.lower().str.strip(); R["tim"] = R["Frequency Unit"].str.lower().str.strip()
for a_, b_ in (("sg", "Direct Dose mg (Single Strength)"), ("mn", "Min Direct Dose (Multiple Strength)"), ("mx", "Max Direct Dose (Multiple Strength)"),
               ("pk", "Dose Per Weight (Single Strength)"), ("pkmn", "Dose Per Weight (Multiple Strength)"), ("pkmx", "Dose Per Weight (Multiple Strength).1"),
               ("f1", "Single Frequency"), ("fmin", "Min Frequency (Multiple)"), ("fmax", "Max Frequency (Multiple)")): R[a_] = N(R[b_])
for a_, b_ in (("u1", "Single Dose(Unit)"), ("umn", "Min Single Dose(Unit)"), ("umx", "Max Single Dose(Unit)"), ("diu", "Direct Dose(IU)"), ("pkiu", "Dose Per weight(IU)")): S[a_] = N(S[b_]) if b_ in S.columns else np.nan
for a_ in ("u1", "umn", "umx", "diu", "pkiu"): R[a_] = np.nan
def _dur_days(x):
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:-|to)?\s*(\d+(?:\.\d+)?)?\s*(day|week|month)", str(x).lower())
    if not m: return np.nan
    return float(m.group(2) or m.group(1)) * {"day": 1, "week": 7, "month": 30}[m.group(3)]
S["ldur"] = np.where(S["typ"] == "loading", S["Duration"].map(_dur_days) if "Duration" in S.columns else np.nan, np.nan); R["ldur"] = np.nan   # v13 item 2
LOADDRUGS = set(S.loc[S["typ"] == "loading", "_g"])
S["sheet_"] = "S"; R["sheet_"] = "R"
for df in (S, R): df["hasf"] = df[["f1", "fmin", "fmax"]].notna().any(axis=1)        # a STABLE row without any frequency is not used
R.loc[(R["typ"] == "maximum") & (R["Max Frequency (Multiple)"].astype(str).str.strip().str.lower() == "total"), "hasf"] = True   # v12: kidney Maximum with frequency 'Total' = daily maximum
R["rt"] = R["Administration"].map(rcanon) if "Administration" in R.columns else ""; R["con"] = R["Indication"].map(stable_groups)   # v12: kidney rows get a route and disease groups
for _df, _m in ((LS, {"sg": "Direct Dose mg(Single Strength)", "mx": "Max Direct Dose mg(Multiple Strength)", "f1": "Single Frequency"}),
                (LR, {"sg": "Direct Dose mg (Single Strength)", "mx": "Max Direct Dose (Multiple Strength)", "f1": "Single Frequency", "cmin": "Min CrCl", "cmax": "Max CrCl", "cmin_i": "Min CrCl inclusive", "cmax_i": "Max CrCl inclusive"})):
    for a_, b_ in _m.items(): _df[a_] = N(_df[b_])
LS["rt"] = LS["Route"].map(rcanon); LR["rt"] = LR["Administration"].map(rcanon)
for _df in (LS, LR): _df["typ"] = _df["Type of Doses"].str.lower().str.strip()
def drug_rows(df, d): return df[df["_g"].str.contains(r"(?<![a-z])" + re.escape(d) + r"(?![a-z])", regex=True) & ~df["_g"].str.contains(r"/|\+| and ")]      # v18: whole word (enalapril is not enalaprilat)
# ---------------- MINUTE rows: STABLE rows whose Timing is "Minute" (injection or infusion time). Their frequency numbers are NOT times per day. ----------------
_drugs_here = set(O["drug"].str.lower().str.strip())
MT = S[(S["tim"] == "minute") & S["_g"].isin(_drugs_here)]
_tpl = pd.DataFrame({"sheet": "S", "row_id": MT.index, "Generic": MT["Generic"], "Route": MT["Route"], "Indication": MT["Indication"], "Type of Doses": MT["Type of Doses"], "Administration": MT["Administration"],
    "dose: single mg": MT["sg"], "dose: min mg": MT["mn"], "dose: max mg": MT["mx"], "dose: mg per kg": MT["pk"], "STABLE Single Frequency": MT["f1"], "STABLE Min Frequency": MT["fmin"], "STABLE Max Frequency": MT["fmax"],
    "what the frequency may mean (to be confirmed by a physician)": "minutes of injection or infusion time (or a rate), not times per day",
    "use_YES_NO": "", "times_per_day_min": "", "times_per_day_max": ""})
_tpl.to_csv(OUT + "/MINUTE_ROWS_FOR_PHYSICIAN.csv", index=False); print("minute rows for the physician:", len(_tpl), "->", OUT + "/MINUTE_ROWS_FOR_PHYSICIAN.csv")
MIN_OVR = {}
if os.path.exists(MINF):
    for _, q in pd.read_csv(MINF, dtype=str, keep_default_na=False).iterrows():
        if str(q.get("use_YES_NO", "")).strip().upper() == "YES":
            lo_, hi_ = pd.to_numeric(q["times_per_day_min"], errors="coerce"), pd.to_numeric(q["times_per_day_max"], errors="coerce")
            if lo_ == lo_ or hi_ == hi_: MIN_OVR[(q["sheet"], int(q["row_id"]))] = (lo_, hi_)
    print("minute rows with a physician frequency:", len(MIN_OVR), "from", MINF)
TUP = {"S": {x.Index: x for x in S.itertuples()}, "R": {x.Index: x for x in R.itertuples()}}      # STABLE rows read once (speed)
# ---------------- FDA LABEL RULES (v14): rows of the knowledge base with Record source = "FDA label rule"; Type of Doses says how they are used ----------------
MODE = {"maximum (label, daily)": "ADD", "maximum (label, renal band)": "CAP_IF", "regimen (replaces range)": "REGIMEN"}
_CR = re.compile(r"^\s*(REDUCED_IF_AT_LEAST|STANDARD_IF_FEWER_THAN)\s+(\d+)\s+OF\s+(.+)$")
_CC = re.compile(r"^\s*(age|weight|creatinine)\s*(>=|<=|>|<)\s*([0-9.]+)\s*$")
def _cmp(v, op, t): return v >= t if op == ">=" else (v <= t if op == "<=" else (v > t if op == ">" else v < t))
def _parse_crit(s):
    m = _CR.match(s)
    if not m: sys.exit("Rule criteria not understood: " + s)
    cs = []
    for part in m.group(3).split(";"):
        c = _CC.match(part)
        if not c: sys.exit("Rule criteria condition not understood: " + part)
        cs.append((c.group(1), c.group(2), float(c.group(3))))
    return (m.group(1), int(m.group(2)), cs)
EXT = {}; EXTR = []
_gs = lambda s: frozenset(t for t in str(s).split("|") if t.strip())
_nn = lambda a: a if a == a else np.nan
_ss = lambda a: str(a).strip() if a == a else ""          # text cell (an all-empty column is read as numbers)
for _df, _renal in ((LS, False), (LR, True)):
    for _, x in _df.iterrows():
        if x["typ"] not in MODE: sys.exit("label rule row with unknown Type of Doses: " + _ss(x["Rule ID"]) + " " + x["typ"])
        _fm = pd.to_numeric(x["First-order daily maximum mg"], errors="coerce")
        q = dict(rule_id=_ss(x["Rule ID"]), drug=x["_g"], route=x["rt"], mode=MODE[x["typ"]], groups=_gs(_ss(x["Rule disease groups"])), excl=_gs(_ss(x["Rule excluded groups"])),
                 dmax=_nn(x["mx"]), pdose=_nn(x["sg"]), fpd=_nn(x["f1"]),
                 cmin=_nn(x["cmin"]) if _renal else np.nan, cmax=_nn(x["cmax"]) if _renal else np.nan,
                 cmin_i=bool(x["cmin_i"]) if _renal and x["cmin_i"] == x["cmin_i"] else True, cmax_i=bool(x["cmax_i"]) if _renal and x["cmax_i"] == x["cmax_i"] else True,
                 special=_ss(x["Rule criteria"]), crit=_parse_crit(_ss(x["Rule criteria"])) if _ss(x["Rule criteria"]) else None, first_max=_fm if _fm == _fm else np.nan)
        EXTR.append(type("XR", (), q)); EXT.setdefault(q["drug"], []).append(EXTR[-1])
print("FDA label rules loaded:", len(EXTR), "(rows with Record source = FDA label rule:", len(LS), "dosing sheet,", len(LR), "renal sheet)")
def _crcl_ok(x, cr):      # True / False / None (CrCl missing)
    if x.cmin != x.cmin and x.cmax != x.cmax: return True
    if cr is None: return None
    if x.cmin == x.cmin and not (cr >= x.cmin if x.cmin_i else cr > x.cmin): return False
    if x.cmax == x.cmax and not (cr <= x.cmax if x.cmax_i else cr < x.cmax): return False
    return True
def _crit(x, age, w, scr=None):     # v14: count rule from the column Rule criteria (k of n conditions on age, weight, serum creatinine); unknown values may go either way
    kind, k, cs = x.crit; vals = {"age": age, "weight": w, "creatinine": scr}
    t = sum(1 for v_, op, th in cs if vals[v_] is not None and _cmp(vals[v_], op, th)); u = sum(1 for v_, _, _ in cs if vals[v_] is None)
    if kind == "REDUCED_IF_AT_LEAST": return True if t >= k else (False if t + u < k else None)
    return True if t + u <= k - 1 else (False if t >= k else None)          # STANDARD_IF_FEWER_THAN k
REGIDS = {x.rule_id for x in EXTR if x.mode == "REGIMEN"}
def ext_apply(r, d, age, w, rt, pcon, cr, first, scr=None):
    ids, notes, part, reg = [], [], False, []
    for x in EXT.get(d, []):
        if x.route != rt: continue
        if x.groups and not (x.groups & pcon): continue
        if x.excl and (x.excl & pcon): notes.append(x.rule_id + " not applied: " + ", ".join(sorted(x.excl & pcon)) + " is also in the diagnoses"); continue
        ok = _crit(x, age, w, scr) if x.special else _crcl_ok(x, cr)
        if ok is None: notes.append(x.rule_id + " not checked: " + ("CrCl" if not x.special else "age / weight / creatinine") + " missing or unknown"); part = True; continue
        if not ok: continue
        if x.mode == "ADD":                       # one more written daily maximum (widest maximum wins, same as STABLE maximum rows)
            r["emax"] = max(r["emax"], x.dmax) if r["emax"] == r["emax"] else x.dmax
            r["dhi"] = max(r["dhi"], x.dmax) if r["dhi"] == r["dhi"] else x.dmax
        elif x.mode == "CAP_IF":                  # CrCl-based maximum: the lower maximum replaces a higher one
            r["emax"] = x.dmax; r["dhi"] = min(r["dhi"], x.dmax) if r["dhi"] == r["dhi"] else x.dmax
            if r["dlo"] == r["dlo"] and r["dlo"] > x.dmax: r["dlo"] = np.nan                  # a normal-dose lower limit above the kidney maximum makes no sense: lower limit dropped (one-sided)
        else:                                     # REGIMEN: the label daily dose for this condition replaces the STABLE range
            e = x.pdose * x.fpd; reg.append((e, x.first_max if (first and x.first_max == x.first_max) else e))
        ids.append(x.rule_id); notes.append(x.rule_id + " applied")
    if reg:
        r["dlo"] = min(e for e, _ in reg); r["dhi"] = max(h for _, h in reg); r["emax"] = np.nan      # a label regimen is not a written maximum, so it cannot make CRITICAL
        r["ind_status"] = "MATCHED patient disease: label rule " + "; ".join(i for i in ids if i in REGIDS); r["age_note"] = "STABLE has rows for this age (label rule is for adults)"; r["skip_w"] = 0; r["wdep"] = False
        if any(x.special == "" and (x.cmin == x.cmin or x.cmax == x.cmax) for x in EXT[d] if x.rule_id in ids): r["kidney_partial"] = False
    r["ext_ids"] = "; ".join(ids); r["ext_note"] = "; ".join(notes); r["ext_partial"] = part
# ---------------- STEP 7 helper: turn the left-over STABLE rows into limits ----------------
def per_dose(x, w, mode):
    if mode == "unit":                                                              # dose in UNITS / IU
        if x.pkiu == x.pkiu:
            if w is None: return "NOWT"
            return (x.pkiu * w, x.pkiu * w, "U3 units per kg")
        if x.u1 == x.u1: return (x.u1, x.u1, "U1 single value (units)")
        if x.umn == x.umn or x.umx == x.umx: return (x.umn if x.umn == x.umn else x.umx, x.umx if x.umx == x.umx else x.umn, "U2 range (units)")
        if x.diu == x.diu: return (x.diu, x.diu, "U1 direct dose (IU)")
        return None
    if x.pk == x.pk or x.pkmn == x.pkmn or x.pkmx == x.pkmx:                      # B3 weight-based: mg per kg x patient weight
        if w is None: return "NOWT"
        a = x.pk if x.pk == x.pk else (x.pkmn if x.pkmn == x.pkmn else x.pkmx); b = x.pk if x.pk == x.pk else (x.pkmx if x.pkmx == x.pkmx else x.pkmn)
        return (a * w, b * w, "B3 weight-based")
    if x.sg == x.sg: return (x.sg, x.sg, "A single value")
    if x.mn == x.mn or x.mx == x.mx:
        return (x.mn if x.mn == x.mn else x.mx, x.mx if x.mx == x.mx else x.mn, "B2 maintenance range" if x.typ == "maintenance" else "B1 initial/maximum/other range")
    return None
def build(E, w, mode="mg"):
    _sh = E["sheet_"].iloc[0] if len(E) else "S"; _T = TUP[_sh]
    sl_, sh_, dlo_, dhi_nm, dhi_mx = [], [], [], [], []; kinds = set(); skip_w = skip_t = skip_m = 0; nm_nofreq = False; has_max_daily = False
    for x in (_T[i] for i in E.index):
        ovr = None
        if x.tim == "minute":
            ovr = MIN_OVR.get((x.sheet_, x.Index))
            if ovr is None: skip_t += 1; skip_m += 1; continue                        # minute rows are used only when a physician gave a real times-per-day
        elif x.tim not in ("day", "dose", "", "nan"): skip_t += 1; continue          # per hour / week rows (infusion rates) are not compared
        p = per_dose(x, w, mode)
        if isinstance(p, str): skip_w += 1; continue
        if p is None: continue
        lo, hi, kd = p; kinds.add(kd)
        if ovr is not None:
            f_hi = ovr[1] if ovr[1] == ovr[1] else ovr[0]; f_lo = ovr[0] if ovr[0] == ovr[0] else 1.0; kinds.add("frequency set by physician (was minutes)")
        else:
            f_hi = x.f1 if x.f1 == x.f1 else (x.fmax if x.fmax == x.fmax else (x.fmin if x.fmin == x.fmin else np.nan))
            f_lo = x.f1 if x.f1 == x.f1 else (x.fmin if x.fmin == x.fmin else 1.0)       # lowest daily total: lowest dose x lowest frequency (once a day if STABLE says nothing)
        if x.typ == "maximum":
            if f_hi == f_hi: sh_.append(hi); dhi_mx.append(hi * f_hi)               # a maximum WITH frequency = per-dose cap x times per day
            else: dhi_mx.append(hi); has_max_daily = True                            # a maximum WITHOUT frequency = daily maximum
        else:
            sl_.append(lo); sh_.append(hi); dlo_.append(lo * f_lo)
            if f_hi == f_hi: dhi_nm.append(hi * f_hi)
            else: nm_nofreq = True
    dhi = max(dhi_mx + dhi_nm) if dhi_mx else (max(dhi_nm) if dhi_nm and not nm_nofreq else np.nan)   # no maximum row and some row has no frequency -> no daily range
    return {"sl": min(sl_) if sl_ else np.nan, "sh": max(sh_) if sh_ else np.nan, "dlo": min(dlo_) if dlo_ else np.nan, "dhi": dhi, "emax": max(dhi_mx) if dhi_mx else np.nan, "kinds": " | ".join(sorted(kinds)),
            "skip_w": skip_w, "skip_t": skip_t, "skip_m": skip_m, "stable_no_freq": bool(nm_nofreq and not dhi_mx)}
def _comb(a, b):      # v16: widest range of the normal rows (a) and the renal rows (b)
    K_ = ("sl", "sh", "dlo", "dhi", "emax", "kinds", "skip_w", "skip_t", "skip_m", "stable_no_freq")
    if a["dhi"] != a["dhi"]: return {k: a[k] for k in K_}                       # normal rows give no daily upper limit: nothing to widen
    dhi = max(a["dhi"], b["dhi"]) if b["dhi"] == b["dhi"] else a["dhi"]
    dlo = min(a["dlo"], b["dlo"]) if (a["dlo"] == a["dlo"] and b["dlo"] == b["dlo"]) else np.nan      # v18: renal rows without a lower limit -> no lower limit (one-sided)
    emax = a["emax"] if (a["emax"] == a["emax"] and a["emax"] >= dhi * 0.9999) else np.nan              # v18: only the normal written maximum; a renal cap is never a CRITICAL threshold here
    nz = lambda f, xs: f([v for v in xs if v == v]) if any(v == v for v in xs) else np.nan
    return {"sl": nz(min, (a["sl"], b["sl"])), "sh": nz(max, (a["sh"], b["sh"])), "dlo": dlo, "dhi": dhi, "emax": emax,
            "kinds": " | ".join(sorted({k for k in (a["kinds"] + " | " + b["kinds"]).split(" | ") if k})), "skip_w": a["skip_w"] + b["skip_w"], "skip_t": a["skip_t"] + b["skip_t"],
            "skip_m": a["skip_m"] + b["skip_m"], "stable_no_freq": a["stable_no_freq"]}
# ---------------- STEPS 1-6 for one patient situation (cached) ----------------
_dc, _lc = {}, {}
_fbc = {}
def _fb(d):          # v14: drug has the no-indication fallback (column "If no indication matched" = VTE prophylaxis on its rows)
    if d not in _fbc: D0 = _dc[d][0]; _fbc[d] = bool("If no indication matched" in D0.columns and (D0["If no indication matched"].str.strip().str.lower() == "vte prophylaxis").any())
    return _fbc[d]
def limits(d, age, w, rt, pcon, cr, first=False, scr=None, cday=None, unst=False):
    if d not in _dc: _dc[d] = (drug_rows(S, d), drug_rows(R, d))
    D, RR = _dc[d]; r = {"n0": len(D)}; D = D[D["hasf"]]; RR = RR[RR["hasf"]]
    r["loading_note"] = ""
    if len(D) and (D["typ"] == "loading").any():            # v13 item 2: STABLE loading rows only inside STABLE's loading period
        lm = (D["typ"] == "loading").values; du = D["ldur"].values
        allow = np.where(np.isnan(du), bool(first), (cday is not None) and (cday <= np.nan_to_num(du, nan=0) + 1e-9))
        if (lm & ~allow).any(): D = D[~(lm & ~allow)]; r["loading_note"] = "loading rows not used (outside STABLE loading period)"
        else: r["loading_note"] = "loading rows used (inside STABLE loading period)"
    r["n1"] = len(D); keep = np.ones(len(D), bool); r["has_kidney_rules"] = bool(len(RR) > 0)
    r["kidney_partial"] = False                                         # v16: set in step 6
    # 2 age (v43 rule)
    if age is None: r["age_note"] = "age missing: all age groups used"
    else:
        okm = ((D["amin"].isna()) | (D["amax"].isna()) | ((D["amin"] <= age) & (age < D["amax"]))).values if len(D) else np.array([], bool)
        if okm.any(): keep &= okm; r["age_note"] = "STABLE has rows for this age"
        else:
            amax_all = D["amax"].max() if len(D) else np.nan
            if amax_all == amax_all and age >= amax_all: keep &= (D["amax"] == amax_all).values; r["age_note"] = "age above STABLE's oldest group: oldest group rows used"
            else: r["age_note"] = "no STABLE row for this age: all age groups used"
    r["n2"] = int(keep.sum())
    # 3 weight (v43 rule: weight missing = no weight filtering)
    if w is None: r["weight_note"] = "weight missing: no weight filtering; per-kg STABLE rows cannot be used"
    else:
        keep &= np.array([(b is None) or inside(w, b[0], b[1]) for b in D["wb"]], bool) if len(D) else keep; r["weight_note"] = ""
    r["n3"] = int(keep.sum())
    # 4 route
    if rt == "OTHER": keep[:] = False; r["route_note"] = "order route is not one STABLE lists (OTHER): dose not compared"
    elif rt == "": r["route_note"] = "order route missing: all STABLE routes used"
    else:
        keep &= np.array([(x == "" or x == rt) for x in D["rt"]], bool) if len(D) else keep; r["route_note"] = ""
    r["n4"] = int(keep.sum())
    # 5 indication (disease words)
    E = D[keep]; hit = np.array([bool(c & pcon) for c in E["con"]], bool) if len(E) else np.array([], bool)
    r["groups_found"] = ", ".join(sorted(pcon))
    if hit.any(): keep[np.where(keep)[0][~hit]] = False; r["ind_status"] = "MATCHED patient disease: only those STABLE indications used"
    elif _fb(d) and len(E) and (_pro := E["pro"].values.astype(bool)).any():
        keep[np.where(keep)[0][~_pro]] = False; r["ind_status"] = "PROPHYLAXIS assumed: no STABLE treatment indication matched the diagnoses; only STABLE VTE-prophylaxis rows used"      # v13 item 3
    elif not len(pcon): r["ind_status"] = "no disease group found in the diagnoses: general fallback (all STABLE indications used)"
    else: r["ind_status"] = "no STABLE indication matched: general fallback (all STABLE indications used)"
    r["n5"] = int(keep.sum()); E = D[keep]
    r["wdep"] = bool(w is None and len(E) and (E[["pk", "pkmn", "pkmx", "pkiu"]].notna().any(axis=1) | E["wb"].notna()).any())      # v22: rows left need a weight
    # 6 kidney (v16: one rule)
    used = None; comb = None; r["kidney_other_ind"] = False; r["kidney_partial"] = False
    r["kidney_status"] = "no kidney rule in STABLE for this drug"
    _mode = "matched" if hit.any() else ("prophylaxis" if r["ind_status"].startswith("PROPHYLAXIS") else "general")      # the Stage B result decides which renal rows may be used
    if len(RR):
        okb, fit, bnd = [], [], []
        for _, x in RR.iterrows():
            if x["cb"] is not None and not (x["cmin"] == x["cmin"] or x["cmax"] == x["cmax"]): lo, hi = x["cb"]
            else: lo, hi = (x["cmin"] if x["cmin"] == x["cmin"] else None), (x["cmax"] if x["cmax"] == x["cmax"] else None)
            bnd.append((lo, hi))
            if lo is None and hi is None: okb.append(False); fit.append(False); continue                    # no band written
            if lo is not None and lo >= 50 and hi is None: okb.append(False); fit.append(False); continue   # band = normal kidney function: normal dose
            dose_pos = any(v == v and v > 0 for v in (x["sg"], x["mn"], x["mx"], x["pk"], x["pkmn"], x["pkmx"]))   # dose 0 or blank = 'no adjustment'
            route_ok = x["rt"] == rt or (x["rt"] == "" and (rt == "" or r["n4"] > 0))           # a kidney row without a route only changes a dose STABLE has for this route (step 4)
            okb.append(dose_pos and route_ok); fit.append(cr is not None and inside(cr, lo, hi))
        okb = np.array(okb, bool); fit = np.array(fit, bool) & okb
        hk = np.array([bool(c & pcon) for c in RR["con"]], bool)                                # renal rows of the patient's disease
        gen = (RR["Indication"].str.strip() == "").values               # renal rows without an indication apply to every indication
        if _mode == "matched": allow = hk | gen
        elif _mode == "prophylaxis": allow = RR["pro"].values.astype(bool) | gen
        else: allow = np.ones(len(RR), bool)                                                     # general fallback: all renal rows, as Stage B uses all rows
        _src = {"matched": "rows of the patient's disease or without an indication", "prophylaxis": "prophylaxis rows or rows without an indication", "general": "all renal rows: no indication matched"}[_mode]
        if cr is not None and fit.any():
            if (fit & allow).any(): used = RR[fit & allow]; r["kidney_status"] = "KIDNEY BAND USED: renal dose replaces normal dose (" + _src + ")"
            else: r["kidney_other_ind"] = True; r["kidney_status"] = "renal rows fit this CrCl only for another indication: normal dose used"
        elif cr is None or unst:
            A_ = okb & allow
            above = bool(A_.any()) and cr is not None and all(bnd[i][1] is not None and cr > bnd[i][1] for i in np.where(A_)[0])     # v18: CrCl above EVERY allowed band
            if A_.any() and (cr is None or above):
                comb = RR[A_]; r["kidney_partial"] = True
                r["kidney_status"] = ("CrCl missing" if cr is None else "kidney function unstable and CrCl above every renal band") + ": normal and renal rows combined, widest range (" + _src + ")"
            elif A_.any(): r["kidney_status"] = "kidney function unstable, CrCl below or between the renal bands: normal dose used"
            else: r["kidney_status"] = ("CrCl missing" if cr is None else "kidney function unstable") + ": no renal row for this indication / route, normal dose used"
        else: r["kidney_status"] = "no kidney band applies: normal dose used"
    r["n6"] = len(used) if used is not None else (len(E) + len(comb) if comb is not None else len(E))
    EE = used if used is not None else E
    r.update(build(EE, w, "mg")); r["u"] = build(EE, w, "unit")
    if comb is not None: r.update(_comb(r, build(comb, w, "mg"))); r["u"] = _comb(r["u"], build(comb, w, "unit"))      # v16: normal + renal rows, widest range
    r["range_note"] = ""; r["no_overlap"] = False
    if RANGE_MODE != "A" and used is None and comb is None and hit.any() and r["dlo"] == r["dlo"] and r["dhi"] == r["dhi"]:
        gs = sorted({g for c in EE["con"] for g in c if g in pcon})
        if len(gs) >= 2:
            lows, highs = [], []
            for g in gs:
                b = build(EE[EE["con"].map(lambda c: g in c)], w, "mg")
                if b["dlo"] == b["dlo"]: lows.append(b["dlo"])
                if b["dhi"] == b["dhi"]: highs.append(b["dhi"])
            if lows and highs:
                if max(lows) > min(highs): r["no_overlap"] = True; r["range_note"] = "ranges of the patient's diseases do not overlap (" + ", ".join(gs) + "): widest range used"
                else:
                    r["dlo"] = max(lows) if RANGE_MODE == "B" else min(lows); r["dhi"] = min(highs)
                    r["range_note"] = ("strict overlap" if RANGE_MODE == "B" else "mixed (lowest min, lowest max)") + " of: " + ", ".join(gs)
    r["ext_ids"] = ""; r["ext_note"] = ""; r["ext_partial"] = False
    if d in EXT: ext_apply(r, d, age, w, rt, pcon, cr, first, scr)
    return r
# ---------------- STEPS 7-8 per order ----------------
def judge(o, r):
    unit = o["dose_unit_clean"] == "UNIT"; uw = "units" if unit else "mg"
    lo_o = o["dose_unit_value"] if unit else o["dose_mg"]; hi_o = lo_o; f = o["times_per_day"]
    if r["n0"] == 0: return "NOT CHECKED", "drug not found in STABLE", "", np.nan
    if r["n1"] == 0: return "NOT CHECKED", "STABLE lists no frequency for any dose of this drug", "", np.nan
    if o["flag: combination or flush"] == "YES": return "NOT CHECKED", "combination product or flush: dose is not a single drug amount", "", np.nan
    if o["flag: bag/infusion product"] == "YES": return "NOT CHECKED", "infusion bag product: not judged as an injection (infusion rules not in this demo)", "", np.nan
    if o["dose_unit_clean"] not in ("mg", "UNIT"): return "NOT CHECKED", "ordered dose is not in mg or units", "", np.nan
    if lo_o != lo_o: return "NOT CHECKED", "ordered dose missing", "", np.nan
    if r["n5"] == 0 and r["n6"] == 0: return "NOT CHECKED", r["route_note"] or "no STABLE row left after age / weight / route", "", np.nan
    if r["skip_w"] or r["wdep"]: return "NOT CHECKED", "weight missing: dose depends on weight", "", np.nan      # v22: per-kg or weight-band rows
    if r["dhi"] != r["dhi"] and r["skip_m"]: return "NOT CHECKED", "STABLE rows for this order are timed in MINUTES (injection / infusion time): no daily frequency yet - a physician must set it (MINUTE_ROWS_FOR_PHYSICIAN.csv)", "", np.nan
    if r["dhi"] != r["dhi"] and unit and not r["kinds"]: return "NOT CHECKED", "STABLE has no unit-based (units / IU) dose with a frequency for this drug / route / indication", "", np.nan
    if r["dhi"] != r["dhi"]: return "NOT CHECKED", "no STABLE dose with a frequency left", "", np.nan
    how = "DAILY: dose x times per day vs STABLE daily range (dose x frequency)"; a, b = lo_o * f, hi_o * f; lo_l, hi_l = r["dlo"], r["dhi"]
    bad, ratio = [], np.nan
    if hi_l == hi_l and b > hi_l * 1.0001: bad.append("ABOVE"); ratio = round(b / hi_l, 2)
    if lo_l == lo_l and a < lo_l * 0.9999: bad.append("BELOW")
    res = "WITHIN STABLE RANGE" if not bad else " AND ".join(bad) + " STABLE RANGE"
    return res, (("ordered %s-%s vs STABLE %s-%s " + uw) % (round(a, 2), round(b, 2), round(lo_l, 2) if lo_l == lo_l else "?", round(hi_l, 2) if hi_l == hi_l else "?")) if bad else "", how, ratio
def prio(o, r, res, reason):
    """5 labels from the comparison. res = text from judge(). No IDs here."""
    if res == "NOT CHECKED": return "NOT CHECKED", reason
    unit = o["dose_unit_clean"] == "UNIT"; daily = (o["dose_unit_value"] if unit else o["dose_mg"]) * o["times_per_day"]
    if res.startswith("ABOVE"):
        em = r["emax"]
        if em == em and daily > em * (1 + CRIT): return "CRITICAL", "ordered daily %s is %s%% above the written daily maximum %s (limit for CRITICAL: +%d%%)" % (round(daily, 2), round((daily / em - 1) * 100), round(em, 2), round(CRIT * 100))
        return "WARN", reason
    if "BELOW" in res: return "WARN", reason
    pr = []          # v21: INFO only when a patient input the rows need is missing / unreliable and STABLE has no default
    if r["ind_status"].startswith(("no disease", "no STABLE")): pr.append("no disease matched: general STABLE range used")      # (1)
    if r["kidney_partial"]: pr.append("CrCl missing or unstable: renal rows added")                                            # (2)
    if r["ext_partial"]: pr.append("label rule not checked: " + r["ext_note"])                                                 # (3)
    return ("INFO", "inside the STABLE range, but the check was partial: " + "; ".join(pr)) if pr else ("PASS", "")
def gap_notes(r):    # v21: knowledge gaps, logged only (never change the label)
    g = []
    if r["dlo"] != r["dlo"] or r["dhi"] != r["dhi"]: g.append("one-sided STABLE range (maximum only)")
    a = r["age_note"]
    if a.startswith("age above"): g.append("age above STABLE's oldest group")
    elif a.startswith("no STABLE row for this age"): g.append("no STABLE row for this age")
    elif a.startswith("age missing"): g.append("age missing")
    if r.get("kidney_other_ind"): g.append("renal rows only for another indication")
    if r["no_overlap"]: g.append("ranges of the patient's diseases do not overlap")
    return "; ".join(g)
# ---- speed: orders in the same STABLE age group / weight band / kidney band get the same limits, so they share one calculation ----
_ae = set(S["amin"].dropna()) | set(S["amax"].dropna()); _we = {v for b in S["wb"] if b for v in b if v is not None}
_ce = set(R["cmin"].dropna()) | set(R["cmax"].dropna()) | {v for b in R["cb"] if b for v in b if v is not None}
if EXTR:                                                                  # label rules use exact edges: CrCl bands and the age / weight values of Rule criteria
    _ce |= {v for x in EXTR for v in (x.cmin, x.cmax) if v == v}
    for x in EXTR:
        for v_, op, th in (x.crit[2] if x.crit else []):
            if v_ == "age": _ae.add(float(th))
            elif v_ == "weight": _we.add(float(th))
CRTH = sorted({(op, th) for x in EXTR if x.crit for v_, op, th in x.crit[2] if v_ == "creatinine"}); CREATDRUGS = {x.drug for x in EXTR if x.crit and any(c[0] == "creatinine" for c in x.crit[2])}
EXTFIRST = {x.drug for x in EXTR if x.first_max == x.first_max}
AE, WE, CE = (np.array(sorted(e)) for e in (_ae, _we, _ce))
def _lab(v, E):   # same label = same band; a value exactly on an edge gets its own label (STABLE bands include both ends)
    if v is None: return -1
    i = int(np.searchsorted(E, v, side="left")); return i * 2 + int(i < len(E) and E[i] == v)
PKR = {}          # drugs with a dose per kg: the limit then depends on the EXACT weight, but only for patients whose age fits that row's age group
for _df in (S, R):
    _m = _df[["pk", "pkmn", "pkmx"]].notna().any(axis=1) & ~_df["_g"].str.contains(r"/|\+| and ")
    _lo = _df["amin"].fillna(0) if "amin" in _df.columns else pd.Series(0.0, index=_df.index); _hi = _df["amax"] if "amax" in _df.columns else pd.Series(np.nan, index=_df.index)
    _top = _hi.groupby(_df["_g"]).transform("max"); _hi = _hi.where(_hi != _top, np.inf).fillna(np.inf)
    for g_, a_, b_ in zip(_df["_g"][_m], _lo[_m], _hi[_m]): PKR.setdefault(g_, []).append((a_, b_))
_nc = {}
def need_exact_w(d, age):
    k = (d, age)
    if k not in _nc: _nc[k] = any(age is None or (a_ <= age < b_) for a_, b_ in PKR.get(d, []))
    return _nc[k]
res = []; RC = None
def _rows(df):          # rows as dicts, 50,000 at a time (memory)
    for i in range(0, len(df), 50000): yield from df.iloc[i:i + 50000].to_dict("records")
print("judging", len(O), "orders ...", flush=True); _n = 0
for o in _rows(O):
    _n += 1
    if _n % 50000 == 0: print("  judged %d of %d orders | %d min | %d different patient situations" % (_n, len(O), (_time.time() - _T0) / 60, len(_lc)), flush=True)
    d = str(o["drug"]).lower().strip()
    age = o["age_at_order"] if o["age_at_order"] == o["age_at_order"] else None; w = o["weight_kg"] if o["weight_kg"] == o["weight_kg"] else None
    cr = o["crcl_ml_min"] if o["crcl_ml_min"] == o["crcl_ml_min"] else None; pc = patient_groups(o["diagnosis_line"]); rt = o["route_clean"]
    fst = bool(o["first_order_in_stay"]) if (d in EXTFIRST or d in LOADDRUGS) else False
    scr = (o["creatinine_mg_dl"] if o["creatinine_mg_dl"] == o["creatinine_mg_dl"] else None) if d in CREATDRUGS else None
    cday = float(min(math.floor(float(o["course_day"])), 400)) if d in LOADDRUGS else None      # whole days since the course started
    unst = str(o.get("kidney_unstable", "")) == "YES"
    key = (d, _lab(age, AE), w if need_exact_w(d, age) else _lab(w, WE), rt, pc, _lab(cr, CE), fst, None if scr is None else tuple(_cmp(scr, op, th) for op, th in CRTH), cday, unst)
    if key not in _lc: _lc[key] = limits(d, age, w, rt, pc, cr, fst, scr, cday, unst)
    r = dict(_lc[key]); _u = r.pop("u")
    if o["dose_unit_clean"] == "UNIT": r.update(_u); r["range_note"] = ""; r["no_overlap"] = False; r["ext_ids"] = ""; r["ext_note"] = ""; r["ext_partial"] = False        # no extension rule is written for doses in units
    r["result"], r["reason"], r["how_compared"], r["ratio_over_limit"] = judge(o, r)
    r["priority"], r["reason"] = prio(o, r, r["result"], r["reason"]); r["comparison"] = "" if r["result"] == "NOT CHECKED" else r["result"]
    r["gap_notes"] = "" if r["result"] == "NOT CHECKED" else gap_notes(r)      # v21
    if RC is None: RC = list(r)
    res.append(tuple(r[c] for c in RC))
ids = ["ROW_NUMBER_IN_FILE", "subject_id", "hadm_id", "drug", "starttime"]
X = pd.concat([O[ids + ["route_clean", "age_at_order", "weight_kg", "crcl_ml_min", "dose_mg", "dose_range_low_mg", "dose_range_high_mg", "times_per_day", "dose_unit_clean", "dose_unit_value", "n_orders_merged", "last_starttime", "first_order_in_stay", "same_day_orders", "course_day", "creatinine_mg_dl", "kidney_unstable", "crcl_ml_min_original"]].reset_index(drop=True), pd.DataFrame(res, columns=RC)], axis=1)
STEPS = [("STEP1_drug_match", "STABLE rows for this drug; only rows with a frequency are kept"), ("STEP2_age_filter", "Keep rows whose age range fits the patient"), ("STEP3_weight_filter", "Keep rows whose weight band fits the patient"),
 ("STEP4_route_filter", "Keep rows with the same route"), ("STEP5_indication", "Keep rows for a disease the patient has (disease words); otherwise general fallback"), ("STEP6_kidney", "Kidney band replaces normal dose; CrCl missing, or unstable and outside every band: normal + renal rows combined"),
 ("STEP7_dose_compare", "Compare ordered dose with STABLE: daily total vs daily range; single dose only as fallback"), ("STEP8_final_result", "Final answer for the order")]
def save(name, df):
    df.to_csv(f"{OUT}/{name}.csv", index=False)
    try: df.head(MAXX).to_excel(f"{OUT}/{name}.xlsx", index=False, sheet_name=name[:31])
    except Exception as e: print("  excel failed for", name, e)
B, A_ = "STABLE rows BEFORE this step", "STABLE rows AFTER this step"
def chg(b, a_, what): return np.where(b == a_, "nothing removed", np.where(a_ == 0, "ALL rows removed: " + what, (b - a_).astype(int).astype(str) + " rows removed (" + what + ")"))
base = X[["ROW_NUMBER_IN_FILE", "subject_id", "drug", "starttime"]].rename(columns={"ROW_NUMBER_IN_FILE": "order_row"})
def mk(**cols): return pd.concat([base, pd.DataFrame(cols)], axis=1)
fmt_ = lambda v: v.round(2).map(lambda z: "?" if pd.isna(z) else "%g" % z)
rng = lambda lo, hi: np.where(lo.isna() & hi.isna(), "", fmt_(lo) + " to " + fmt_(hi) + np.where(X.dose_unit_clean == "UNIT", " units", " mg"))
ordd = X.dose_mg.fillna(X.dose_unit_value)
FILES = {
 "STEP1_drug_match": mk(**{"STABLE rows for this drug": X.n0, "rows with a frequency (kept)": X.n1, "what happened": np.where(X.n0 == 0, "drug not found in STABLE", np.where(X.n1 == 0, "STABLE lists no frequency for this drug: nothing to compare", (X.n0 - X.n1).astype(str) + " rows removed (no frequency)"))}),
 "STEP2_age_filter": mk(**{"patient age": X.age_at_order, B: X.n1, A_: X.n2, "what happened": X.age_note + np.where(X.n1 > X.n2, "; " + (X.n1 - X.n2).astype(str) + " rows removed", "")}),
 "STEP3_weight_filter": mk(**{"patient weight kg": X.weight_kg, B: X.n2, A_: X.n3, "what happened": np.where(X.weight_note != "", X.weight_note, chg(X.n2, X.n3, "weight band"))}),
 "STEP4_route_filter": mk(**{"order route": X.route_clean, B: X.n3, A_: X.n4, "what happened": np.where(X.route_note != "", X.route_note, chg(X.n3, X.n4, "different route"))}),
 "STEP5_indication": mk(**{"disease groups found in the diagnoses": X.groups_found, B: X.n4, A_: X.n5, "what happened": X.ind_status}),
 "STEP6_kidney": mk(**{"patient kidney score CrCl": X.crcl_ml_min, B: X.n5, A_: X.n6, "what happened": X.kidney_status}),
 "STEP7_dose_compare": mk(**{"ordered dose": ordd, "dose unit": X.dose_unit_clean, "times per day": X.times_per_day, "STABLE daily range": rng(X.dlo, X.dhi), "dose types used": X["kinds"],
     "rows skipped (per minute/hour/week)": X.skip_t, "per-kg rows skipped (no weight)": X.skip_w, "how compared": X.how_compared}),
 "STEP8_final_result": mk(**{"RESULT": X.priority, "comparison with STABLE": X.comparison, "why": X.reason, "label rules": X.ext_note, "how compared": X.how_compared, "ordered / limit": X.ratio_over_limit})}
for nme, df in FILES.items(): save(nme, df); print("written", nme)
fun = pd.DataFrame([("orders before removal", len(X) + len(REM)), ("removed: no route or no frequency", len(REM)), ("start: orders in the engine", len(X)), ("STEP1 orders with the drug in STABLE, with a frequency", int((X.n1 > 0).sum())), ("STEP2 orders still with >=1 row", int((X.n2 > 0).sum())), ("STEP3", int((X.n3 > 0).sum())), ("STEP4", int((X.n4 > 0).sum())),
  ("STEP5", int((X.n5 > 0).sum()))] + [("FINAL " + k, int(v)) for k, v in X.priority.value_counts().items()], columns=["step", "orders"])
print(fun.to_string(index=False)); print(X.how_compared.value_counts().to_string()); print(X[X.priority == "NOT CHECKED"].reason.value_counts().head(8).to_string())
gtab = S.groupby("Indication").agg(stable_rows=("Generic", "size")).reset_index(); gtab["disease groups"] = gtab["Indication"].map(lambda t: ", ".join(sorted(stable_groups(t))) or "NONE (not mapped; only used in the general fallback)")
gtab = gtab.sort_values("stable_rows", ascending=False)
readme = pd.DataFrame([(n, q) for n, q in STEPS] + [("NOTE", "Labels: PASS / INFO / WARN / CRITICAL / NOT CHECKED. PASS = inside the STABLE range with a matched disease and nothing missing (it means 'inside the reference range', not 'safe'). INFO = inside the range but the check was partial. WARN = outside the range. CRITICAL = above a WRITTEN daily maximum by more than CRIT_MARGIN (research setting, not clinically validated). The disease-word lists are DRAFT and need physician approval. Orders with no route or no frequency were REMOVED before step 1 (REMOVED_orders.csv). No infusion-rate, treatment-phase or pregnancy rules. Extension rules come from the sheet 'Extension (reviewed subset)'.")], columns=["file", "what it shows"])
with pd.ExcelWriter(f"{OUT}/ENGINE_STEPS_ALL.xlsx", engine="openpyxl") as w_:
    readme.to_excel(w_, sheet_name="0_README", index=False); fun.to_excel(w_, sheet_name="1_how_many_orders_left", index=False)
    X.drop(columns=[c for c in ("n1", "n2", "n3", "n4", "n5", "n6")]).head(MAXX).to_excel(w_, sheet_name="2_technical_table", index=False); gtab.to_excel(w_, sheet_name="3_STABLE_indication_groups", index=False)
# ---------------- AFTER THE CORE (IDs used here only): drug course result = worst order; stay result = worst drug course ----------------
RANK = {"NOT CHECKED": 0, "PASS": 1, "INFO": 2, "WARN": 3, "CRITICAL": 4}; INV = {v: k for k, v in RANK.items()}
X["_rank"] = X["priority"].map(RANK); X["daily_dose"] = X["dose_mg"].fillna(X["dose_unit_value"]) * X["times_per_day"]; X["_nm"] = pd.to_numeric(X["n_orders_merged"], errors="coerce").fillna(1)
ORD = ["ROW_NUMBER_IN_FILE", "subject_id", "hadm_id", "drug", "route_clean", "starttime", "dose_mg", "dose_unit_clean", "dose_unit_value", "times_per_day", "daily_dose", "age_at_order", "weight_kg", "crcl_ml_min", "first_order_in_stay", "same_day_orders", "priority", "comparison", "reason", "dlo", "dhi", "emax", "range_note", "ext_ids", "ext_note", "ind_status", "groups_found", "kidney_status", "age_note", "weight_note", "how_compared", "ratio_over_limit", "n_orders_merged", "last_starttime", "gap_notes"]
X[ORD].rename(columns={"dlo": "stable_daily_low", "dhi": "stable_daily_high", "emax": "written_daily_maximum"}).to_csv(OUT + "/ORDER_RESULTS.csv", index=False); print("written ORDER_RESULTS.csv", len(X))
ck = ["subject_id", "hadm_id", "drug", "route_clean"]
def worst_reason(g): return g.loc[g["_rank"].idxmax(), "reason"] if g["_rank"].max() > 0 else g["reason"].iloc[0]
C = X.groupby(ck, sort=False).agg(orders_in_file=("priority", "size"), orders_before_merge=("_nm", "sum"), first_start=("starttime", "min"), last_start=("starttime", "max"), lowest_daily_dose=("daily_dose", "min"), highest_daily_dose=("daily_dose", "max"),
    different_daily_doses=("daily_dose", "nunique"), same_day_multiple_orders=("same_day_orders", lambda v: bool((v > 1).any())), n_PASS=("priority", lambda v: int((v == "PASS").sum())), n_INFO=("priority", lambda v: int((v == "INFO").sum())),
    n_WARN=("priority", lambda v: int((v == "WARN").sum())), n_CRITICAL=("priority", lambda v: int((v == "CRITICAL").sum())), n_NOT_CHECKED=("priority", lambda v: int((v == "NOT CHECKED").sum())), _rank=("_rank", "max")).reset_index()
C["course_result"] = C["_rank"].map(INV)
_wr = X.sort_values("_rank", ascending=False).drop_duplicates(ck)[ck + ["reason"]].rename(columns={"reason": "reason_of_worst_order"}); C = C.merge(_wr, on=ck, how="left")
C.drop(columns="_rank").to_csv(OUT + "/DRUG_COURSE_RESULTS.csv", index=False); print("written DRUG_COURSE_RESULTS.csv", len(C))
C["_rank"] = C["course_result"].map(RANK)
St = C.groupby(["subject_id", "hadm_id"], sort=False).agg(drugs=("drug", "nunique"), drug_courses=("drug", "size"), orders_in_file=("orders_in_file", "sum"), courses_PASS=("course_result", lambda v: int((v == "PASS").sum())), courses_INFO=("course_result", lambda v: int((v == "INFO").sum())),
    courses_WARN=("course_result", lambda v: int((v == "WARN").sum())), courses_CRITICAL=("course_result", lambda v: int((v == "CRITICAL").sum())), courses_NOT_CHECKED=("course_result", lambda v: int((v == "NOT CHECKED").sum())), _rank=("_rank", "max")).reset_index()
St["stay_result"] = St["_rank"].map(INV)
_wd = C.sort_values("_rank", ascending=False).drop_duplicates(["subject_id", "hadm_id"])[["subject_id", "hadm_id", "drug"]].rename(columns={"drug": "drug_with_worst_result"}); St = St.merge(_wd, on=["subject_id", "hadm_id"], how="left")
St.drop(columns="_rank").to_csv(OUT + "/STAY_RESULTS.csv", index=False); print("written STAY_RESULTS.csv", len(St))
summ = pd.DataFrame({"level": ["orders", "drug courses", "stays"], **{k: [int((X.priority == k).sum()), int((C.course_result == k).sum()), int((St.stay_result == k).sum())] for k in ["PASS", "INFO", "WARN", "CRITICAL", "NOT CHECKED"]}})
summ["total"] = summ[["PASS", "INFO", "WARN", "CRITICAL", "NOT CHECKED"]].sum(axis=1); summ.to_csv(OUT + "/SUMMARY_BY_LEVEL.csv", index=False); print(summ.to_string(index=False))
print("\nrange rule", RANGE_MODE, "- how the disease ranges were combined:"); print(X["range_note"].str.split(" of: ").str[0].str.split(" \\(").str[0].replace("", "(only one disease group or none: nothing to combine)").value_counts().to_string())
print("done")
