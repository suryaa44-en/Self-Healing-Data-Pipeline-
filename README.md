# AutoHeal: AI-Based Self-Healing Big Data Pipeline

Final year project, CSE (Big Data Analytics), SRM Institute of Science and Technology, Tiruchirappalli.
Team: Surya V, Tilak R, Pragatheesh S. Guide: Dr Satheesh Kumar B.

Shops receive order data every day, and that data is often damaged: missing values, the same order twice, wrong prices, renamed columns. Normally a person has to find and fix this. **AutoHeal does it by itself**, asks a person only when it is unsure, and shows the result in Power BI.

**Contents:** [How it works](#how-it-works) · [Example](#a-small-example) · [Who decides what](#who-decides-what) · [Dashboards](#the-two-dashboards) · [Benchmarks](#benchmarks) · [Limits](#known-limits) · [Quick start](#quick-start) · [Files](#project-structure-what-each-file-does)

## How it works

```
 new orders file in data/raw/orders      (run_pipeline.py --watch notices it)
        │
 1. READ       orders file, product database, currency rates from a website
        │
 2. FIND       missing values, duplicates, bad formats, strange prices, renamed columns, strange days
        │
 3. EXPLAIN    work out why it happened
        │
 4. FIX        80% sure or more?  ── yes ──► fix it automatically
        │                         └─ no ───► a person approves or rejects it (review.py),
        │                                    then that day runs again by itself
 5. CHECK      check every repair again; undo it and set the order aside if it looks wrong
        │
 6. PREPARE    convert currencies, work out profit, daily totals
        │
 7. SAVE       SQL database (SQLite)
        │
        ├──► 8. DASHBOARDS   renew the Power BI data; press Refresh to see it
        └──► 9. LEARN        once a week, learn again what a normal day looks like
```

It is one connected pipeline: after the file arrives, every step runs by itself. Every run and every repair is recorded, so you can always see what was changed and why.

## A small example

| Problem in the file | What AutoHeal does |
|---|---|
| The same order arrives twice | 100% sure: removes the copy |
| An order has no payment method | Writes "unknown" instead of inventing one |
| Column `quantity` is suddenly called `qty` | Recognises it, and remembers the new name |
| A UK order is priced in rupees | Not sure which one is wrong: asks a person |

## Who decides what

| Decision | Made by |
|---|---|
| What counts as a mistake | Rules, plus an Isolation Forest model for strange days |
| What to fill in for a missing value | Rules, or a Random Forest model trained on the shop's own data |
| Unsure cases | A person |
| Charts on the AutoHeal dashboard | A fixed list, written by us |
| Charts on the AI dashboard | A local AI model (Ollama). Our code checks its choices |
| The numbers on every chart | Power BI. The AI never calculates |

## Any other data

AutoHeal also has a general mode for **any table** (CSV, Excel, JSON, Parquet), for example hospital, weather or taxi data. It learns what the columns are, fixes what it is sure about, asks about the rest, and makes an AI dashboard:

```bash
python heal_any.py patients.csv
```

On 5 datasets it had not been adjusted for, it repaired 62.7% of the damage by itself and 0.4% wrongly. [Guide and test results](docs/guides/Any_Data_Guide.md)

## The two dashboards

**1. AutoHeal dashboard:** what was found, what was fixed, and how good AutoHeal is. Six pages, built by the first pipeline run. [Guide](docs/guides/PowerBI_Dashboard_Guide.md)

**2. AI dashboard:** for **any** CSV file. A free AI model that runs on your own computer reads a summary of the columns and suggests questions and charts. Our code throws out suggestions that make no sense, then builds the dashboard. [Guide](docs/guides/AI_Dashboard_Guide.md)

```
any CSV ──► summary of the columns ──► Ollama suggests questions + charts ──► our code checks them ──► Power BI
```

Made from the clean orders of the pipeline:

![AI dashboard of the clean sales](docs/images/ai_dashboard_sales.png)

Made from a dataset it had never seen (medical insurance costs):

![AI dashboard of insurance data](docs/images/ai_dashboard_insurance.png)

## Phases (as in the review presentation)
| Phase | Scope | Status |
|---|---|---|
| 1. Foundation and Data Quality | Planning, ETL from files/DB/API, metadata, fault injection, basic detection and repair | Done: [Phase 0 plan](docs/phases/Phase0_Project_Plan.md), [Phase 1 report](docs/phases/Phase1_Base_Pipeline.md) |
| 2. AI Diagnosis and Self-Healing | Anomaly and drift detection, diagnosis, recovery engine, confidence scoring, verification, rollback, quarantine, review, repair history | Done: [Phase 2 report](docs/phases/Phase2_AI_Diagnosis_Self_Healing.md) |
| 3. Dashboard, Testing and Evaluation | Power BI dashboard, integration, larger evaluation against baseline, report and demo | In progress: evaluation done ([report](docs/results/Evaluation_Report.md)); both dashboards done ([AutoHeal](docs/guides/PowerBI_Dashboard_Guide.md), [AI](docs/guides/AI_Dashboard_Guide.md)); report and demo left |

## Benchmarks

AutoHeal against **normal cleaning** (a typical fixed script). The data was damaged on purpose, so the right answers are known.

**Accuracy**

| | AutoHeal | Normal cleaning |
|---|---|---|
| Shop orders: damage found | **99.96%** | – |
| Shop orders: repaired correctly without a person | **70.4%** | 12.4% |
| Shop orders: wrong values per damaged day | **0.03** | 78.7 |
| Real shop orders: correct values | **99.95%** | 98.24% |
| 5 other public datasets: repaired correctly without a person | **62.7%** | not measured |
| 5 other public datasets: wrong values left without a warning, per test | **3.1** | 606.1 |

What AutoHeal does not repair is mostly sent to a person, marked "unknown" or left empty, not guessed.

**Speed** (laptop, Intel i5-13450HX)

| | AutoHeal | Normal cleaning |
|---|---|---|
| One damaged day, about 500 orders | 0.9–1.3 s | under 0.02 s |
| One damaged day, about 10,000 orders | 5–8 s | under 0.1 s |
| Taxi table, 5,100 rows and 14 columns | 11 s | under 0.1 s |
| One year of real orders (513,530), as received | 57–103 s | not measured |

AutoHeal is slower mainly because it tests several ways to fill each gap. The times depend on how busy the computer is: under a heavier load, some cases took up to about 3 times as long.

All numbers, how they were measured and how to repeat them: **[Benchmarks](docs/results/Benchmarks.md)** · [evaluation report](docs/results/Evaluation_Report.md)

## Known limits
- It is much slower than a simple cleaning script. A day with 50,000 orders took about 43 seconds.
- It does not notice wrong prices or quantities that look normal.
- It needs at least 4 past festivals before it can judge a festival day.
- The daily pipeline is made for shop orders. Other tables are repaired with the general mode, which knows less about the subject and so leaves more to a person.
- The AI model is ready-made, not trained by us. Its questions make sense, but the wording is not always perfect.
- Power BI Desktop does not reload by itself: press **Refresh** after a run.

## Tech stack
Python · pandas · NumPy · **PySpark** (history profiling) · SQLite · scikit-learn (Isolation Forest, Random Forest) · SciPy (KS, chi-square) · **Power BI** (dashboard) · **Ollama** (local AI that chooses charts) · pytest · Git/GitHub

## Quick start
Needs Python 3.13. Also: Java 17+ for the Spark parts, Power BI Desktop (free, Windows) to see the dashboards, and [Ollama](https://ollama.com) with `ollama pull qwen3.5:4b` for the AI dashboard. Without Ollama, simple rules choose the charts.

```bash
python -m venv .venv
.venv\Scripts\activate            # Linux/Mac: source .venv/bin/activate
pip install -r requirements.txt   # PySpark needs Java 17+

python experiments/run_experiment.py          # full Phase 2 demo: history, Spark profiling, 6 scenarios, comparison
python experiments/evaluate.py                # full evaluation: 20 seeds, all metrics (5-7 minutes)
python experiments/benchmark_speed.py    # speed test (2-3 minutes)
python review.py list             # repairs waiting for a human
python reports/export_powerbi.py          # re-export Power BI tables by hand (the pipeline already does it every run)
python reports/build_dashboard.py --open  # rebuild the Power BI dashboard and open it
python ai_dashboard.py data.csv --open   # any CSV file: a local AI chooses the charts (docs/guides/AI_Dashboard_Guide.md)
python heal_any.py data.csv       # repair any table and make a dashboard (docs/guides/Any_Data_Guide.md)
python -m pytest -q               # 102 tests
```

Other commands:
```bash
python prepare_data/generate_data.py --start 2026-09-01 --days 30
python run_pipeline.py --start 2026-09-01 --end 2026-09-30
python run_pipeline.py --new         # run every day that has a file but has not been run yet
python run_pipeline.py --watch       # keep running: picks up each new file by itself (Ctrl+C to stop)
python prepare_data/build_baseline.py --start 2026-09-01 --end 2026-09-30 --engine spark
python reports/review1_report.py --date 2026-09-15   # Review 1 prototype (static dashboard in dashboard/)
python experiments/test_real_data.py --xlsx "Online Retail.xlsx"   # test on real data (UCI Online Retail, 513k orders)

# full pipeline on 2 weeks of real data
python prepare_data/prepare_real_data.py --start 2011-11-01 --days 14
python run_pipeline.py --config config/uci_small.yaml --start 2011-11-01 --end 2011-11-14
python reports/export_powerbi.py --config config/uci_small.yaml
```

## Project structure (what each file does)
```
final year project/
│
├── run_pipeline.py      ← run the pipeline for a day / date range
├── heal_any.py          ← repair ANY table file and make a dashboard
├── ai_dashboard.py      ← make a dashboard for ANY CSV file; a local AI (Ollama) chooses the charts
├── review.py            ← approve / reject repairs AutoHeal was unsure about (re-runs that day by itself)
│
├── prepare_data/            ← make the input data
│   ├── generate_data.py     ← create the fake shop data
│   ├── prepare_real_data.py ← make a small slice of real data for the full pipeline
│   └── build_baseline.py    ← study past days with PySpark and train the "weird day" detector in one go
│                              (optional: the pipeline also retrains it by itself every week)
├── experiments/             ← measure how good AutoHeal is
│   ├── run_experiment.py    ← full Phase 2 demo: AutoHeal vs normal cleaning
│   ├── evaluate.py          ← Phase 3: repeat the experiment with 20 seeds and work out all the metrics
│   ├── evaluate_anydata.py  ← test heal_any on datasets that are damaged on purpose
│   ├── test_real_data.py    ← test on a full year of real shop data
│   └── benchmark_speed.py   ← time AutoHeal and normal cleaning on the same data
├── reports/                 ← dashboards and exports, made by hand
│   ├── build_dashboard.py   ← build the Power BI dashboard again (the pipeline builds it the first time)
│   ├── export_powerbi.py    ← save results as CSV files for Power BI
│   └── review1_report.py    ← Review 1 demo (numbers for the Review 1 dashboard)
│
├── config/pipeline.yaml ← all settings (paths, confidence threshold 0.8, ...)
├── config/uci_small.yaml← settings for running on the small real dataset
│
├── pipeline/                    ← the main code
│   ├── ingestion.py             ← 1. READ data (CSV file, database, currency website)
│   ├── quality.py               ← rules: what correct data looks like, find problems
│   ├── transformation.py        ← 3. CLEAN and calculate (prices in USD/INR, profit)
│   ├── loading.py               ← 4. SAVE to the warehouse database
│   ├── powerbi.py               ← 5. UPDATE the Power BI tables and dashboards after every run
│   ├── dashboard_design.py      ← WHAT is on the dashboard: pages, charts, formulas
│   ├── dashboard.py             ← writes that design as Power BI project files
│   ├── ai_questions.py          ← asks the AI for questions and charts, and checks its answers
│   ├── ai_dashboard.py          ← reads any CSV file and turns the chosen charts into a dashboard
│   ├── ollama.py                ← talks to Ollama, the AI program on this computer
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
│   ├── anydata/                 ← AutoHeal for any table (used by heal_any.py)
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
├── docs/        ← phases/ (plan and phase reports), guides/ (how to use), results/ (test results), CHANGES.md
├── data/        ← everything the pipeline makes, also temporary files (not on GitHub)
├── dashboard/   ← Review 1 dashboard (.html), powerbi/ (AutoHeal dashboard), ai/ (AI dashboards)
└── references/  ← research papers list
```
The commands used most are in the main folder. Run every command from the main folder, for example `python experiments/evaluate.py`.

## Outputs
- `data/warehouse/warehouse.db`: `fact_orders`, `daily_sales_summary`, `quarantine_orders`
- `data/metadata/metadata.db`: runs, schema snapshots, profiles, batch features, incidents, repair log, review queue, learned schema aliases, quality scores, drift checks
- `data/powerbi/*.csv`: dashboard tables
- `dashboard/powerbi/AutoHeal.pbip`: the AutoHeal dashboard
- `dashboard/ai/<name>/Dashboard.pbip`: AI dashboards, with `choices.json` (what the AI chose, and what was thrown out)
- `data/evaluation/*.csv`: results of `evaluate.py`
- `references/README.md`: base paper and literature
