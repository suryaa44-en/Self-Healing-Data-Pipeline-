"""Defines the e-commerce sales pipeline DAG.

    extract_orders ----------+--> profile_raw_data --> heal_orders --> clean_orders --+
    extract_products --------+                         ^                              +--> transform_orders
    extract_exchange_rates ----------------------------+------------------------------+        |
                                                              load_warehouse <-- build_daily_summary
"""
import pandas as pd

from pipeline.healing.engine import AutoHealEngine
from pipeline.healing.store import HealingStore
from pipeline.ingestion import extract_exchange_rates, extract_orders, extract_products
from pipeline.loading import load_warehouse
from pipeline.metadata import MetadataStore
from pipeline.orchestrator import Pipeline, Task
from pipeline.transformation import build_daily_summary, clean_orders, transform_orders


def profile_raw_data(ctx) -> dict:
    """Snapshot schema + column statistics of raw sources before any cleaning."""
    hashes = {
        source: ctx.metadata.save_snapshot(ctx.run_id, ctx.batch_date, source, ctx.results[task])
        for source, task in (("orders", "extract_orders"), ("products", "extract_products"))
    }
    ctx.record(**{f"{source}_schema_hash": h for source, h in hashes.items()})
    return hashes


def heal_orders(ctx) -> dict:
    """Phase 2: run the AutoHeal engine on the raw orders before validation."""
    raw = ctx.results["extract_orders"]
    if not ctx.config["healing"]["enabled"]:
        return {"orders": raw, "quarantined": pd.DataFrame()}
    store = HealingStore(ctx.config["paths"]["metadata_db"])
    list_prices = ctx.results["extract_products"].set_index("product_id")["list_price_usd"]
    engine = AutoHealEngine(ctx.config, store, list_prices)
    result = engine.heal(raw, ctx.batch_date, ctx.results["extract_exchange_rates"]["rates"], ctx.run_id)
    store.save_result(ctx.run_id, ctx.batch_date, result)
    s = result.summary
    ctx.record(rows_in=s["rows_in"], rows_out=s["rows_out"], quality_before=s["score_before"],
               quality_after=s["score_after"], auto_repairs=s["auto_repairs"], pending_review=s["rows_pending"],
               quarantined=s["rows_quarantined"],
               batch_anomaly=None if result.anomaly is None else result.anomaly["is_anomaly"],
               drifted=[d["column"] for d in result.drift if d["drifted"]])
    return {"orders": result.orders, "quarantined": result.quarantined}


def build_pipeline(config: dict, metadata: MetadataStore | None = None, **pipeline_kwargs) -> Pipeline:
    orch = config["orchestration"]
    retry = {"retries": orch["extract_retries"], "retry_delay": orch["retry_base_delay_seconds"]}
    tasks = [
        Task("extract_orders", extract_orders, **retry),
        Task("extract_products", extract_products, **retry),
        Task("extract_exchange_rates", extract_exchange_rates),
        Task("profile_raw_data", profile_raw_data, ["extract_orders", "extract_products"]),
        Task("heal_orders", heal_orders, ["profile_raw_data", "extract_exchange_rates"]),
        Task("clean_orders", clean_orders, ["heal_orders"]),
        Task("transform_orders", transform_orders, ["clean_orders", "extract_products", "extract_exchange_rates"]),
        Task("build_daily_summary", build_daily_summary, ["transform_orders"]),
        Task("load_warehouse", load_warehouse, ["heal_orders", "clean_orders", "transform_orders",
                                                "build_daily_summary"]),
    ]
    metadata = metadata or MetadataStore(config["paths"]["metadata_db"])
    return Pipeline(config["pipeline_name"], tasks, metadata, **pipeline_kwargs)
