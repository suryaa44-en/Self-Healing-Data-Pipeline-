"""Defines the e-commerce sales pipeline DAG.

    extract_orders ----------+--> profile_raw_data --> clean_orders --+
    extract_products --------+                                       +--> transform_orders --> build_daily_summary --> load_warehouse
    extract_exchange_rates ------------------------------------------+
"""
from .ingestion import extract_exchange_rates, extract_orders, extract_products
from .loading import load_warehouse
from .metadata import MetadataStore
from .orchestrator import Pipeline, Task
from .transformation import build_daily_summary, clean_orders, transform_orders


def profile_raw_data(ctx) -> dict:
    """Snapshot schema + column statistics of raw sources before any cleaning."""
    hashes = {
        source: ctx.metadata.save_snapshot(ctx.run_id, ctx.batch_date, source, ctx.results[task])
        for source, task in (("orders", "extract_orders"), ("products", "extract_products"))
    }
    ctx.record(**{f"{source}_schema_hash": h for source, h in hashes.items()})
    return hashes


def build_pipeline(config: dict, metadata: MetadataStore | None = None, **pipeline_kwargs) -> Pipeline:
    orch = config["orchestration"]
    retry = {"retries": orch["extract_retries"], "retry_delay": orch["retry_base_delay_seconds"]}
    tasks = [
        Task("extract_orders", extract_orders, **retry),
        Task("extract_products", extract_products, **retry),
        Task("extract_exchange_rates", extract_exchange_rates),
        Task("profile_raw_data", profile_raw_data, ["extract_orders", "extract_products"]),
        Task("clean_orders", clean_orders, ["extract_orders", "profile_raw_data"]),
        Task("transform_orders", transform_orders, ["clean_orders", "extract_products", "extract_exchange_rates"]),
        Task("build_daily_summary", build_daily_summary, ["transform_orders"]),
        Task("load_warehouse", load_warehouse, ["clean_orders", "transform_orders", "build_daily_summary"]),
    ]
    metadata = metadata or MetadataStore(config["paths"]["metadata_db"])
    return Pipeline(config["pipeline_name"], tasks, metadata, **pipeline_kwargs)
