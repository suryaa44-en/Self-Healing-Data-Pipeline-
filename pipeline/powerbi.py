"""Last pipeline step: update the CSV tables that the Power BI dashboard reads.

Power BI points at the powerbi folder once. After every pipeline run these files are
rewritten, so pressing Refresh in Power BI shows the new day straight away.

For tables that get new rows on every run, only the latest run of each day is
exported, so re-running a day does not count it twice.
"""
import shutil

import pandas as pd

from pipeline.ai_dashboard import update_sales_ai_dashboard
from pipeline.dashboard import build_dashboard
from pipeline.db import connect

# the newest run of each day
LATEST_RUNS = ("SELECT run_id FROM pipeline_runs WHERE rowid IN "
               "(SELECT MAX(rowid) FROM pipeline_runs GROUP BY batch_date)")

# table name -> query on the metadata database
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

# tables copied as they are from the warehouse
WAREHOUSE_TABLES = ["fact_orders", "daily_sales_summary", "quarantine_orders"]


def export_tables(config, current_run_id=None):
    """Write one CSV file per table and return the list of files written.

    current_run_id: when called from inside a run, that run is still marked 'running'
    in the database. This step only runs after every other step succeeded, so it is
    written as 'success' in the CSV.
    """
    out = config["paths"]["powerbi_dir"]
    out.mkdir(parents=True, exist_ok=True)
    written = []

    with connect(config["paths"]["metadata_db"]) as conn:
        for name, sql in METADATA_TABLES.items():
            try:
                df = pd.read_sql_query(sql, conn)
            except pd.errors.DatabaseError:   # table not created yet
                continue
            if name == "pipeline_runs" and current_run_id is not None:
                df.loc[df["run_id"] == current_run_id, "status"] = "success"
            df.to_csv(out / f"{name}.csv", index=False)
            written.append(out / f"{name}.csv")

    if config["paths"]["warehouse_db"].exists():
        with connect(config["paths"]["warehouse_db"]) as conn:
            for name in WAREHOUSE_TABLES:
                try:
                    df = pd.read_sql_query(f"SELECT * FROM {name}", conn)
                except pd.errors.DatabaseError:
                    continue
                df.to_csv(out / f"{name}.csv", index=False)
                written.append(out / f"{name}.csv")

    # results of the last experiments/evaluate.py run, so the dashboard always has them
    evaluation_dir = config["paths"].get("evaluation_dir")
    if evaluation_dir is not None and evaluation_dir.exists():
        for path in sorted(evaluation_dir.glob("evaluation_*.csv")):
            shutil.copy(path, out / path.name)
            written.append(out / path.name)
    return written


def build_dashboard_once(config):
    """Build the dashboard if there is none yet. An existing one is kept, so changes made by hand
    in Power BI are never lost."""
    folder = config["paths"].get("dashboard_dir")
    if folder is not None and not (folder / "AutoHeal.pbip").exists():
        build_dashboard(config)


def update_powerbi(ctx):
    """Pipeline step 8: refresh the Power BI tables (can be switched off in the settings)."""
    if not ctx.config.get("powerbi", {}).get("auto_export", True):
        ctx.record(skipped=True)
        return []
    files = export_tables(ctx.config, ctx.run_id)
    build_dashboard_once(ctx.config)
    update_sales_ai_dashboard(ctx.config)
    ctx.record(tables=len(files), folder=str(ctx.config["paths"]["powerbi_dir"]))
    return files
