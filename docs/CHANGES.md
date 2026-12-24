# AutoHeal: Change Notes

## 2026-12-23: AI chooses the charts for any dataset

Guide: [AI_Dashboard_Guide.md](guides/AI_Dashboard_Guide.md)

- New `ai_dashboard.py`: any CSV file in, Power BI dashboard out. A local AI (Ollama, model `qwen3.5:4b`) suggests the questions and charts, our code checks them, Power BI calculates
- Works without the AI too: simple rules then choose the charts
- The pipeline makes one for the clean orders once there are 14 days, and renews its data on every run
- `pipeline/dashboard.py` can now write any design. The AutoHeal dashboard it writes is unchanged
- Checked in Power BI Desktop with 4 datasets (clean orders, weather, insurance, Titanic): the first page of each loads, and the numbers compared with pandas are the same
- Temporary files (tests, evaluation, Spark) now stay in `data/temp` inside the project instead of the C drive
- If the AI dashboard fails, the pipeline run still succeeds
- Tests: 76 pass (9 new)

## 2026-12-23: Power BI dashboard built by code

- `pipeline/dashboard_design.py` lists the pages, charts and formulas; `pipeline/dashboard.py` writes them as a Power BI project (`dashboard/powerbi/AutoHeal.pbip`)
- The pipeline builds the dashboard on its first run and never overwrites it, so changes made by hand are kept. `reports/build_dashboard.py` rebuilds it from the design
- 6 pages: Overview, Repairs, Monitoring, AutoHeal vs normal cleaning, Evaluation, Sales. A page whose data does not exist yet is left out
- Checked in Power BI Desktop with real pipeline data: every page loads
- Tests: 67 pass (5 new)

## 2026-12-23: Festival calendar and country check

- `calendar` in the settings file: the bad-day detector compares festivals with festivals and sales with sales. Lost-order days noticed in a varied shop: 14% → 66%; false alarms: 9.3% → 3.6%
- New engine step `check_countries`: a country that does not fit the currency goes to a person. Off for the real UK shop (`config/uci_small.yaml`)
- A detector saved by an older version is ignored, and the pipeline trains a new one by itself
- `experiments/evaluate.py` split into small functions; the result tables moved to `pipeline/results.py`
- Tests: 62 pass (4 new). Real-data results unchanged

## 2026-12-23: Full evaluation with 20 random seeds

Full results: [Evaluation_Report.md](results/Evaluation_Report.md)

- New `experiments/evaluate.py` and `pipeline/metrics.py`: precision, recall, F1, diagnosis accuracy, success rate, false repair rate and MTTR, with 95% intervals
- The fault injector can now write an answer key of what it broke. The damage itself is unchanged
- New "subtle" scenario (errors that look normal) and optional festival, sale and slow days. Both are used only by `experiments/evaluate.py`
- Each damaged day now starts from a healthy warehouse, so one test cannot affect the next
- The Power BI step also copies the evaluation tables
- Tests: 58 pass (10 new)

## 2026-11-15: Whole project connected as one pipeline

| Was a manual step | Now |
|---|---|
| Start each run by hand with a date | `run_pipeline.py --new` runs every day that has a file and no run yet; `--watch` keeps checking for new files and runs them by itself |
| Train the bad-day detector with `prepare_data/build_baseline.py` | New pipeline step `update_anomaly_model` (`pipeline/healing/retrain.py`) retrains it every 7 days from the days already run, leaving out days flagged as bad |
| After approving a repair in `review.py`, re-run the day by hand | `review.py` re-runs the affected days straight away, so the decision reaches the warehouse and Power BI |
| Export Power BI tables by hand | Pipeline step `update_powerbi` (below) |

Bug found while testing the review loop on real data:
- A quantity cap AutoHeal proposed (3000 → 498) was above the limit its own double-check uses, so even after a person approved it the order was undone and set aside. Fixed in two ways: the cap never goes above the double-check limit, and a value a person approved is never undone by the automatic check.

Tests: 48 pass (3 new: detector trains itself, `--new` finds only un-run files, an approved cap is kept).

## 2026-11-15: Power BI connected to the pipeline

- New last pipeline step `update_powerbi` (`pipeline/powerbi.py`): after every successful run it rewrites the CSV tables Power BI reads. Power BI only needs **Refresh**.
- Can be switched off with `powerbi: auto_export: false` in the settings. `experiments/run_experiment.py` switches it off and exports once at the end, so the 186-day demo stays fast.
- `reports/export_powerbi.py` still works for a manual re-export.
- New test: a run writes the Power BI files and shows itself as finished. 45 tests pass.
- Checked on 14 real days: the step ran after all 12 good days (0.4–0.6 s each); the 2 Saturdays with no file stopped before it. Total 36 s (was 29 s without the step).

## 2026-11-15: Finished and fully tested

Full results: [Final_Test_Report.md](results/Final_Test_Report.md)

- Rewrote the remaining older files in plain style (no type hints, no one-line tricks); same results
- New `--config` option on `run_pipeline.py` and `reports/export_powerbi.py`
- New `prepare_data/prepare_real_data.py` and `config/uci_small.yaml`: run the full pipeline on real data
- Connection check passed: 14 real days through every step in 29 seconds; every order accounted for
- 44 tests pass; fake-data demo and full-year real test give the same results as before

## 2026-11-12: Tested on real data, faster and more accurate

Full details: [Improvements_and_Real_Data_Results.md](results/Improvements_and_Real_Data_Results.md)

- Tested on the UCI Online Retail dataset: 513,530 real orders over 305 days
- One full year now cleans in 59 seconds, about 49× faster than before (about 48 minutes)
- Fixed 4 problems found by real data: crash on triple copies, negative numbers "fixed", normal wholesale sizes called too big, re-check stricter than the first check
- On real data, AutoHeal wrote 49 wrong values; normal cleaning wrote 4,845
- All 44 tests pass; fake-data demo results unchanged

## 2026-11-09: Better bad-day detection

### What changed
| Change | File | Why |
|---|---|---|
| Train on 180 days instead of 30 | `experiments/run_experiment.py` | 30 days is too little history to learn what normal looks like |
| Compare order counts with the same kind of day (weekday or weekend) | `pipeline/healing/detection.py` | Busy weekends were hiding lost orders |
| With 100+ days of history, flag a batch below the lowest 1% of normal days | `pipeline/healing/detection.py` | The old cut-off got harder to reach as history grew |
| Pass the batch date to the detector | `pipeline/healing/engine.py`, `prepare_data/build_baseline.py` | It needs the date to know the day type |
| Fix a crash when copying a row with a damaged date | `pipeline/faults.py` | Found while testing many days |
| Update results | `README.md`, `docs/phases/Phase2_AI_Diagnosis_Self_Healing.md` | Keep the documents accurate |

### Before and after
The Isolation Forest working alone, tested on 200 new normal days and 50 bad days of each type:

| Problem | Before (30 days) | After (180 days) |
|---|---|---|
| Mixed data problems | 100% | 100% |
| Crazy prices and quantities | 54% | 98% |
| Lost orders | 38% | 90% |
| Real price rises | 14% | 28% |
| False alarms on normal days | 0.5% | 0% |

With the backup z-score check, the system catches 100% of mixed problems, outliers and lost orders, and 98% of price rises.

### Other findings
- Adding days without the other two changes made the Isolation Forest worse.
- 365 days added false alarms (1.5%), so 180 days is the chosen setting.
- AutoHeal still wrote 0 wrong values in the 6-day demo. Rule-based cleaning wrote 39-113 on the days it could process.

### Test results
44 tests passed, and the optional Spark test passed. The full 180-day experiment ran with Spark.

### Still weak
- The Isolation Forest alone catches only 28% of price rises. The z-score and drift checks cover these.
- The data is synthetic, so results on real data may differ.
