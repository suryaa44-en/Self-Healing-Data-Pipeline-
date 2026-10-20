# AI-Based Self-Healing Data Pipeline

Final year project. A batch ETL pipeline wrapped in an AI control loop that monitors, detects, diagnoses and automatically repairs its own failures.

## Status
| Phase | Description | Status |
|---|---|---|
| 0 | Planning, literature survey, requirements, design | Done: [docs/Phase0_Project_Plan.md](docs/Phase0_Project_Plan.md) |
| 1 | Base ETL pipeline + orchestration + metadata | Done: [docs/Phase1_Base_Pipeline.md](docs/Phase1_Base_Pipeline.md) |
| 2 | Fault injection | Planned |
| 3 | Monitoring & anomaly detection | Planned |
| 4 | AI diagnosis | Planned |
| 5 | Self-healing remediation engine | Planned |
| 6 | Learning & feedback | Planned |
| 7 | Dashboard & alerts | Planned |
| 8 | Testing & evaluation | Planned |
| 9 | Deployment, report, presentation | Planned |

## Quick start
```bash
python -m venv .venv
.venv\Scripts\activate            # Linux/Mac: source .venv/bin/activate
pip install -r requirements.txt

python generate_data.py --start 2026-09-01 --days 30
python run_pipeline.py --start 2026-09-01 --end 2026-09-30
python review1_report.py --date 2026-09-15   # Review 1 demo: inject issues, detect, auto-repair
python -m pytest -q
```

Dashboard: open `dashboard/autoheal_dashboard.html` in a browser (Review 1 results).

Outputs:
- `data/warehouse/warehouse.db`: `fact_orders`, `daily_sales_summary`, `quarantine_orders`
- `data/metadata/metadata.db`: `pipeline_runs`, `task_runs`, `schema_snapshots`, `data_profiles`
- `logs/pipeline.log`
