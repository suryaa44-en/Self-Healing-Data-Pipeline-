"""Save the results to the warehouse database (the "load" step).

Running the same day again replaces that day's rows instead of adding them twice.
"""
import pandas as pd

from pipeline.db import connect
from pipeline.transformation import ORDER_COLUMNS

QUARANTINE_COLUMNS = ["batch_date", "rejected_stage", "reject_reason"] + ORDER_COLUMNS


def replace_partition(conn, table, df, batch_date):
    """Delete the day's old rows from the table (if any), then add the new ones."""
    exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
    if exists:
        conn.execute(f'DELETE FROM "{table}" WHERE batch_date = ?', (batch_date,))
    df.to_sql(table, conn, if_exists="append", index=False)


def build_quarantine(frames, batch_date):
    """Join all set-aside rows into one table with the same columns, stored as text."""
    non_empty = []
    for f in frames:
        if not f.empty:
            non_empty.append(f)
    if len(non_empty) == 0:
        return pd.DataFrame(columns=QUARANTINE_COLUMNS, dtype="string")
    rejected = pd.concat(non_empty, ignore_index=True)
    rejected["batch_date"] = batch_date
    return rejected.reindex(columns=QUARANTINE_COLUMNS).astype("string")


def load_warehouse(ctx):
    orders = ctx.results["transform_orders"]["orders"]
    summary = ctx.results["build_daily_summary"]
    quarantine = build_quarantine([ctx.results["heal_orders"]["quarantined"],
                                   ctx.results["clean_orders"]["rejected"],
                                   ctx.results["transform_orders"]["rejected"]], ctx.batch_date)
    ctx.metadata.save_snapshot(ctx.run_id, ctx.batch_date, "fact_orders", orders)

    db_path = ctx.config["paths"]["warehouse_db"]
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with connect(db_path) as conn:
        replace_partition(conn, "fact_orders", orders, ctx.batch_date)
        replace_partition(conn, "daily_sales_summary", summary, ctx.batch_date)
        replace_partition(conn, "quarantine_orders", quarantine, ctx.batch_date)

    counts = {"fact_orders_rows": len(orders), "daily_sales_summary_rows": len(summary),
              "quarantine_orders_rows": len(quarantine)}
    ctx.record(rows_in=len(orders), rows_out=len(orders), **counts)
    return counts
