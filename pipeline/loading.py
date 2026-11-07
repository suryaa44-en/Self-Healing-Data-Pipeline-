"""Load task: write fact, summary and quarantine tables to the warehouse.

Loads are idempotent: each table is partitioned by batch_date and a rerun
replaces that day's partition instead of appending duplicates.
"""
import pandas as pd

from pipeline.db import connect
from pipeline.transformation import ORDER_COLUMNS

QUARANTINE_COLUMNS = ["batch_date", "rejected_stage", "reject_reason"] + ORDER_COLUMNS


def replace_partition(conn, table: str, df: pd.DataFrame, batch_date: str) -> None:
    exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
    if exists:
        conn.execute(f'DELETE FROM "{table}" WHERE batch_date = ?', (batch_date,))
    df.to_sql(table, conn, if_exists="append", index=False)


def build_quarantine(frames: list[pd.DataFrame], batch_date: str) -> pd.DataFrame:
    frames = [f for f in frames if not f.empty]
    if not frames:
        return pd.DataFrame(columns=QUARANTINE_COLUMNS, dtype="string")
    rejected = pd.concat(frames, ignore_index=True).assign(batch_date=batch_date)
    # Store as text: rejected rows may hold values that do not fit the clean types.
    return rejected.reindex(columns=QUARANTINE_COLUMNS).astype("string")


def load_warehouse(ctx) -> dict:
    orders = ctx.results["transform_orders"]["orders"]
    summary = ctx.results["build_daily_summary"]
    quarantine = build_quarantine([ctx.results["heal_orders"]["quarantined"],
                                   ctx.results["clean_orders"]["rejected"],
                                   ctx.results["transform_orders"]["rejected"]], ctx.batch_date)
    ctx.metadata.save_snapshot(ctx.run_id, ctx.batch_date, "fact_orders", orders)

    db_path = ctx.config["paths"]["warehouse_db"]
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tables = {"fact_orders": orders, "daily_sales_summary": summary, "quarantine_orders": quarantine}
    with connect(db_path) as conn:
        for table, df in tables.items():
            replace_partition(conn, table, df, ctx.batch_date)

    counts = {f"{table}_rows": len(df) for table, df in tables.items()}
    ctx.record(rows_in=len(orders), rows_out=len(orders), **counts)
    return counts
