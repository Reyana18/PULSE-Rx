"""indication_map.py - (used by the engine) = indication_map_preprocessing.py with 3 fixes on the STABLE (text) side only; the patient (ICD code) side is unchanged.
 fix 1: "supraventricular" no longer also counts as "ventricular" arrhythmia (word border added)
 fix 2: "acute coronary syndrome" (= unstable angina, NSTEMI, STEMI) also counts as acute MI (it already counted as coronary disease, which covers unstable angina I20.0)
 fix 3: an indication about atrial fibrillation ("Prevention of Thromboembolism in AF", "Stroke Prophylaxis with AF") counts as AF only, not also venous thromboembolism / stroke;
        "Thromboembolic Stroke Prophylaxis" counts as stroke only (not venous thromboembolism) unless the text names a venous clot (venous, DVT, pulmonary embolism, VTE)
Older header (indication_map_preprocessing.py): diagnosis -> STABLE disease group, CODES ONLY on the patient side (no title words).
Same 21 group names as the first version of the map, so the engine needs no other change.
Patient side : a diagnosis counts for a group only if its ICD code starts with one of the listed code starts (ICD-9 and ICD-10 listed separately).
               Never counted: adverse effect / underdosing codes (T36-T50), drug-use codes (Z79), personal / family history (Z86, Z87, V12, V13, V15), screening, encounters.
               Counted on purpose (decision of the author): status of a past disease that still needs treatment: bypass / angioplasty / stent status, old MI, dialysis, kidney transplant.
STABLE side  : STABLE indication text (e.g. 'Congestive Heart Failure') is still read with word patterns (stable_groups), as in v1, with word borders added.
The word patterns and code lists were defined by the authors and have not been reviewed by a physician."""
import re
# group: (word pattern for STABLE text, ICD-9 starts, ICD-10 starts, ICD-9 exact codes)
CON = {
 "hypertension":                (r"(?<!pulmonary )(?<!arterial )(?<!portal )hypertens|\bhtn\b", ["401", "402", "403", "404", "405"], ["I10", "I11", "I12", "I13", "I15", "I16"], []),
 "pulmonary hypertension":      (r"pulmonary (?:arterial )?hypertens|\bpah\b", ["4160", "4168"], ["I270", "I272"], []),
 "heart failure":               (r"heart failure|cardiac failure|\bchf\b|congestive|ventricular failure|ventricular dysfunction|cardiac decompensation",
                                 ["428", "40201", "40211", "40291", "40401", "40403", "40411", "40413", "40491", "40493"], ["I50", "I110", "I130", "I132"], []),
 "atrial fibrillation":         (r"atrial fib|atrial flutter|\bafib\b", ["42731", "42732"], ["I48"], []),
 "ventricular arrhythmia":      (r"(?<!supra)ventricular (?:arrhythm|tachycard|fibrill)|\bvt\b|\bvf\b|torsade", ["4271", "42741", "42742", "4275"], ["I472", "I490", "I46"], []),
 "supraventricular arrhythmia": (r"supraventricular|\bsvt\b|\bpsvt\b|paroxysmal (?:atrial )?tachycard", ["4270"], ["I471"], []),
 "any arrhythmia":              (r"arrhythm|dysrhythm", ["427"], ["I47", "I48", "I49"], []),
 "angina":                      (r"angina", ["413", "4111"], ["I20", "I2511", "I257"], []),
 "acute MI":                    (r"myocardial infarction|\bmi\b|\bn?stemi\b|heart attack|acute coronary syndrome|\bacs\b", ["410"], ["I21", "I22"], []),
 "coronary disease":            (r"coronary|\bcad\b|\bpci\b|angioplasty|ischemic heart", ["411", "412", "413", "414"], ["I20", "I24", "I25", "Z951", "Z955", "Z9861", "T82855"], ["V4581", "V4582"]),
 "stroke":                      (r"stroke|\btia\b|cerebral infarct|cerebrovascular|cerebral thrombosis|cardioembolic", ["433", "434", "435"], ["I63", "G45"], []),
 "venous thromboembolism":      (r"venous thromb|thromboembol|deep vein thromb|deep venous thromb|\bdvt\b|pulmonary embol|\bvte\b|phlebothromb", ["4511", "4534", "4535", "4538", "4539", "4151", "4162"], ["I82", "I26", "I2782"], []),
 "hyperlipidemia":              (r"hyperlipid|hypercholesterol|dyslipid|hypertriglycerid|lipoid", ["272"], ["E78"], []),
 "kidney disease":              (r"\brenal|kidney", ["584", "585", "586", "403", "404", "28521"], ["N17", "N18", "N19", "I12", "I13", "Z992", "Z940", "D631", "E0822", "E0922", "E1022", "E1122", "E1322"], ["V4511", "V451", "V420"]),
 "diabetic kidney disease":     (r"nephropathy|diabetic kidney", ["2504"], ["E082", "E092", "E102", "E112", "E132"], []),
 "cirrhosis/ascites":           (r"cirrho|ascites", ["5712", "5715", "5716", "7895"], ["K703", "K7011", "K743", "K744", "K745", "K746", "R18"], []),
 "nephrotic syndrome":          (r"nephrotic", ["581"], ["N04"], []),
 "edema":                       (r"(?<!cerebral )(?<!macular )edema|diuresis|fluid overload", ["7823", "5184", "2766"], ["R60", "E877", "J81"], []),
 "hyperaldosteronism":          (r"aldosteron", ["2551"], ["E26"], []),
 "hypokalemia":                 (r"hypokal", ["2768"], ["E876"], []),
 "arthritis":                   (r"arthritis|osteoarthr|spondyl", ["714", "715", "7200"], ["M05", "M06", "M08", "M15", "M16", "M17", "M19", "M45"], [])}
SPECIFIC_ARR = {"atrial fibrillation", "ventricular arrhythmia", "supraventricular arrhythmia"}
def stable_groups(t):
    g = {k for k, v in CON.items() if re.search(v[0], str(t), re.I)}
    if "atrial fibrillation" in g: g -= {"venous thromboembolism", "stroke"}                                      # v4 fix 3
    if "stroke" in g and not re.search(r"venous|deep vein|\bdvt\b|pulmonary embol|\bvte\b", str(t), re.I): g -= {"venous thromboembolism"}
    return frozenset(g - {"any arrhythmia"} if g & SPECIFIC_ARR else g)
_CODE_CACHE = {}
def code_groups(code):
    c = str(code).strip().upper().replace(".", "")
    if c in _CODE_CACHE: return _CODE_CACHE[c]
    g = set()
    for k, (_, p9, p10, ex9) in CON.items():
        if c in ex9 or (p9 and c[:1].isdigit() and c.startswith(tuple(p9))) or (p10 and c[:1].isalpha() and c.startswith(tuple(p10))): g.add(k)
    _CODE_CACHE[c] = frozenset(g); return _CODE_CACHE[c]
_pc = {}
def patient_groups(line):
    if line in _pc: return _pc[line]
    g = set()
    for it in str(line).split(" | "):
        code = it.strip().partition(" ")[0]
        if code: g |= code_groups(code)
    if g & SPECIFIC_ARR: g.add("any arrhythmia")
    _pc[line] = frozenset(g); return _pc[line]
