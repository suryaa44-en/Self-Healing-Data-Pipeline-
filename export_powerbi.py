"""Export AutoHeal results as CSV tables for the Power BI dashboard.

    python export_powerbi.py

Writes to data/powerbi/. For tables with one row set per run, only the latest
run of each batch is exported, so re-runs do not double-count.
See docs/PowerBI_Dashboard_Guide.md for building the report.
"""
from pathlib import Path

import pandas as pd

from pipeline.config import load_config
from pipeline.db import connect

LATEST_RUNS = ("SELECT run_id FROM pipeline_runs WHERE rowid IN "
               "(SELECT MAX(rowid) FROM pipeline_runs GROUP BY batch_date)")

METADATA_TABLES = {
    "pipeline_runs": "SELECT run_id, batch_date, status, started_at, finished_at, ROUND(duration_s, 3) AS duration_s, "
                     "error FROM pipeline_runs ORDER BY rowid",
    "quality_scores": f"SELECT * FROM quality_scores WHERE run_id IN ({LATEST_RUNS}) ORDER BY batch_date",
    "incidents": f"SELECT * FROM incidents WHERE run_id IN ({LATEST_RUNS}) ORDER BY batch_date",
    "repair_log": f"SELECT * FROM repair_log WHERE run_id IN ({LATEST_RUNS}) ORDER BY batch_date, row_no",
    "drift_checks": f"SELECT * FROM drift_checks WHERE run_id IN ({LATEST_RUNS}) ORDER BY batch_date",
    "batch_monitoring": f"SELECT * FROM batch_features WHERE source = 'history' OR run_id IN ({LATEST_RUNS}) "
                        "ORDER BY batch_date, source",
    "review_queue": "SELECT * FROM review_queue ORDER BY id",
}
WAREHOUSE_TABLES = ["fact_orders", "daily_sales_summary", "quarantine_orders"]


def export(config: dict) -> list[Path]:
    out = config["paths"]["powerbi_dir"]
    out.mkdir(parents=True, exist_ok=True)
    written = []
    with connect(config["paths"]["metadata_db"]) as conn:
        for name, sql in METADATA_TABLES.items():
            try:
                df = pd.read_sql_query(sql, conn)
            except pd.errors.DatabaseError:
                continue
            df.to_csv(out / f"{name}.csv", index=False)
            written.append(out / f"{name}.csv")
    if config["paths"]["warehouse_db"].exists():
        with connect(config["paths"]["warehouse_db"]) as conn:
            for name in WAREHOUSE_TABLES:
                try:
                    pd.read_sql_query(f"SELECT * FROM {name}", conn).to_csv(out / f"{name}.csv", index=False)
                    written.append(out / f"{name}.csv")
                except pd.errors.DatabaseError:
                    continue
    return written


def main():
    config = load_config()
    files = export(config)
    print(f"Wrote {len(files)} tables to {config['paths']['powerbi_dir']}:")
    for f in files:
        print(f"  {f.name:<26} {sum(1 for _ in open(f, encoding='utf-8')) - 1:>7} rows")


if __name__ == "__main__":
    main()
