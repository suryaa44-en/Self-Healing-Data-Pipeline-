import json
import sqlite3

from pipeline.dag import build_pipeline
from pipeline.metadata import MetadataStore


def warehouse_count(config, sql):
    conn = sqlite3.connect(config["paths"]["warehouse_db"])
    try:
        return conn.execute(sql).fetchone()[0]
    finally:
        conn.close()


def test_full_run_loads_warehouse_and_metadata(generated):
    result = build_pipeline(generated, sleep=lambda s: None).run("2026-09-01", generated)
    assert result.status == "success", result.error

    assert warehouse_count(generated, "SELECT COUNT(*) FROM fact_orders") > 0
    assert warehouse_count(generated, "SELECT COUNT(*) FROM daily_sales_summary") > 0
    meta = MetadataStore(generated["paths"]["metadata_db"])
    sources = set(meta.query("SELECT source FROM schema_snapshots")["source"])
    assert sources == {"orders", "products", "fact_orders"}
    rate = meta.query("SELECT stats_json FROM task_runs WHERE task_name='extract_exchange_rates'").iloc[0, 0]
    assert json.loads(rate)["rate_source"] == "default"  # API unreachable in tests -> fallback


def test_run_updates_powerbi_tables(generated):
    import pandas as pd
    build_pipeline(generated, sleep=lambda s: None).run("2026-09-01", generated)
    out = generated["paths"]["powerbi_dir"]
    runs = pd.read_csv(out / "pipeline_runs.csv")
    assert list(runs["status"]) == ["success"]          # the run that wrote the file shows as finished
    orders = pd.read_csv(out / "fact_orders.csv")
    assert len(orders) == warehouse_count(generated, "SELECT COUNT(*) FROM fact_orders")


def test_rerun_is_idempotent(generated):
    pipeline = build_pipeline(generated, sleep=lambda s: None)
    pipeline.run("2026-09-01", generated)
    first = warehouse_count(generated, "SELECT COUNT(*) FROM fact_orders")
    pipeline.run("2026-09-01", generated)
    pipeline.run("2026-09-02", generated)
    assert warehouse_count(generated, "SELECT COUNT(*) FROM fact_orders WHERE batch_date='2026-09-01'") == first
    assert warehouse_count(generated, "SELECT COUNT(DISTINCT batch_date) FROM fact_orders") == 2


def test_cached_rates_used_when_api_down(generated):
    generated["paths"]["rates_cache"].write_text(json.dumps({"2026-09-01": {"INR": 90.0, "EUR": 0.9, "GBP": 0.8}}))
    build_pipeline(generated, sleep=lambda s: None).run("2026-09-01", generated)
    assert warehouse_count(generated, "SELECT DISTINCT fx_rate_source FROM fact_orders") == "cache"


def test_missing_source_file_fails_run_after_retries(generated):
    result = build_pipeline(generated, sleep=lambda s: None).run("2030-01-01", generated)
    assert result.status == "failed"
    assert result.task_status["extract_orders"] == "failed"
    assert result.task_status["load_warehouse"] == "upstream_failed"
    meta = MetadataStore(generated["paths"]["metadata_db"])
    attempts = meta.query("SELECT COUNT(*) FROM task_runs WHERE task_name='extract_orders'").iloc[0, 0]
    assert attempts == generated["orchestration"]["extract_retries"] + 1
