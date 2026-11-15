"""The pipeline: which steps run, and in what order.

    1. extract_orders, extract_products, extract_exchange_rates   (read the 3 sources)
    2. profile_raw_data       record columns and statistics of the raw data
    3. heal_orders            AutoHeal: find and repair problems
    4. clean_orders           final checks and tidy-up
    5. transform_orders       add product details, convert prices, work out profit
    6. build_daily_summary    totals per day / category / country
    7. load_warehouse         save everything to the warehouse database
    8. update_powerbi         rewrite the CSV tables the Power BI dashboard reads
    9. update_anomaly_model   retrain the "bad day" detector once a week from saved days
"""
import pandas as pd

from pipeline.healing.engine import AutoHealEngine
from pipeline.healing.retrain import update_anomaly_model
from pipeline.healing.store import HealingStore
from pipeline.ingestion import extract_exchange_rates, extract_orders, extract_products
from pipeline.loading import load_warehouse
from pipeline.metadata import MetadataStore
from pipeline.orchestrator import Pipeline, Task
from pipeline.powerbi import update_powerbi
from pipeline.transformation import build_daily_summary, clean_orders, transform_orders


def profile_raw_data(ctx):
    """Record the columns and statistics of the raw sources before any cleaning."""
    orders_hash = ctx.metadata.save_snapshot(ctx.run_id, ctx.batch_date, "orders", ctx.results["extract_orders"])
    products_hash = ctx.metadata.save_snapshot(ctx.run_id, ctx.batch_date, "products",
                                               ctx.results["extract_products"])
    ctx.record(orders_schema_hash=orders_hash, products_schema_hash=products_hash)
    return {"orders": orders_hash, "products": products_hash}


def heal_orders(ctx):
    """Run the AutoHeal engine on the raw orders."""
    raw = ctx.results["extract_orders"]
    if not ctx.config["healing"]["enabled"]:
        return {"orders": raw, "quarantined": pd.DataFrame()}

    store = HealingStore(ctx.config["paths"]["metadata_db"])
    list_prices = ctx.results["extract_products"].set_index("product_id")["list_price_usd"]
    engine = AutoHealEngine(ctx.config, store, list_prices)
    result = engine.heal(raw, ctx.batch_date, ctx.results["extract_exchange_rates"]["rates"], ctx.run_id)
    store.save_result(ctx.run_id, ctx.batch_date, result)

    batch_anomaly = None
    if result.anomaly is not None:
        batch_anomaly = result.anomaly["is_anomaly"]
    drifted = []
    for d in result.drift:
        if d["drifted"]:
            drifted.append(d["column"])
    s = result.summary
    ctx.record(rows_in=s["rows_in"], rows_out=s["rows_out"], quality_before=s["score_before"],
               quality_after=s["score_after"], auto_repairs=s["auto_repairs"], pending_review=s["rows_pending"],
               quarantined=s["rows_quarantined"], batch_anomaly=batch_anomaly, drifted=drifted)
    return {"orders": result.orders, "quarantined": result.quarantined}


def build_pipeline(config, metadata=None, sleep=None):
    """Create the pipeline. `sleep` replaces time.sleep between retries (tests pass a no-wait one)."""
    retries = config["orchestration"]["extract_retries"]
    delay = config["orchestration"]["retry_base_delay_seconds"]
    tasks = [
        Task("extract_orders", extract_orders, [], retries, delay),
        Task("extract_products", extract_products, [], retries, delay),
        Task("extract_exchange_rates", extract_exchange_rates),
        Task("profile_raw_data", profile_raw_data, ["extract_orders", "extract_products"]),
        Task("heal_orders", heal_orders, ["profile_raw_data", "extract_exchange_rates"]),
        Task("clean_orders", clean_orders, ["heal_orders"]),
        Task("transform_orders", transform_orders, ["clean_orders", "extract_products", "extract_exchange_rates"]),
        Task("build_daily_summary", build_daily_summary, ["transform_orders"]),
        Task("load_warehouse", load_warehouse, ["heal_orders", "clean_orders", "transform_orders",
                                                "build_daily_summary"]),
        Task("update_powerbi", update_powerbi, ["load_warehouse"]),
        Task("update_anomaly_model", update_anomaly_model, ["load_warehouse"]),
    ]
    if metadata is None:
        metadata = MetadataStore(config["paths"]["metadata_db"])
    if sleep is None:
        return Pipeline(config["pipeline_name"], tasks, metadata)
    return Pipeline(config["pipeline_name"], tasks, metadata, sleep)
