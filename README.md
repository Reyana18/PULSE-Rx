# PULSE-Rx: code release

PULSE-Rx is a rule-based audit of inpatient medication orders. It checks each order's daily dose for 28 cardiovascular drugs against a structured knowledge base (STABLE). The check uses the patient's context: route, age, weight, kidney function (Cockcroft–Gault CrCl), indication (ICD diagnoses) and loading period. Each order gets one label: PASS, INFO, WARN, CRITICAL or NOT CHECKED.

This repository has the code that rebuilds, from MIMIC-IV v3.1:
- the study cohort of 1,779,883 orders,
- the engine labels,
- the patient-context (leave-one-input-out) analysis,
- the scoring of the physician review,
- the numbers, tables and figure data of the paper.

It holds **code only**. It contains no MIMIC-IV data, no patient identifiers, no review cards and no per-order outputs.

## Requirements

- **MIMIC-IV v3.1.** Access requires a credentialed PhysioNet account and the signed data use agreement (https://physionet.org/content/mimiciv/3.1/). Download the `hosp/` and `icu/` modules; the original `.csv.gz` files can be used as they are.
- **Knowledge base (STABLE-RE).** The engine reads STABLE-RE, included as `knowledge_base/STABLE_RE.xlsx` (MD5 `6048d69b1ef71dabbf19379f449d1973`). It is a version of STABLE (figshare DOI [10.6084/m9.figshare.34077864](https://doi.org/10.6084/m9.figshare.34077864)) restructured for rule execution. The figshare tables are the reference dataset, but they have a different layout and cannot be read by the engine. Knowledge-base changes made for this study were approved by a physician.
- **Python 3.14.6** with the pinned packages in `requirements.txt`:
  ```sh
  python3.14 -m venv .venv
  .venv/bin/pip install -r requirements.txt
  ```
- **Hardware.** The run was verified on a machine with 16 GB RAM and 10 cores. Each engine run needs about 4.3 GB RAM, and the ablation runs two engines at a time (`PARALLEL=1` runs one at a time). Outputs need about 25 GB of disk; a full run took 2 h 16 min.

## Configuration

All paths are in one file, `config.yaml`:

| Key | Meaning |
|---|---|
| `MIMIC_DIR` | MIMIC-IV v3.1 folder that contains `hosp/` and `icu/` |
| `KB_PATH` | the STABLE-RE workbook, `knowledge_base/STABLE_RE.xlsx` (included) |
| `OUTPUT_DIR` | where every output is written. This is patient-level data: keep it private. |
| `PHYSICIAN_*` | optional, private inputs for step 05 (see below). Leave them blank to skip that step. |

To keep the release untouched, you can put your own copy of the config elsewhere and point to it with `export PULSE_RX_CONFIG=/path/to/my_config.yaml`. Relative paths are read relative to the config file's folder.

## How to run

Run everything in order with `sh run_all.sh` (it uses `$PYTHON`, default `python3`), or run the steps one at a time from the repository root:

| # | Script | What it does | Output (inside `OUTPUT_DIR`) |
|---|---|---|---|
| 1 | `01_preprocessing/extract_mimic.py` | Pulls the prescriptions of the 28 drugs plus the patients, creatinine/potassium labs, outpatient and ICU weights, and diagnoses of these patients | `preprocessing/extraction/` |
| 2 | `01_preprocessing/link_poe.py` | Adds the provider-order (poe) fields to each prescription row | `preprocessing/poe/` |
| 3 | `01_preprocessing/merge_order_lines.py` | Merges the lines of one order that were given together (linked through `emar_detail`) | `preprocessing/merged_lines/` |
| 4 | `01_preprocessing/clean_rows.py` | Removes unusable rows (no route, no frequency, bad times, unit not mg/UNIT, zero or text dose) | `preprocessing/clean_rows/11_*` |
| 5 | `01_preprocessing/collapse_identical_rows.py` | Collapses identical rows | `preprocessing/clean_rows/13_*` |
| 6 | `01_preprocessing/collapse_same_start_rows.py` | Collapses rows with the same start, dose, frequency and route (keeps the latest stop) | `preprocessing/clean_rows/14_*` |
| 7 | `01_preprocessing/extract_kidney_labs.py` | All creatinine and potassium results (all patients), used for the creatinine baseline | `preprocessing/kidney_labs/` |
| 8 | `01_preprocessing/build_orders.py` | Builds one row per order: canonical route, daily dose, age, weight, CrCl, diagnosis line; removes non-comparable rows | `preprocessing/orders_unmerged/` |
| 9 | `01_preprocessing/kidney_features.py` | Adds creatinine, its age, and KDIGO kidney instability; blanks CrCl when creatinine is older than 7 days | `preprocessing/kidney_features/` |
| 10 | `01_preprocessing/exclude_combinations.py` | Removes combination products the earlier flag missed | `preprocessing/combinations/` |
| 11 | `01_preprocessing/patient_weight.py` | Applies the patient-level weight check and recomputes CrCl where the weight changed | `preprocessing/weight/` |
| 12 | `01_preprocessing/merge_identical_orders.py` | Merges repeated orders that the engine would judge identically: **the final cohort** (1,779,883 orders) | `preprocessing/orders/orders.csv` |
| 13 | `03_engine/pulse_rx_engine.py` | The PULSE-Rx engine (uses `02_indication_map/indication_map.py`) | `engine/` |
| 14 | `04_context_ablation/run_ablation.py` | Builds the ablation copy of the engine, re-runs the full engine and checks it is byte-identical to step 13, then runs the 6 ablations (route, age, weight, CrCl, indication, loading) | `context_ablation/runs/` |
| 15 | `04_context_ablation/analyse_context_inputs.py` | Patient-context table and label transitions | `context_ablation/` |
| 16 | `05_physician_scoring/score_physician_review.py` | Scores the physician review (needs the private inputs) | `physician_review/` |
| 17 | `05_physician_scoring/write_physician_summary.py` | Summary of step 16 | `physician_review/` |
| 18 | `06_tables_figures/make_tables_figures.py` | The paper's numbers, tables and figure data | `tables_figures/` |

Most steps refuse to overwrite their own earlier output, so start from an empty `OUTPUT_DIR`. The longest steps are the extraction (a few minutes), the engine (about 16 minutes) and the ablation (7 engine runs).

**Step 05 needs private inputs.** These are not distributed because the review cards were built from MIMIC-IV patient records:
- the returned review workbook (`PHYSICIAN_WORKBOOK`),
- the blinded card-to-order answer keys (`PHYSICIAN_KEY_BUILD`, `PHYSICIAN_KEY_FINAL`),
- the results of the engine version used when the cards were built (`PHYSICIAN_BUILD_ENGINE_RESULTS`).

They are derived from MIMIC-IV and cannot be redistributed under the PhysioNet data use agreement. Without them, step 05 prints "skipped" and the other steps still run.

## Which script produces which result

| Paper item | Script | File (inside `OUTPUT_DIR`) |
|---|---|---|
| Cohort size and flow (orders, patients, admissions) | `01_preprocessing/*` | `preprocessing/*/…funnel.csv`, `preprocessing/orders/funnel.csv` |
| Label distribution (PASS 63.3%, INFO 14.3%, WARN 10.0%, CRITICAL 0.1%, NOT CHECKED 12.3%) and other numbers in Results: indication, kidney, NOT CHECKED and INFO reasons, input availability, weight age | `06_tables_figures/make_tables_figures.py` | `tables_figures/PAPER_NUMBERS.txt`, `tables_figures/label_distribution.csv` |
| Patient-context table (how each input affects the labels) | `04_context_ablation/analyse_context_inputs.py` | `context_ablation/context_inputs_table.csv`, `transitions_<input>.csv`, `CONTEXT_INPUTS_SUMMARY.md` (also copied to `tables_figures/`) |
| Physician review: dose and indication results (Figure 4 cross-tabulation of 112 dose orders; Table 4 metrics) | `05_physician_scoring/score_physician_review.py` | `physician_review/crosstab_dose_112.csv` (Figure 4), `physician_review/metrics.csv` (rows `… | final key`), `tables_figures/physician_confusion_matrices.csv` |
| Per-order trace of the engine steps (used for worked examples) | `03_engine/pulse_rx_engine.py` | `engine/STEP1…STEP8_*.csv`, `engine/ENGINE_STEPS_ALL.xlsx` |

The seeded-error test, the maximum-dose baseline, the potassium signal and the prescriber-response analysis are not part of this release.

## Known limitations of the indication map

These are kept as they are so that the release reproduces the paper exactly. They are listed here for transparency.

- **ICD version is read from the code itself.** A code that starts with a digit is treated as ICD-9 and one that starts with a letter as ICD-10. ICD-9 external-cause codes that start with "E" (for example E876x) are therefore read as ICD-10 and can add the hypokalemia or edema group.
- **"AF" is not matched.** The atrial fibrillation pattern matches "atrial fib", "atrial flutter" and "afib", but not the abbreviation "AF" (for example "nonvalvular AF").
- **History codes are not counted.** Personal-history codes (Z86, Z87, V12, V13, V15), such as a past stroke, never add a group.
- **Some codes are not mapped**, for example hypertension in pregnancy (ICD-9 642, ICD-10 O10–O16).
- The word patterns and code lists were defined by the authors and have not been reviewed by a physician.

## Notes on reproducibility

- **Two steps were rebuilt.** The original scripts for step 6 (`collapse_same_start_rows.py`) and step 7 (`extract_kidney_labs.py`) were not kept. Both were rebuilt from their outputs, and both rebuilds reproduce the original output files byte for byte (checked by MD5).
- **One knowledge base everywhere.** Some preprocessing steps originally read earlier versions of the STABLE workbook: the outlier limit in step 8, the combination list in step 10, and the band edges in step 12. With STABLE-RE the results are identical: step 12's output is byte-identical, and step 8's outlier limits differ only for hydrochlorothiazide, where no order comes near either limit.
- **Removed call.** `build_orders.py` originally also ran an older band merge whose result was not used. The final cohort is merged in step 12, so that call was removed.
- **Weight rule.** A measurement is checked against the patient's own weights when there are **≥ 2 other** distinct weights within 365 days. It is rejected if it lies outside 0.67–1.5 × their median. Otherwise it is kept only if it is within 30–250 kg. Values < 20 kg or > 650 kg are never used.
- **CrCl** is Cockcroft–Gault with actual body weight and × 0.85 for women.
- `indication_map_preprocessing.py` only fills the informational `diagnosis_groups` column of the order file. The engine recomputes the disease groups from the diagnosis line with `indication_map.py`.

## Verification of this release

Verified on 6 Dec 2026: the whole release was run end to end (`sh run_all.sh`) from the raw MIMIC-IV v3.1 files, in a new virtual environment with Python 3.14.6 and `requirements.txt`. It took 2 h 16 min. Every output was then compared by MD5 with the outputs behind the paper:

| Stage | Result |
|---|---|
| Steps 1–12 (extraction to final cohort), 31 files | all byte-identical. One exception: the first label of `orders_unmerged/FINAL_funnel.csv` now names the renamed input file, and its numbers are identical |
| Final cohort `orders.csv` | byte-identical: 1,779,883 orders, 168,974 patients, 398,035 admissions |
| Engine (ORDER, DRUG_COURSE and STAY results, STEP1–STEP8 traces, 14 CSV files) | byte-identical. After the run, one column header in `MINUTE_ROWS_FOR_PHYSICIAN.csv` was reworded ("to be confirmed by a physician"). A rerun of the engine gave 13 of 14 files byte-identical; that file differs only in the header, and its data rows are identical |
| Label distribution | PASS 63.3%, INFO 14.3%, WARN 10.0%, CRITICAL 0.1%, NOT CHECKED 12.3%, as published |
| Ablation: full copy + 6 ablations (21 result files + per-order extras) | byte-identical |
| Patient-context table and the 6 transition tables | byte-identical |
| Physician scoring (metrics, scored sheets, disagreements, notes) | byte-identical (run with the private inputs). The text of `crcl_sex_check.txt` differs only in the script names it quotes. `crosstab_dose_112.csv` (Figure 4, added after the run) is byte-identical to the separately made cross-tab |

Outputs of one full run take about 25 GB.

## File names: original → release

| Original | Release |
|---|---|
| `mimic_extract_full_v2.py` | `01_preprocessing/extract_mimic.py` |
| `poe_extract_v1.py` | `01_preprocessing/link_poe.py` |
| `merge_together_v2.py` | `01_preprocessing/merge_order_lines.py` |
| `clean_rows_v2.py` | `01_preprocessing/clean_rows.py` |
| `collapse_identical_v1.py` | `01_preprocessing/collapse_identical_rows.py` |
| (script not kept; rebuilt) | `01_preprocessing/collapse_same_start_rows.py` |
| (script not kept; rebuilt) | `01_preprocessing/extract_kidney_labs.py` |
| `final_preprocessing_v2.py` | `01_preprocessing/build_orders.py` |
| `add_kidney_features_v1.py` | `01_preprocessing/kidney_features.py` |
| `exclude_combinations_v1.py` | `01_preprocessing/exclude_combinations.py` |
| `fix_weight_v2.py` | `01_preprocessing/patient_weight.py` |
| `merge_by_band_v3.py` | `01_preprocessing/merge_identical_orders.py` |
| `indication_map_v4.py` | `02_indication_map/indication_map.py` |
| `indication_map_v2.py` | `02_indication_map/indication_map_preprocessing.py` |
| `engine_steps_v22.py` | `03_engine/pulse_rx_engine.py` |
| `make_engine_ablate_v1.py` | `04_context_ablation/build_ablation_engine.py` |
| `engine_steps_v22_ablate.py` (generated) | `OUTPUT_DIR/context_ablation/pulse_rx_engine_ablate.py` (generated at run time) |
| `run_ablations_v1.sh` | `04_context_ablation/run_ablation.py` (also runs the full-engine copy) |
| `verify_full_v1.py` | `04_context_ablation/verify_full_run.py` |
| `analyse_context_inputs_v1.py` | `04_context_ablation/analyse_context_inputs.py` |
| `score_physician_v1.py` | `05_physician_scoring/score_physician_review.py` |
| `make_summary_v1.py` | `05_physician_scoring/write_physician_summary.py` |
| `final_numbers_v20.py` | `06_tables_figures/make_tables_figures.py` (seeded-error, baseline and potassium sections removed) |
| `STABLE_RE_PLUS_v6.xlsx` | `knowledge_base/STABLE_RE.xlsx` (internal sheets removed; every column the code reads is unchanged) |
| (new) | `pulse_config.py`, `config.yaml`, `run_all.sh`, `requirements.txt`, `LICENSE` |

Intermediate output files were renamed the same way:

| Original | Release |
|---|---|
| `stage_before_band_merge.csv` | `orders_unmerged.csv` |
| `final_preprocessing_v13.csv` (kidney / combinations / weight stages) | `orders_kidney.csv` / `orders_no_combinations.csv` / `orders_weight.csv` |
| `final_preprocessing_v17.csv` | `orders.csv` |
| `labs_potassium_creatinine_all.csv` | `labs_creatinine_potassium.csv` |
| `weight_dates_v17.csv` | `weight_dates.csv` (now written by `patient_weight.py`) |

Column names and file contents are unchanged.

## License

MIT (see `LICENSE`). MIMIC-IV data are not covered by this license; their use is governed by the PhysioNet credentialed data use agreement.
