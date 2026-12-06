#!/bin/sh
# run_all.sh - runs the whole PULSE-Rx release in order. Paths come from config.yaml (or the file named by PULSE_RX_CONFIG).
# Every step refuses to overwrite its own earlier output where the original did; start from an empty OUTPUT_DIR.
set -e
cd "$(dirname "$0")"
PY=${PYTHON:-python3}
step() { echo; echo "==== $1"; "$PY" "$1"; }
step 01_preprocessing/extract_mimic.py
step 01_preprocessing/link_poe.py
step 01_preprocessing/merge_order_lines.py
step 01_preprocessing/clean_rows.py
step 01_preprocessing/collapse_identical_rows.py
step 01_preprocessing/collapse_same_start_rows.py
step 01_preprocessing/extract_kidney_labs.py
step 01_preprocessing/build_orders.py
step 01_preprocessing/kidney_features.py
step 01_preprocessing/exclude_combinations.py
step 01_preprocessing/patient_weight.py
step 01_preprocessing/merge_identical_orders.py
step 03_engine/pulse_rx_engine.py
step 04_context_ablation/run_ablation.py
step 04_context_ablation/analyse_context_inputs.py
step 05_physician_scoring/score_physician_review.py
step 05_physician_scoring/write_physician_summary.py
step 06_tables_figures/make_tables_figures.py
echo; echo "ALL STEPS FINISHED"
