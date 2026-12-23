# AutoHeal: AI-Based Self-Healing Big Data Pipeline

Final year project, CSE (Big Data Analytics), SRM Institute of Science and Technology, Tiruchirappalli.
Team: Surya V, Tilak R, Pragatheesh S. Guide: Dr Satheesh Kumar B.

A data pipeline that detects data-quality problems, diagnoses their causes, repairs them with a confidence score, sends uncertain repairs to a human, verifies every repair, and keeps a full record for evaluation and learning.

```
Monitor → Detect → Diagnose → Repair (if confident) → Verify → Learn
                                  └─ otherwise → human review
```

The whole project is one connected pipeline. Nothing has to be started by hand:

```
new orders file arrives ──► run_pipeline.py --watch notices it
        │
        ▼
read sources → AutoHeal → clean → transform → save to warehouse ─┬─► update Power BI tables
                  │                                              └─► retrain the bad-day detector (weekly)
                  └─ unsure? → review queue → person approves in review.py → that day re-runs by itself
```
The first run also builds the Power BI dashboard (`dashboard/powerbi/AutoHeal.pbip`). Power BI reads the `data/powerbi/` folder, so after each run it only needs **Refresh**.

## Phases (as in the review presentation)
| Phase | Scope | Status |
|---|---|---|
| 1. Foundation and Data Quality | Planning, ETL from files/DB/API, metadata, fault injection, basic detection and repair | Done: [Phase 0 plan](docs/Phase0_Project_Plan.md), [Phase 1 report](docs/Phase1_Base_Pipeline.md) |
| 2. AI Diagnosis and Self-Healing | Anomaly and drift detection, diagnosis, recovery engine, confidence scoring, verification, rollback, quarantine, review, repair history | Done: [Phase 2 report](docs/Phase2_AI_Diagnosis_Self_Healing.md) |
| 3. Dashboard, Testing and Evaluation | Power BI dashboard, integration, larger evaluation against baseline, report and demo | In progress: evaluation done ([report](docs/Evaluation_Report.md)); dashboard built automatically ([Power BI guide](docs/PowerBI_Dashboard_Guide.md)); report and demo left |

## Headline result (20 random seeds, 6 fault scenarios)
AutoHeal found **99.96%** of the injected faults, fixed **70%** of them with no person, and only **0.08%** of its automatic repairs were wrong. It wrote 0.03 wrong values per damaged day; the conventional rule-based cleaner wrote 79, and failed outright when source columns were renamed. AutoHeal held 1.6% of rows for human review.

Known limits: it does not notice wrong prices or quantities that look normal, and it needs at least 4 past festivals before it can judge a festival day. Details: [evaluation report](docs/Evaluation_Report.md).

## Tech stack
Python · pandas · NumPy · **PySpark** (history profiling) · SQLite · scikit-learn (Isolation Forest, Random Forest) · SciPy (KS, chi-square) · **Power BI** (dashboard) · pytest · Git/GitHub

## Quick start
```bash
python -m venv .venv
.venv\Scripts\activate            # Linux/Mac: source .venv/bin/activate
pip install -r requirements.txt   # PySpark needs Java 17+

python run_experiment.py          # full Phase 2 demo: history, Spark profiling, 6 scenarios, comparison
python evaluate.py                # full evaluation: 20 seeds, all metrics (5-7 minutes)
python review.py list             # repairs waiting for a human
python export_powerbi.py          # re-export Power BI tables by hand (the pipeline already does it every run)
python build_dashboard.py --open  # rebuild the Power BI dashboard and open it
python -m pytest -q               # 67 tests
```

Other commands:
```bash
python generate_data.py --start 2026-09-01 --days 30
python run_pipeline.py --start 2026-09-01 --end 2026-09-30
python run_pipeline.py --new         # run every day that has a file but has not been run yet
python run_pipeline.py --watch       # keep running: picks up each new file by itself (Ctrl+C to stop)
python build_baseline.py --start 2026-09-01 --end 2026-09-30 --engine spark
python review1_report.py --date 2026-09-15   # Review 1 prototype (static dashboard in dashboard/)
python test_real_data.py --xlsx "Online Retail.xlsx"   # test on real data (UCI Online Retail, 513k orders)

# full pipeline on 2 weeks of real data
python prepare_real_data.py --start 2011-11-01 --days 14
python run_pipeline.py --config config/uci_small.yaml --start 2011-11-01 --end 2011-11-14
python export_powerbi.py --config config/uci_small.yaml
```

## Project structure (what each file does)
```
final year project/
│
├── run_pipeline.py      ← run the pipeline for a day / date range
├── run_experiment.py    ← full Phase 2 demo: AutoHeal vs normal cleaning
├── evaluate.py          ← Phase 3: repeat the experiment with 20 seeds and work out all the metrics
├── review.py            ← approve / reject repairs AutoHeal was unsure about (re-runs that day by itself)
├── build_baseline.py    ← study past days with PySpark and train the "weird day" detector in one go
│                          (optional: the pipeline also retrains it by itself every week)
├── export_powerbi.py    ← save results as CSV files for Power BI
├── build_dashboard.py   ← build the Power BI dashboard again (the pipeline builds it the first time)
├── generate_data.py     ← create the fake shop data
├── review1_report.py    ← Review 1 demo (numbers for the Review 1 dashboard)
├── test_real_data.py    ← test on a full year of real shop data
├── prepare_real_data.py ← make a small slice of real data for the full pipeline
│
├── config/pipeline.yaml ← all settings (paths, confidence threshold 0.8, ...)
├── config/uci_small.yaml← settings for running on the small real dataset
│
├── pipeline/                    ← the main code
│   ├── ingestion.py             ← 1. READ data (CSV file, database, currency website)
│   ├── quality.py               ← rules: what correct data looks like, find problems
│   ├── transformation.py        ← 3. CLEAN and calculate (prices in USD/INR, profit)
│   ├── loading.py               ← 4. SAVE to the warehouse database
│   ├── powerbi.py               ← 5. last step: update the Power BI tables after every run
│   ├── dashboard_design.py      ← WHAT is on the dashboard: pages, charts, formulas
│   ├── dashboard.py             ← writes that design as Power BI project files
│   ├── dag.py                   ← the order the steps run in
│   ├── orchestrator.py          ← runs the steps, retries on failure
│   ├── metadata.py              ← records every run (the "black box recorder")
│   ├── datagen.py / faults.py   ← make fake data / break it on purpose for testing
│   ├── baseline.py              ← "normal cleaning" we compare against
│   ├── evaluation.py            ← counts right / wrong values against the true data
│   ├── metrics.py               ← precision, recall, success rate ... from the answer key of injected faults
│   ├── results.py               ← turns the evaluation numbers into the result tables
│   ├── config.py, db.py, exceptions.py, logging_utils.py  ← small helpers
│   │
│   └── healing/                 ← 2. AUTOHEAL: the self-healing part (Phase 2)
│       ├── engine.py            ← the main loop: find → explain → fix → double-check
│       ├── detection.py         ← finds near-duplicates, renamed columns, weird days, data changes
│       ├── diagnosis.py         ← explains WHY each problem happened
│       ├── imputation.py        ← guesses missing values + how sure it is (Random Forest etc.)
│       ├── recovery.py          ← fixes renamed columns and badly written dates/values
│       ├── store.py             ← saves repairs, review queue, learned column names
│       ├── retrain.py           ← pipeline step: retrains the "weird day" detector by itself
│       ├── features.py          ← 8 numbers that describe one day's data
│       └── spark_features.py    ← the same 8 numbers with PySpark (big data)
│
├── tests/       ← automatic checks (run: python -m pytest -q)
├── docs/        ← reports for each phase + Power BI guide
├── dashboard/   ← Review 1 dashboard (.html) and powerbi/ (the Power BI dashboard, made by the pipeline)
└── references/  ← research papers list
```
The run scripts stay in the main folder on purpose: that is how Python finds the `pipeline` folder without extra setup.

## Outputs
- `data/warehouse/warehouse.db`: `fact_orders`, `daily_sales_summary`, `quarantine_orders`
- `data/metadata/metadata.db`: runs, schema snapshots, profiles, batch features, incidents, repair log, review queue, learned schema aliases, quality scores, drift checks
- `data/powerbi/*.csv`: dashboard tables
- `data/evaluation/*.csv`: results of `evaluate.py`
- `references/README.md`: base paper and literature
