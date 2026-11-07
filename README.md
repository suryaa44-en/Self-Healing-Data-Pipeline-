# AutoHeal: AI-Based Self-Healing Big Data Pipeline

Final year project, CSE (Big Data Analytics), SRM Institute of Science and Technology, Tiruchirappalli.
Team: Surya V, Tilak R, Pragatheesh S. Guide: Dr Satheesh Kumar B.

A data pipeline that detects data-quality problems, diagnoses their causes, repairs them with a confidence score, sends uncertain repairs to a human, verifies every repair, and keeps a full record for evaluation and learning.

```
Monitor → Detect → Diagnose → Repair (if confident) → Verify → Learn
                                  └─ otherwise → human review
```

## Phases (as in the review presentation)
| Phase | Scope | Status |
|---|---|---|
| 1. Foundation and Data Quality | Planning, ETL from files/DB/API, metadata, fault injection, basic detection and repair | Done: [Phase 0 plan](docs/Phase0_Project_Plan.md), [Phase 1 report](docs/Phase1_Base_Pipeline.md) |
| 2. AI Diagnosis and Self-Healing | Anomaly and drift detection, diagnosis, recovery engine, confidence scoring, verification, rollback, quarantine, review, repair history | Done: [Phase 2 report](docs/Phase2_AI_Diagnosis_Self_Healing.md) |
| 3. Dashboard, Testing and Evaluation | Power BI dashboard, integration, larger evaluation against baseline, report and demo | Next: [Power BI guide](docs/PowerBI_Dashboard_Guide.md) |

## Headline result (Phase 2 experiment, 6 fault scenarios)
AutoHeal wrote **0 incorrect values** in every scenario; the conventional rule-based cleaner wrote 39–113 per day and failed outright when source columns were renamed. AutoHeal held about 3% of rows for human review when it could not be confident. No false alarms on 30 normal days.

## Tech stack
Python · pandas · NumPy · **PySpark** (history profiling) · SQLite · scikit-learn (Isolation Forest, Random Forest) · SciPy (KS, chi-square) · **Power BI** (dashboard) · pytest · Git/GitHub

## Quick start
```bash
python -m venv .venv
.venv\Scripts\activate            # Linux/Mac: source .venv/bin/activate
pip install -r requirements.txt   # PySpark needs Java 17+

python run_experiment.py          # full Phase 2 demo: history, Spark profiling, 6 scenarios, comparison
python review.py list             # repairs waiting for a human
python export_powerbi.py          # CSV tables for Power BI -> data/powerbi/
python -m pytest -q               # 44 tests
```

Other commands:
```bash
python generate_data.py --start 2026-09-01 --days 30
python run_pipeline.py --start 2026-09-01 --end 2026-09-30
python build_baseline.py --start 2026-09-01 --end 2026-09-30 --engine spark
python review1_report.py --date 2026-09-15   # Review 1 prototype (static dashboard in dashboard/)
```

## Outputs
- `data/warehouse/warehouse.db`: `fact_orders`, `daily_sales_summary`, `quarantine_orders`
- `data/metadata/metadata.db`: runs, schema snapshots, profiles, batch features, incidents, repair log, review queue, learned schema aliases, quality scores, drift checks
- `data/powerbi/*.csv`: dashboard tables
- `references/README.md`: base paper and literature
