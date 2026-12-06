"""pulse_config.py - the ONE place where paths are defined.
Reads config.yaml next to this file (or the file named by the environment variable PULSE_RX_CONFIG) and gives every script
the MIMIC-IV folder, the knowledge-base workbook and the output folder, plus the fixed sub-folders inside OUTPUT_DIR.
Relative paths in the config file are read relative to the config file's own folder."""
import os, sys
try:
    import yaml
except ImportError:
    sys.exit("PyYAML is missing: pip install -r requirements.txt")
ROOT = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.abspath(os.path.expanduser(os.environ.get("PULSE_RX_CONFIG", os.path.join(ROOT, "config.yaml"))))
if not os.path.exists(CONFIG_FILE): sys.exit("config file not found: " + CONFIG_FILE)
with open(CONFIG_FILE) as _f: _C = yaml.safe_load(_f) or {}
def _path(key, required=True):
    v = _C.get(key)
    if v is None or str(v).strip() == "":
        if required: sys.exit("%s is not set in %s" % (key, CONFIG_FILE))
        return ""
    v = os.path.expanduser(str(v).strip())
    return v if os.path.isabs(v) else os.path.normpath(os.path.join(os.path.dirname(CONFIG_FILE), v))
MIMIC_DIR = _path("MIMIC_DIR")        # MIMIC-IV v3.1 folder that contains hosp/ and icu/
KB_PATH = _path("KB_PATH")            # STABLE knowledge base (.xlsx)
OUTPUT_DIR = _path("OUTPUT_DIR")      # every output goes below this folder (patient-level data: keep it private)
# optional, private inputs of the physician review (not distributed; step 05 is skipped when they are not set)
PHYSICIAN_WORKBOOK = _path("PHYSICIAN_WORKBOOK", False)
PHYSICIAN_KEY_BUILD = _path("PHYSICIAN_KEY_BUILD", False)
PHYSICIAN_KEY_FINAL = _path("PHYSICIAN_KEY_FINAL", False)
PHYSICIAN_BUILD_ENGINE_RESULTS = _path("PHYSICIAN_BUILD_ENGINE_RESULTS", False)
# fixed folders inside OUTPUT_DIR
PRE = os.path.join(OUTPUT_DIR, "preprocessing")
EXTRACTION_DIR = os.path.join(PRE, "extraction")              # extract_mimic.py
POE_DIR = os.path.join(PRE, "poe")                            # link_poe.py
MERGED_LINES_DIR = os.path.join(PRE, "merged_lines")          # merge_order_lines.py
CLEAN_DIR = os.path.join(PRE, "clean_rows")                   # clean_rows.py, collapse_identical_rows.py, collapse_same_start_rows.py
LABS_CSV = os.path.join(PRE, "kidney_labs", "labs_creatinine_potassium.csv")   # extract_kidney_labs.py
UNMERGED_DIR = os.path.join(PRE, "orders_unmerged")           # build_orders.py
KIDNEY_DIR = os.path.join(PRE, "kidney_features")             # kidney_features.py
COMBINATIONS_DIR = os.path.join(PRE, "combinations")          # exclude_combinations.py
WEIGHT_DIR = os.path.join(PRE, "weight")                      # patient_weight.py
ORDERS_DIR = os.path.join(PRE, "orders")                      # merge_identical_orders.py
ORDERS_CSV = os.path.join(ORDERS_DIR, "orders.csv")           # the final cohort (engine input)
ENGINE_DIR = os.path.join(OUTPUT_DIR, "engine")               # pulse_rx_engine.py
ABLATION_DIR = os.path.join(OUTPUT_DIR, "context_ablation")   # 04_context_ablation
PHYSICIAN_DIR = os.path.join(OUTPUT_DIR, "physician_review")  # 05_physician_scoring
TABLES_DIR = os.path.join(OUTPUT_DIR, "tables_figures")       # 06_tables_figures
INDICATION_MAP_DIR = os.path.join(ROOT, "02_indication_map")
ENGINE_PY = os.path.join(ROOT, "03_engine", "pulse_rx_engine.py")
if INDICATION_MAP_DIR not in sys.path: sys.path.insert(0, INDICATION_MAP_DIR)
